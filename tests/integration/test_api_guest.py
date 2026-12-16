"""Day 5 API, public side: hotel list, guest-page data, sign-up, login, guest chat (SPEC §8,
§8.1; SEC-01, SEC-06, SEC-07; AC-08 backend, AC-15, AC-16).

The chat route is tested with the session layer's entry point replaced by a stand-in that
returns the graph state a real turn leaves (built with the real tools and contracts), so these
tests don't depend on how the guest graph routes a message (that is the agents' tests' job).
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, text

from hotelflow.agents.session import TurnResult
from hotelflow.api import chat_view
from hotelflow.api.routes import chat as chat_route
from hotelflow.db.models import Conversation, Hotel, Message, User
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking
from hotelflow.tools.contracts import NewBookingArgs, PendingAction
from tests.conftest import NOW, PASSWORD, TEST_EXTRAS, d


def _signup(api: Any, **over: Any) -> Any:
    body = {
        "email": f"owner-{uuid.uuid4().hex[:8]}@example.test",
        "password": PASSWORD,
        "hotel_name": "Harbour House",
        "slug": f"t-{uuid.uuid4().hex[:10]}",
        "timezone": "Asia/Kolkata",
        **over,
    }
    res = api.post("/api/signup", json=body)
    if res.status_code == 201:
        api.signed_up.append(uuid.UUID(_lookup_id(api, res.json()["hotel_slug"])))
    return res, body


def _lookup_id(api: Any, slug: str) -> str:
    from hotelflow.api.deps import get_engine

    engine = api.app_ref.dependency_overrides[get_engine]()
    with engine.connect() as c:
        return str(
            c.execute(text("SELECT id FROM hotelflow_hotel_by_slug(:s)"), {"s": slug}).scalar()
        )


# ------------------------------------------------------------------ public


def test_public_page_shows_only_that_hotels_room_types(api, make_hotel) -> None:  # type: ignore[no-untyped-def]
    a, b = make_hotel(), make_hotel({"Villa": (4, 2, "9000.00", ["V1"])})
    res = api.get(f"/api/{b.slug}/public")
    assert res.status_code == 200
    body = res.json()
    assert body["slug"] == b.slug and body["checkin_time"] == "12:00"
    assert [rt["name"] for rt in body["room_types"]] == ["Villa"]
    assert body["room_types"][0]["nightly_price"] == "9000.00"
    assert "hotel_id" not in res.text and str(b.id) not in res.text
    assert api.get(f"/api/{a.slug}/public").json()["room_types"][0]["name"] == "Deluxe"


def test_unknown_or_malformed_slug_is_404(api) -> None:  # type: ignore[no-untyped-def]
    assert api.get("/api/no-such-hotel-xyz/public").json()["code"] == "hotel_not_found"
    assert api.get("/api/Bad_Slug/public").status_code == 422


def test_homepage_lists_only_listed_hotels(api, make_hotel, owner_engine) -> None:  # type: ignore[no-untyped-def]
    listed, hidden = make_hotel(), make_hotel()
    with tenant_session(listed.id, owner_engine, allow_owner=True) as s:
        s.get(Hotel, listed.id).listed = True  # type: ignore[union-attr]
    slugs = {h["slug"] for h in api.get("/api/hotels").json()}
    assert listed.slug in slugs and hidden.slug not in slugs


def test_health_and_ready(api) -> None:  # type: ignore[no-untyped-def]
    assert api.get("/health").json()["status"] == "ok"
    assert api.get("/ready").json() == {"status": "ready"}


# ------------------------------------------------------------------ sign-up and login


def test_ac08_signup_creates_unlisted_hotel_and_manager_and_logs_in(api, app_engine) -> None:  # type: ignore[no-untyped-def]
    res, body = _signup(api)
    assert res.status_code == 201, res.text
    session = res.json()
    assert session["hotel_slug"] == body["slug"] and session["role"] == "manager"
    hotel_id = uuid.UUID(_lookup_id(api, body["slug"]))
    with tenant_session(hotel_id, app_engine) as s:
        hotel = s.get(Hotel, hotel_id)
        user = s.scalars(select(User).where(User.hotel_id == hotel_id)).one()
    assert hotel is not None and not hotel.listed and hotel.timezone == "Asia/Kolkata"
    assert user.role == "manager" and user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    # The guest page works at once; login with the same details gives a token for that hotel.
    assert api.get(f"/api/{body['slug']}/public").json()["room_types"] == []
    login = api.post("/api/login", json={"email": body["email"].upper(), "password": PASSWORD})
    assert login.status_code == 200 and login.json()["hotel_slug"] == body["slug"]


def test_signup_refuses_taken_or_reserved_slug_and_taken_email(api, make_hotel) -> None:  # type: ignore[no-untyped-def]
    existing = make_hotel()
    assert _signup(api, slug=existing.slug)[0].json()["code"] == "slug_taken"
    assert _signup(api, slug="manager")[0].json()["code"] == "slug_taken"
    first, body = _signup(api)
    assert first.status_code == 201
    again, _ = _signup(api, email=body["email"])
    assert again.status_code == 409 and again.json()["code"] == "email_taken"
    assert _signup(api, timezone="Mars/Olympus")[0].json()["code"] == "invalid_timezone"


def test_sec06_login_failures_all_look_the_same(api, make_hotel, staff_user) -> None:  # type: ignore[no-untyped-def]
    email = staff_user(make_hotel())
    wrong_pw = api.post("/api/login", json={"email": email, "password": "nope-nope"})
    no_user = api.post("/api/login", json={"email": "ghost@example.test", "password": PASSWORD})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


def test_housekeeping_login_gets_its_role(api, make_hotel, staff_user) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    res = api.post(
        "/api/login", json={"email": staff_user(h, "housekeeping"), "password": PASSWORD}
    )
    assert res.json()["role"] == "housekeeping" and res.json()["hotel_slug"] == h.slug


def test_sec07_login_is_rate_limited_per_ip(api, api_settings) -> None:  # type: ignore[no-untyped-def]
    from dataclasses import replace

    from hotelflow.api.settings import get_settings

    api.app_ref.dependency_overrides[get_settings] = lambda: replace(
        api_settings, auth_rate_limit_per_min=3
    )
    codes = [
        api.post("/api/login", json={"email": "x@example.test", "password": "y"}).status_code
        for _ in range(4)
    ]
    assert codes == [401, 401, 401, 429]


# ------------------------------------------------------------------ chat


@pytest.fixture
def fake_turn(monkeypatch, app_engine):  # type: ignore[no-untyped-def]
    """Replace ``handle_message`` in the chat route; returns the list of calls made."""
    calls: list[dict[str, Any]] = []
    holder: dict[str, Any] = {}

    def fake(deps, text_, *, conversation_id=None, client_message_id=None, channel="chat"):  # type: ignore[no-untyped-def]
        calls.append({"deps": deps, "text": text_, "conversation_id": conversation_id})
        conv = holder["conv"]
        with tenant_session(deps.ctx.hotel_id, app_engine) as s:
            s.add_all(
                [
                    Message(
                        hotel_id=deps.ctx.hotel_id,
                        conversation_id=conv,
                        role="user",
                        content=text_,
                        client_message_id=client_message_id,
                    ),
                    Message(
                        hotel_id=deps.ctx.hotel_id,
                        conversation_id=conv,
                        role="assistant",
                        content=holder["turn"].reply,
                        client_message_id=f"{client_message_id}:reply",
                    ),
                ]
            )
        return holder["turn"]

    monkeypatch.setattr(chat_route, "handle_message", fake)
    return calls, holder


def _send(
    api: Any, slug: str, msg: str = "hi", cmid: str | None = None, headers: Any = None, **kw: Any
) -> Any:
    return api.post(
        f"/api/{slug}/chat",
        json={"client_message_id": cmid or uuid.uuid4().hex, "message": msg, **kw},
        headers=headers,
    )


def _pending_state(hotel: Any) -> dict[str, Any]:
    """The state a real turn leaves at the confirm gate: a PendingAction from the real tools."""
    args = NewBookingArgs(
        guest_name="Asha Rao",
        phone="+919876543210",
        room_type="Deluxe",
        check_in=d(4),
        check_out=d(6),
        adults=2,
        extras=[{"extra": "breakfast"}],
    )
    quote = booking.quote_booking(hotel.ctx(), args, now=NOW)
    assert not hasattr(quote, "code"), quote
    pending = PendingAction(
        action="create_booking",
        args=args,
        quote=quote,
        idempotency_key=uuid.uuid4(),
        expires_at=NOW + timedelta(minutes=10),
        read_back="Shall I book it?",
    )
    return {
        "messages": [{"role": "user", "content": "book"}],
        "pending_action": pending.model_dump(mode="json"),
        "tool_log": [],
    }


def test_chat_resolves_hotel_from_slug_and_builds_context_in_code(
    api, make_hotel, conversation, fake_turn
) -> None:  # type: ignore[no-untyped-def]
    calls, holder = fake_turn
    h = make_hotel()
    holder["conv"] = conversation(h)
    holder["turn"] = TurnResult(
        holder["conv"],
        "Hello! How can I help?",
        path=["responder"],
        state={"messages": [{"role": "user", "content": "hi"}]},
    )
    res = _send(api, h.slug)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reply"] == "Hello! How can I help?" and body["conversation_id"] == str(
        holder["conv"]
    )
    assert body["message_id"] and body["pending_action"] is None and body["booking"] is None
    ctx = calls[0]["deps"].ctx
    assert (ctx.hotel_id, ctx.role, ctx.channel) == (h.id, "guest", "chat")


def test_ac16_read_back_card_and_yes_no_chips(api, make_hotel, conversation, fake_turn) -> None:  # type: ignore[no-untyped-def]
    calls, holder = fake_turn
    h = make_hotel(extras=TEST_EXTRAS)
    holder["conv"] = conversation(h)
    holder["turn"] = TurnResult(
        holder["conv"],
        "Deluxe, 8–10 Jan. Shall I book it?",
        path=["propose", "confirm_gate"],
        awaiting_confirmation=True,
        state=_pending_state(h),
    )
    body = _send(api, h.slug).json()
    p = body["pending_action"]
    assert body["quick_replies"] == ["Yes", "No", "Change something"]
    assert p["type"] == "create" and p["guest_name"] == "Asha Rao" and p["adults"] == 2
    assert (p["check_in"], p["check_out"]) == (str(d(4)), str(d(6)))
    q = p["quote"]
    assert q["room_total"] == "7000.00" and q["nightly_price"] == "3500.00"
    assert [(x["key"], x["total_price"]) for x in q["extras"]] == [("breakfast", "1800.00")]
    assert q["price_total"] == "8800.00"  # room + extras (BR-73)
    assert body["suggested_room_type_ids"] == [str(h.room_types["Deluxe"])]


def test_ac16_confirmation_card_reads_the_stored_booking(
    api, make_hotel, conversation, fake_turn, app_engine
) -> None:  # type: ignore[no-untyped-def]
    calls, holder = fake_turn
    h = make_hotel(extras=TEST_EXTRAS)
    holder["conv"] = conversation(h)
    state = _pending_state(h)
    args = NewBookingArgs.model_validate(state["pending_action"]["args"])
    made = booking.create_booking(
        h.ctx(conversation_id=holder["conv"]), args, now=NOW, engine=app_engine
    )
    state["tool_log"] = [
        {
            "tool": "create_booking",
            "ok": True,
            "turn": 1,
            "result": {"reference": made.reference, "status": "confirmed"},
        },  # type: ignore[union-attr]
    ]
    state["pending_action"] = None
    holder["turn"] = TurnResult(holder["conv"], "Booked!", path=["execute", "result"], state=state)
    b = _send(api, h.slug, "yes").json()["booking"]
    assert b["reference"] == made.reference and b["action"] == "create"  # type: ignore[union-attr]
    assert b["nights"] == 2 and b["checkin_time"] == "12:00" and b["checkout_time"] == "11:00"
    assert b["room_total"] == "7000.00" and b["extras_total"] == "1800.00"
    assert b["price_total"] == "8800.00" == str(made.price_total)  # type: ignore[union-attr]


def test_write_from_an_earlier_turn_is_not_shown_again(
    api, make_hotel, conversation, fake_turn
) -> None:  # type: ignore[no-untyped-def]
    calls, holder = fake_turn
    h = make_hotel()
    holder["conv"] = conversation(h)
    state = {
        "messages": [{"role": "user", "content": "x"}, {"role": "user", "content": "thanks"}],
        "tool_log": [
            {"tool": "create_booking", "ok": True, "turn": 1, "result": {"reference": "HF-1"}}
        ],
    }
    holder["turn"] = TurnResult(holder["conv"], "You're welcome", state=state)
    assert _send(api, h.slug).json()["booking"] is None


def test_handoff_flag(api, make_hotel, conversation, fake_turn) -> None:  # type: ignore[no-untyped-def]
    calls, holder = fake_turn
    h = make_hotel()
    holder["conv"] = conversation(h)
    holder["turn"] = TurnResult(
        holder["conv"],
        "The manager will contact you shortly.",
        path=["input_guard", "handoff"],
        state={"messages": [{"role": "user", "content": "human"}]},
    )
    assert _send(api, h.slug).json()["handoff"] is True


def test_ac15_duplicate_message_returns_stored_reply_only(
    api, make_hotel, conversation, fake_turn
) -> None:  # type: ignore[no-untyped-def]
    calls, holder = fake_turn
    h = make_hotel()
    holder["conv"] = conversation(h)
    holder["turn"] = TurnResult(holder["conv"], "Stored reply", duplicate=True)
    body = _send(api, h.slug, conversation_id=str(holder["conv"])).json()
    assert body["reply"] == "Stored reply" and body["quick_replies"] == []


def test_sec07_chat_is_rate_limited_per_ip_and_per_conversation(
    api, api_settings, make_hotel, conversation, fake_turn
) -> None:  # type: ignore[no-untyped-def]
    from dataclasses import replace

    from hotelflow.api.ratelimit import limiter
    from hotelflow.api.settings import get_settings

    calls, holder = fake_turn
    h = make_hotel()
    holder["conv"] = conversation(h)
    holder["turn"] = TurnResult(holder["conv"], "ok", state={"messages": []})
    api.app_ref.dependency_overrides[get_settings] = lambda: replace(
        api_settings, rate_limit_per_min=2, trusted_proxy=True
    )
    ip = {"X-Forwarded-For": "10.0.0.1"}
    assert [_send(api, h.slug, headers=ip).status_code for _ in range(3)] == [200, 200, 429]
    limiter.reset()
    conv = str(holder["conv"])
    for n in range(2):  # the conversation's own budget, each message from a different IP
        res = _send(api, h.slug, conversation_id=conv, headers={"X-Forwarded-For": f"10.1.0.{n}"})
        assert res.status_code == 200
    res = _send(api, h.slug, conversation_id=conv, headers={"X-Forwarded-For": "10.1.0.9"})
    assert res.status_code == 429 and res.json()["code"] == "rate_limited"
    assert len(calls) == 4  # refused requests never reach the agent


def test_chat_message_validation(api, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    assert api.post(f"/api/{h.slug}/chat", json={"message": "hi"}).status_code == 422
    assert _send(api, h.slug, "x" * 4001).status_code == 422
    assert _send(api, h.slug, conversation_id="not-a-uuid").status_code == 422


def test_end_chat_ends_the_conversation(api, make_hotel, conversation, app_engine) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    conv = conversation(h)
    assert api.post(f"/api/{h.slug}/chat/{conv}/end").status_code == 204
    with tenant_session(h.id, app_engine) as s:
        assert s.get(Conversation, conv).status == "ended"  # type: ignore[union-attr]
    assert api.post(f"/api/{h.slug}/chat/{conv}/end").status_code == 204  # idempotent


def test_chat_view_quote_for_cancel_is_none() -> None:
    assert chat_view.quote_view({"reference": "HF-1", "check_in_date": "2027-01-08"}) is None


def test_model_failure_is_a_friendly_503_not_a_500(api, make_hotel, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from hotelflow.llm.gateway import QuotaExhausted

    def down(*_a: Any, **_k: Any) -> Any:
        raise QuotaExhausted("daily quota used")

    monkeypatch.setattr(chat_route, "handle_message", down)
    res = _send(api, make_hotel().slug)
    assert res.status_code == 503
    assert res.json() == {"code": "not_available", "message": chat_route.BUSY_MESSAGE}
