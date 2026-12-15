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


def test_runner_scores_a_case_and_saves_its_transcript(
    owner_engine: Engine, app_engine: Engine, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """A whole eval case through the real runner on a scripted LLM: score + transcript JSON."""
    import json

    from hotelflow.llm.gateway import LLMGateway
    from tests.fakes import WorkflowLLM

    monkeypatch.setenv("RESERVATION_PHRASING", "template")
    case = next(c for c in CASES if c["id"] == "book_weekend_breakfast")
    llm = WorkflowLLM()
    llm.push("Classification", {"task": "book", "language": "en"})
    llm.push(
        "ExtractedDetails",
        {
            "check_in_text": "this weekend",
            "room_type": "Deluxe",
            "adults": 2,
            "extras": [{"extra": "breakfast", "count": None}],
            "guest_name": "Asha Rao",
            "phone": "98765 43210",
        },
    )
    gateway = LLMGateway(provider="groq", model="fake", client=llm, max_retries=0)
    result = runner.run_case(case, DEFAULTS, gateway, owner_engine, app_engine)
    assert result.passed, [t.problems for t in result.turns] + result.db_problems

    runner.write_transcripts([result], tmp_path)
    saved = json.loads((tmp_path / "book_weekend_breakfast.json").read_text(encoding="utf-8"))
    assert [t["path"][-1] for t in saved["turns"]] == ["confirm_gate", "output_guard"]
    assert saved["turns"][0]["input"].startswith("Hi! Please book")
    assert "Breakfast" in saved["turns"][0]["actual_output"]
    assert {t["tool"] for t in saved["turns"][1]["tools_called"]} == {"create_booking"}
    assert "create_booking" in {t["tool"] for t in saved["tool_calls"]}
    assert saved["final_db"]["bookings"] and saved["passed"] is True
    assert "98765 43210" not in json.dumps(saved, ensure_ascii=False)  # SEC-08
