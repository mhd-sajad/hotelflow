"""Where the app runs: ``HOTELFLOW_ENV`` = ``local`` (default) or ``production`` (SPEC §14).

Production (the Azure deployment, docs/deployment.md §4) turns on the safety checks that a
laptop demo doesn't need: database URLs must use TLS, the JWT secret and the public URL must be
set, the seed refuses demo passwords and data resets are refused.
"""

from __future__ import annotations

import os

ENVIRONMENTS = ("local", "production")


def environment() -> str:
    value = os.environ.get("HOTELFLOW_ENV", "local").strip().lower() or "local"
    if value not in ENVIRONMENTS:
        raise ValueError(f"HOTELFLOW_ENV must be one of {', '.join(ENVIRONMENTS)}, not {value!r}")
    return value


def is_production() -> bool:
    return environment() == "production"
