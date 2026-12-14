"""Every reservation eval case can build its scratch hotels and setup bookings (SPEC §9.4).

The same thing ``evals/run_agent_evals.py --dry-run`` does, in the normal test job: a setup
booking the engine refuses (e.g. beyond the booking window) would otherwise only fail on Groq.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, select

from hotelflow.db.models import Booking, Hotel
from hotelflow.db.session import tenant_session
from tests.unit.test_agent_cases import CASES, DEFAULTS, runner


@pytest.mark.parametrize(
    "case", [c for c in CASES if c.get("setup") or c.get("rooms")], ids=lambda c: c["id"]
)
def test_case_setup_builds_and_cleans_up(
    case: dict[str, Any], owner_engine: Engine, app_engine: Engine
) -> None:
    scratch = runner.build_case(case, DEFAULTS, owner_engine, app_engine, runner.EVAL_NOW)
    try:
        assert set(scratch.refs) == {s["as"] for s in case.get("setup", [])}
        in_hotel = [s for s in case.get("setup", []) if s.get("hotel") != "other"]
        from zoneinfo import ZoneInfo

        rows = runner.booking_rows(owner_engine, scratch.hotel_id, ZoneInfo("Asia/Kolkata"))
        assert len(rows) == len(in_hotel)
    finally:
        runner.drop_scratch(owner_engine, scratch)
    with tenant_session(scratch.hotel_id, owner_engine, allow_owner=True) as s:
        assert s.get(Hotel, scratch.hotel_id) is None
        assert not s.scalars(select(Booking).where(Booking.hotel_id == scratch.hotel_id)).all()


def test_drop_scratch_hotel_refuses_a_demo_or_real_hotel(owner_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    from hotelflow.db.scratch import drop_scratch_hotel

    real = make_hotel()  # slug "t-…", not a scratch prefix
    with pytest.raises(ValueError, match="not a scratch hotel"):
        drop_scratch_hotel(owner_engine, real.id)
    with tenant_session(real.id, owner_engine, allow_owner=True) as s:
        assert s.get(Hotel, real.id) is not None
