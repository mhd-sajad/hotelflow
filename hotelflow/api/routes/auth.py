"""Sign-up and staff login (SPEC §8, SEC-04, SEC-06, AC-08).

* ``POST /api/signup`` creates the hotel (unlisted, SPEC §6 defaults) and its manager in **one**
  tenant transaction whose ``app.hotel_id`` is the new hotel's id, so RLS's ``WITH CHECK``
  accepts exactly these two rows. The slug is checked with the slug lookup first; a race on the
  same slug or email still ends at the unique constraints (409). Returns the same session as
  login, so the wizard continues signed in.
* ``POST /api/login`` finds the user with the ``hotelflow_user_for_login`` lookup and checks the
  argon2 hash. Every failure is the same 401 message (no hint whether the email exists).

Both are rate-limited per IP (SEC-07).
"""

from __future__ import annotations

import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends
from psycopg import errors as pg_errors
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from hotelflow.api.deps import EngineDep, SettingsDep, auth_rate_limit, lookup_hotel
from hotelflow.api.errors import ApiError
from hotelflow.api.schemas import AuthSession, LoginRequest, SignupRequest
from hotelflow.api.security import StaffClaims, create_token, hash_password, verify_password
from hotelflow.api.settings import ApiSettings
from hotelflow.db.models import Hotel, User
from hotelflow.db.session import tenant_session

router = APIRouter(prefix="/api", tags=["auth"], dependencies=[Depends(auth_rate_limit)])

BAD_LOGIN = "Wrong email or password."


def _session(claims: StaffClaims, settings: ApiSettings) -> AuthSession:
    return AuthSession(
        access_token=create_token(claims, settings),
        hotel_slug=claims.slug,
        role=claims.role,
        email=claims.email,
    )


@router.post("/signup", response_model=AuthSession, status_code=201)
def signup(body: SignupRequest, engine: EngineDep, settings: SettingsDep) -> AuthSession:
    if body.slug in settings.reserved_slugs:
        raise ApiError(409, "slug_taken", "That address is reserved. Please choose another.")
    try:
        ZoneInfo(body.timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ApiError(422, "invalid_timezone", "Unknown time zone.") from exc
    if lookup_hotel(engine, body.slug) is not None:
        raise ApiError(409, "slug_taken", "That address is taken. Please choose another.")
    hotel_id, user_id = uuid.uuid4(), uuid.uuid4()
    try:
        with tenant_session(hotel_id, engine) as s:
            s.add(Hotel(id=hotel_id, slug=body.slug, name=body.hotel_name, timezone=body.timezone))
            s.flush()
            s.add(
                User(
                    id=user_id,
                    hotel_id=hotel_id,
                    email=body.email,
                    password_hash=hash_password(body.password),
                    role="manager",
                )
            )
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or ""
        if isinstance(exc.orig, pg_errors.UniqueViolation) and "email" in constraint:
            raise ApiError(409, "email_taken", "An account with that email exists.") from exc
        if isinstance(exc.orig, pg_errors.UniqueViolation):
            raise ApiError(409, "slug_taken", "That address is taken.") from exc
        raise
    claims = StaffClaims(user_id, hotel_id, body.slug, "manager", body.email)
    return _session(claims, settings)


@router.post("/login", response_model=AuthSession)
def login(body: LoginRequest, engine: EngineDep, settings: SettingsDep) -> AuthSession:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT user_id, hotel_id, hotel_slug, role, password_hash "
                "FROM hotelflow_user_for_login(:email)"
            ),
            {"email": body.email},
        ).one_or_none()
    if not verify_password(body.password, row.password_hash if row else None) or row is None:
        raise ApiError(401, "invalid_login", BAD_LOGIN)
    claims = StaffClaims(row.user_id, row.hotel_id, row.hotel_slug, row.role, body.email)
    return _session(claims, settings)
