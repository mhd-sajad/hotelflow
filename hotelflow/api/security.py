"""Passwords and staff tokens (SEC-06).

* Passwords: argon2id (``argon2-cffi`` defaults, RFC 9106 low-memory profile). Only the hash is
  stored; :func:`verify_password` also runs on a dummy hash when the email is unknown, so a
  login takes the same time whether or not the account exists.
* Tokens: HS256 JWTs signed with ``JWT_SECRET``, valid ``JWT_TTL_MINUTES`` (60). Claims:
  ``sub`` (user id), ``hid`` (hotel id), ``slug``, ``role``, ``email``, ``iat``, ``exp``. The
  hotel of every staff request comes from ``hid`` (SEC-01), never from the request body.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from hotelflow.api.settings import ApiSettings

StaffRole = Literal["manager", "housekeeping"]
ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 8

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("hotelflow-dummy-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """True if ``password`` matches. ``None`` (unknown user) still spends the same time."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


@dataclass(frozen=True)
class StaffClaims:
    user_id: uuid.UUID
    hotel_id: uuid.UUID
    slug: str
    role: StaffRole
    email: str
    # Set by decode_token; the live socket closes then. Not part of identity (eq).
    expires_at: datetime | None = field(default=None, compare=False)


class InvalidToken(Exception):
    """Missing, expired, tampered or malformed token. The API answers 401 for all of them."""


def create_token(claims: StaffClaims, settings: ApiSettings, *, now: datetime | None = None) -> str:
    issued = now or datetime.now(UTC)
    payload = {
        "sub": str(claims.user_id),
        "hid": str(claims.hotel_id),
        "slug": claims.slug,
        "role": claims.role,
        "email": claims.email,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(minutes=settings.jwt_ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str, settings: ApiSettings) -> StaffClaims:
    try:
        data = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],  # never "none", never an algorithm the token picks
            options={"require": ["exp", "iat", "sub", "hid", "role"]},
        )
        role = data["role"]
        if role not in ("manager", "housekeeping"):
            raise InvalidToken("unknown role")
        return StaffClaims(
            user_id=uuid.UUID(data["sub"]),
            hotel_id=uuid.UUID(data["hid"]),
            slug=str(data.get("slug", "")),
            role=role,
            email=str(data.get("email", "")),
            expires_at=datetime.fromtimestamp(int(data["exp"]), tz=UTC),
        )
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise InvalidToken(str(exc)) from exc
