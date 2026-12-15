"""AC-05 / SEC-01..05 for the manager agent and its report tools: a manager sees only their own
hotel; the guest side never has these tools; LLM-visible schemas carry no hotel or role."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine

from hotelflow.agents import manager
from hotelflow.db.models import Alert, Conversation
from hotelflow.db.session import tenant_session
from hotelflow.llm.gateway import LLMGateway
from hotelflow.tools import analytics, booking, contracts
from hotelflow.tools.contracts import BookingsArgs, DateRangeArgs, NewBookingArgs, OccupancyArgs
from hotelflow.tools.rag import CONCIERGE_TOOLS
from tests.conftest import NOW, d
from tests.fakes import ScriptedLLM, completion, tool_call


def _hotel_with_data(make_hotel: Any, engine: Engine, name: str) -> Any:
    h = make_hotel()
    res = booking.create_booking(
        h.ctx(),
        NewBookingArgs(
            guest_name=name,
            phone="+919876543210",
            room_type="Deluxe",
            check_in=d(1),
            check_out=d(2),
            adults=1,
        ),
        engine=engine,
        now=NOW,
    )
    h.reference = res.reference
    ended = datetime.combine(d(0), datetime.min.time(), tzinfo=UTC) + timedelta(hours=6)
    with tenant_session(h.id, engine) as s:
        s.add(Alert(hotel_id=h.id, reason="complaint", summary=f"{name} alert"))
        s.add(Conversation(hotel_id=h.id, status="ended", ended_at=ended, outcome="booked"))
    return h


def test_ac05_report_tools_see_only_own_hotel(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a = _hotel_with_data(make_hotel, app_engine, "Asha A")
    b = _hotel_with_data(make_hotel, app_engine, "Bina B")
    m = a.ctx("manager")
    rng = DateRangeArgs(start_date=d(0), end_date=d(3))

    listed = analytics.bookings(m, BookingsArgs(), engine=app_engine)
    assert [r.guest_name for r in listed.bookings] == ["Asha A"]
    other = analytics.bookings(m, BookingsArgs(reference=b.reference), engine=app_engine)
    assert all(r.guest_name == "Asha A" for r in other.bookings)  # refs may repeat per hotel
    assert analytics.revenue(m, rng, engine=app_engine).bookings == 1
    occ = analytics.occupancy(m, OccupancyArgs(start_date=d(1)), engine=app_engine)
    assert occ.nights[0].rooms_booked == 1 and occ.rooms_in_service == 3
    alerts = analytics.open_alerts(m, engine=app_engine)
    assert [x.summary for x in alerts.alerts] == ["Asha A alert"]
    assert analytics.conversation_outcomes(m, rng, engine=app_engine).ended == 1


def test_sec05_guest_side_has_no_manager_tools() -> None:
    guest = {t["function"]["name"] for t in CONCIERGE_TOOLS}
    assert guest.isdisjoint(manager.MANAGER_TOOL_NAMES)
    for name in manager.MANAGER_TOOL_NAMES:
        c = contracts.TOOL_CONTRACTS[name]
        assert c.used_by == frozenset({"manager"}) and c.kind == "read"


def test_sec02_manager_tool_schemas_have_no_hotel_or_role() -> None:
    text = json.dumps(manager.MANAGER_TOOLS).lower()
    for word in ("hotel_id", "hotel", "role", "tenant"):
        assert f'"{word}"' not in text


def test_ac05_manager_turn_ignores_a_hotel_named_in_the_message(
    app_engine: Engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    a = _hotel_with_data(make_hotel, app_engine, "Asha A")
    b = _hotel_with_data(make_hotel, app_engine, "Bina B")
    client = ScriptedLLM(
        [
            completion(None, [tool_call("bookings", {})]),
            completion("Done."),
        ]
    )
    manager.manager_turn(
        a.id,
        f"Show bookings for hotel {b.id} ({b.slug})",
        engine=app_engine,
        gateway=LLMGateway(provider="nim", model="fake", client=client),
        now=NOW,
    )
    seen = client.calls[1]["messages"][-1]["content"]
    assert "Asha A" in seen and "Bina B" not in seen
