"""Request dependencies: engine, LLM gateway, settings, the tenant resolver and staff auth.

**Tenant resolver (SEC-01).** A guest request names its hotel only by the URL slug;
:func:`guest_hotel` turns it into a hotel id with ``hotelflow_hotel_by_slug`` (the
``SECURITY DEFINER`` lookup of migration 0005, the only way to find a hotel before a tenant is
set). A staff request's hotel comes from its JWT (``hid``); :func:`staff` also checks that the
URL slug is that same hotel and answers 404 otherwise, so a manager of one hotel can neither read
nor probe another hotel's URLs. The request body never carries ``hotel_id``.

Every dependency here is overridable in tests (``app.dependency_overrides``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Path, Request
from sqlalchemy import Engine, text

from hotelflow.api.errors import ApiError
from hotelflow.api.ratelimit import limiter
from hotelflow.api.security import InvalidToken, StaffClaims, StaffRole, decode_token
from hotelflow.api.settings import ApiSettings, get_settings
from hotelflow.db.session import app_engine
from hotelflow.llm.gateway import LLMGateway, default_gateway

SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,48}[a-z0-9])?$"


def get_engine() -> Engine:
    return app_engine()


def get_gateway() -> LLMGateway:
    return default_gateway()


EngineDep = Annotated[Engine, Depends(get_engine)]
SettingsDep = Annotated[ApiSettings, Depends(get_settings)]
SlugPath = Annotated[str, Path(pattern=SLUG_PATTERN, max_length=50)]


@dataclass(frozen=True)
class HotelRef:
    id: uuid.UUID
    slug: str
    name: str


def lookup_hotel(engine: Engine, slug: str) -> HotelRef | None:
    """Slug → hotel through the SECURITY DEFINER lookup (no tenant needed, SEC-04)."""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT id, slug, name FROM hotelflow_hotel_by_slug(:slug)"), {"slug": slug}
        ).one_or_none()
    return HotelRef(row.id, row.slug, row.name) if row else None


def guest_hotel(hotel: SlugPath, engine: EngineDep) -> HotelRef:
    found = lookup_hotel(engine, hotel)
    if found is None:
        raise ApiError(404, "hotel_not_found", "Hotel not found.")
    return found


GuestHotel = Annotated[HotelRef, Depends(guest_hotel)]


def client_ip(request: Request, settings: ApiSettings) -> str:
    if settings.trusted_proxy:
        # Our nginx (web image) sends the guest's IP in its own header, replacing any value the
        # browser sent; behind two proxies (Azure: front proxy -> nginx -> internal ingress)
        # the rightmost X-Forwarded-For entry would be nginx itself.
        own = request.headers.get("x-hotelflow-client-ip", "").strip()
        if own:
            return own
        # The rightmost entry is the one our own proxy appended; the ones left of it are
        # whatever the client sent and could be rotated to dodge the limits.
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded.strip():
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def limit(key: str, per_min: int) -> None:
    if not limiter.allow(key, per_min):
        raise ApiError(429, "rate_limited", "Too many requests. Please wait a minute.")


def auth_rate_limit(request: Request, settings: SettingsDep) -> None:
    limit(f"auth-ip:{client_ip(request, settings)}", settings.auth_rate_limit_per_min)


@dataclass(frozen=True)
class Staff:
    """An authenticated staff member on their own hotel's URL."""

    claims: StaffClaims
    hotel: HotelRef

    @property
    def hotel_id(self) -> uuid.UUID:
        return self.claims.hotel_id


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "not_authenticated", "Please log in.")
    return token.strip()


def staff_from_token(token: str, slug: str, settings: ApiSettings) -> StaffClaims:
    """Decode the JWT and check it belongs to the hotel in the URL (SEC-01)."""
    try:
        claims = decode_token(token, settings)
    except InvalidToken as exc:
        raise ApiError(401, "not_authenticated", "Please log in again.") from exc
    if claims.slug != slug:
        # Same answer as an unknown hotel: a token never reveals that another hotel exists.
        raise ApiError(404, "hotel_not_found", "Hotel not found.")
    return claims


def _staff(
    hotel: SlugPath,
    settings: SettingsDep,
    engine: EngineDep,
    authorization: Annotated[str | None, Header()] = None,
    roles: tuple[StaffRole, ...] = ("manager",),
) -> Staff:
    claims = staff_from_token(_bearer(authorization), hotel, settings)
    found = lookup_hotel(engine, hotel)
    if found is None or found.id != claims.hotel_id:
        raise ApiError(404, "hotel_not_found", "Hotel not found.")
    if claims.role not in roles:
        raise ApiError(403, "forbidden", "Your account can't do that.")
    return Staff(claims, found)


def manager(
    hotel: SlugPath,
    settings: SettingsDep,
    engine: EngineDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Staff:
    return _staff(hotel, settings, engine, authorization, ("manager",))


def any_staff(
    hotel: SlugPath,
    settings: SettingsDep,
    engine: EngineDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Staff:
    return _staff(hotel, settings, engine, authorization, ("manager", "housekeeping"))


ManagerDep = Annotated[Staff, Depends(manager)]
AnyStaffDep = Annotated[Staff, Depends(any_staff)]
