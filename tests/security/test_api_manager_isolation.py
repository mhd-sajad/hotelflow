"""AC-05 (API part), SEC-01, SEC-08: a manager of hotel A can't read or change anything of hotel
B through any staff route, by URL or by id; the live feed never carries another hotel's
events (AC-06, AC-13)."""

from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from hotelflow.db.models import Alert, Booking, Document
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking
from hotelflow.tools.contracts import NewBookingArgs


def _book(h: Any, engine: Any, days: int = 10) -> Any:
    res = booking.create_booking(
        h.ctx(),
        NewBookingArgs(
            guest_name="Bea",
            phone="+919812345678",
            room_type="Deluxe",
            check_in=date.today() + timedelta(days=days),
            check_out=date.today() + timedelta(days=days + 1),
            adults=1,
        ),
        engine=engine,
    )
    with tenant_session(h.id, engine) as s:
        return s.scalar(select(Booking.id).where(Booking.reference == res.reference))  # type: ignore[union-attr]


def test_ac05_ids_of_another_hotel_are_404_on_every_route(
    api, make_hotel, staff_headers, conversation, app_engine
) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    hdr = staff_headers(a)
    bid = _book(b, app_engine)
    conv_b = conversation(b)
    with tenant_session(b.id, app_engine) as s:
        alert = Alert(hotel_id=b.id, conversation_id=conv_b, reason="asked_for_human", summary="")
        doc = Document(hotel_id=b.id, filename="b.pdf", kind="policy_pdf", status="ready")
        s.add_all([alert, doc])
        s.flush()
        alert_id, doc_id = alert.id, doc.id
    rt_b, room_b = b.room_types["Deluxe"], b.rooms["101"]
    rt_body = {
        "name": "X",
        "capacity_adults": 1,
        "capacity_children": 0,
        "description": "",
        "nightly_price": "1",
    }
    calls = [
        api.post(f"/api/{a.slug}/bookings/{bid}/cancel", headers=hdr),
        api.get(f"/api/{a.slug}/conversations/{conv_b}", headers=hdr),
        api.patch(f"/api/{a.slug}/alerts/{alert_id}", headers=hdr, json={"status": "resolved"}),
        api.post(f"/api/{a.slug}/documents/{doc_id}/archive", headers=hdr),
        api.put(f"/api/{a.slug}/room-types/{rt_b}", headers=hdr, json=rt_body),
        api.put(
            f"/api/{a.slug}/rooms/{room_b}",
            headers=hdr,
            json={"room_type_id": str(rt_b), "number": "Z", "floor": 1},
        ),
        # a room in A pointing at B's room type
        api.post(
            f"/api/{a.slug}/rooms",
            headers=hdr,
            json={"room_type_id": str(rt_b), "number": "Z9", "floor": 1},
        ),
    ]
    assert [c.status_code for c in calls] == [404] * len(calls)
    with tenant_session(b.id, app_engine) as s:
        assert s.get(Booking, bid).status == "confirmed"  # type: ignore[union-attr]
        assert s.get(Alert, alert_id).status == "open"  # type: ignore[union-attr]
        assert s.get(Document, doc_id).status == "ready"  # type: ignore[union-attr]


def test_ac05_lists_show_only_own_hotel(api, make_hotel, staff_headers, app_engine) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    _book(b, app_engine)
    hdr = staff_headers(a)
    for path in ("bookings", "conversations", "alerts", "documents", "extras"):
        assert api.get(f"/api/{a.slug}/{path}", headers=hdr).json() == [], path
    grid = api.get(f"/api/{a.slug}/room-grid?date={date.today() + timedelta(days=10)}", headers=hdr)
    assert all(t["state"] == "free" for t in grid.json()["rooms"])
    assert {t["room_id"] for t in grid.json()["rooms"]} == {str(i) for i in a.rooms.values()}


def test_ac05_manager_token_on_other_hotels_staff_routes(api, make_hotel, staff_headers) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    for path in ("dashboard", "settings", "bookings", "housekeeping/today", "documents/coverage"):
        assert api.get(f"/api/{b.slug}/{path}", headers=staff_headers(a)).status_code == 404, path


