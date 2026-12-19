"""API settings from the environment (SPEC §14). Read once per process; tests override them.

``JWT_SECRET`` must be set outside tests and local dev: without it a random secret is made for
this process (tokens die on restart) and a warning is logged, so a forgotten secret never
becomes a guessable default (SEC-06). With ``HOTELFLOW_ENV=production`` a missing or short
secret, or a public URL that isn't https, stops the API at start instead.
"""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache

from hotelflow.runtime import is_production

log = logging.getLogger(__name__)

PLACEHOLDER_SECRETS = {"", "change-me"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class ApiSettings:
    jwt_secret: str
    jwt_ttl_minutes: int = 60  # SEC-06: short-lived staff tokens
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    rate_limit_per_min: int = 30  # SEC-07: per IP and per conversation
    auth_rate_limit_per_min: int = 10  # login/signup attempts per IP
    public_base_url: str = "http://localhost:5173"
    trusted_proxy: bool = False  # take the client IP from X-Forwarded-For (behind a proxy only)
    reserved_slugs: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"signup", "login", "api", "docs", "health", "ready", "manager", "admin"}
        )
    )


@lru_cache(maxsize=1)
def get_settings() -> ApiSettings:
    production = is_production()
    secret = os.environ.get("JWT_SECRET", "")
    if secret in PLACEHOLDER_SECRETS:
        if production:
            raise RuntimeError("JWT_SECRET must be set in production (SEC-06)")
        log.warning("JWT_SECRET is not set: using a random secret for this process only")
        secret = secrets.token_urlsafe(48)
    elif production and len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters in production (SEC-06)")
    public_base_url = os.environ.get("PUBLIC_BASE_URL", "").strip()
    if production and not public_base_url.startswith("https://"):
        raise RuntimeError("PUBLIC_BASE_URL must be the https:// public URL in production")
    public_base_url = (public_base_url or "http://localhost:5173").rstrip("/")
    # Production default: only the public URL may call the API from a browser.
    origins = os.environ.get("CORS_ORIGINS", "").strip() or (
        public_base_url if production else "http://localhost:5173"
    )
    return ApiSettings(
        jwt_secret=secret,
        jwt_ttl_minutes=_int("JWT_TTL_MINUTES", 60),
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        rate_limit_per_min=_int("RATE_LIMIT_PER_MIN", 30),
        auth_rate_limit_per_min=_int("AUTH_RATE_LIMIT_PER_MIN", 10),
        public_base_url=public_base_url,
        trusted_proxy=os.environ.get("TRUSTED_PROXY", "").lower() in {"1", "true", "yes"},
    )