# ------------------------------------------------------------------ live feed


@pytest.fixture
def live_client(api) -> Any:  # type: ignore[no-untyped-def]
    with TestClient(api.app_ref) as client:  # runs the lifespan: starts the LISTEN hub
        hub = api.app_ref.state.live_hub
        for _ in range(100):
            if hub.ready.is_set():
                break
            time.sleep(0.05)
        yield client


def _token(headers: dict[str, str]) -> str:
    return headers["Authorization"].split(" ", 1)[1]


def _later(fn: Any, delay: float = 0.3) -> threading.Thread:
    t = threading.Thread(target=lambda: (time.sleep(delay), fn()))
    t.start()
    return t


def test_ac13_ac06_live_feed_sends_own_hotel_events_only(
    live_client, make_hotel, staff_headers, conversation, app_engine
) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    conv_a, conv_b = conversation(a), conversation(b)
    proto = ["bearer", _token(staff_headers(a))]
    with live_client.websocket_connect(f"/api/{a.slug}/live", subprotocols=proto) as ws:

        def writes() -> None:
            with tenant_session(b.id, app_engine) as s:  # hotel B first: must never arrive
                s.add(
                    Alert(hotel_id=b.id, conversation_id=conv_b, reason="frustrated", summary="B")
                )
            _book(b, app_engine, 12)
            with tenant_session(a.id, app_engine) as s:
                s.add(
                    Alert(
                        hotel_id=a.id, conversation_id=conv_a, reason="asked_for_human", summary="A"
                    )
                )
            _book(a, app_engine, 12)

        t = _later(writes)
        first, second = ws.receive_json(), ws.receive_json()
        t.join()
    assert first["type"] == "alert" and first["alert"]["summary"] == "A"
    assert second["type"] == "booking" and second["booking"]["room_number"] == "101"
    assert second["booking"]["phone_masked"].endswith("5678") and "98123" not in str(second)


@pytest.mark.parametrize("case", ["no-token", "bad-token", "other-hotel", "housekeeping"])
def test_live_feed_refuses_bad_tokens(live_client, make_hotel, staff_headers, case) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel()
    proto = {
        "no-token": [],
        "bad-token": ["bearer", "nope"],
        "other-hotel": ["bearer", _token(staff_headers(b))],
        "housekeeping": ["bearer", _token(staff_headers(a, "housekeeping"))],
    }[case]
    with pytest.raises(WebSocketDisconnect) as exc:
        with live_client.websocket_connect(f"/api/{a.slug}/live", subprotocols=proto) as ws:
            ws.receive_json()
    assert exc.value.code == 1008


@pytest.mark.parametrize(
    "path", ["dashboard", "bookings", "settings", "conversations", "alerts", "documents", "rooms"]
)
def test_sec05_housekeeping_token_cannot_use_manager_routes(
    api, make_hotel, staff_headers, path
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    res = api.get(f"/api/{h.slug}/{path}", headers=staff_headers(h, "housekeeping"))
    assert res.status_code == 403 and res.json()["code"] == "forbidden"


def test_live_feed_closes_when_the_token_expires(live_client, make_hotel, api_settings) -> None:  # type: ignore[no-untyped-def]
    import uuid
    from datetime import UTC, datetime

    from hotelflow.api.security import StaffClaims, create_token

    h = make_hotel()
    claims = StaffClaims(uuid.uuid4(), h.id, h.slug, "manager", "m@example.test")
    issued = datetime.now(UTC) - timedelta(minutes=api_settings.jwt_ttl_minutes, seconds=-2)
    token = create_token(claims, api_settings, now=issued)  # expires in about 2 s
    started = time.monotonic()
    with pytest.raises(WebSocketDisconnect) as exc:
        with live_client.websocket_connect(
            f"/api/{h.slug}/live", subprotocols=["bearer", token]
        ) as ws:
            ws.receive_json()
    assert exc.value.code == 1008
    assert time.monotonic() - started < 10
