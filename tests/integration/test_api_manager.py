"""Day 5 API, staff side: manager portal routes, documents, housekeeping view (SPEC §8,
§11.1; BR-02, BR-11, BR-41, BR-43, BR-61/62, BR-70; SEC-08, SEC-09; AC-06, AC-12, AC-13, AC-17)."""

from __future__ import annotations

import io
import uuid
from datetime import timedelta
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import event, select

from hotelflow.api.routes import documents as doc_routes
from hotelflow.db.models import Alert, AuditLog, Booking, Conversation, Document, Message, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking
from hotelflow.tools.contracts import NewBookingArgs
from tests.conftest import TEST_EXTRAS


def _book(
    h: Any, engine: Any, check_in: Any, nights: int = 2, extras: Any = (), conv: Any = None
) -> Any:
    res = booking.create_booking(
        h.ctx(conversation_id=conv),
        NewBookingArgs(
            guest_name="Asha Rao",
            phone="+919876543210",
            room_type="Deluxe",
            check_in=check_in,
            check_out=check_in + timedelta(days=nights),
            adults=2,
            extras=list(extras),
        ),
        engine=engine,
    )
    assert not hasattr(res, "code"), res
    return res


def _today(api: Any, h: Any, hdr: Any) -> Any:
    from datetime import date

    return date.fromisoformat(api.get(f"/api/{h.slug}/room-grid", headers=hdr).json()["date"])


# ------------------------------------------------------------------ settings + inventory


def test_settings_read_and_update_with_audit(api, make_hotel, staff_headers, app_engine) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    s = api.get(f"/api/{h.slug}/settings", headers=hdr).json()
    assert s["checkin_time"] == "12:00" and s["cancel_cutoff_h"] == 24 and s["listed"] is False
    body = {
        "name": "New Name",
        "checkin_time": "14:00",
        "checkout_time": "10:30",
        "cancel_cutoff_h": 48,
        "max_advance_days": 120,
        "listed": True,
    }
    out = api.put(f"/api/{h.slug}/settings", headers=hdr, json=body).json()
    assert out["checkin_time"] == "14:00" and out["listed"] is True and out["slug"] == h.slug
    bad = api.put(f"/api/{h.slug}/settings", headers=hdr, json={**body, "checkout_time": "15:00"})
    assert bad.status_code == 422  # checkout after check-in (BR-02)
    with tenant_session(h.id, app_engine) as ss:
        acts = ss.scalars(select(AuditLog.action).where(AuditLog.hotel_id == h.id)).all()
    assert "update_settings" in acts


def test_room_types_rooms_and_extras(api, make_hotel, staff_headers) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel(extras=TEST_EXTRAS)
    hdr = staff_headers(h)
    rt = {
        "name": "Garden",
        "capacity_adults": 2,
        "capacity_children": 1,
        "description": "Garden view",
        "nightly_price": "4200.00",
    }
    made = api.post(f"/api/{h.slug}/room-types", headers=hdr, json=rt)
    assert made.status_code == 201 and made.json()["room_count"] == 0
    rt_id = made.json()["id"]
    assert (
        api.post(f"/api/{h.slug}/room-types", headers=hdr, json=rt).json()["code"] == "name_taken"
    )
    upd = api.put(
        f"/api/{h.slug}/room-types/{rt_id}", headers=hdr, json={**rt, "nightly_price": "4500"}
    )
    assert upd.json()["nightly_price"] == "4500.00"
    room = api.post(
        f"/api/{h.slug}/rooms",
        headers=hdr,
        json={"room_type_id": rt_id, "number": "G1", "floor": 0},
    )
    assert room.status_code == 201 and room.json()["status"] == "ready"
    dup = api.post(
        f"/api/{h.slug}/rooms",
        headers=hdr,
        json={"room_type_id": rt_id, "number": "G1", "floor": 0},
    )
    assert dup.json()["code"] == "number_taken"
    types = {t["name"]: t for t in api.get(f"/api/{h.slug}/room-types", headers=hdr).json()}
    assert types["Garden"]["room_count"] == 1 and types["Deluxe"]["room_count"] == 2
    oos = api.put(
        f"/api/{h.slug}/rooms/{room.json()['id']}",
        headers=hdr,
        json={"room_type_id": rt_id, "number": "G1", "floor": 0, "status": "out_of_service"},
    )
    assert oos.json()["status"] == "out_of_service"
    extras = {x["key"]: x for x in api.get(f"/api/{h.slug}/extras", headers=hdr).json()}
    assert extras["spa"]["active"] is False and extras["breakfast"]["price"] == "450.00"
    x = {
        "key": "late_checkout",
        "name": "Late checkout",
        "description": "",
        "price": "700",
        "unit": "per_stay",
        "active": True,
    }
    assert api.post(f"/api/{h.slug}/extras", headers=hdr, json=x).status_code == 201
    assert api.post(f"/api/{h.slug}/extras", headers=hdr, json=x).json()["code"] == "extra_taken"
    bad_key = api.post(f"/api/{h.slug}/extras", headers=hdr, json={**x, "key": "Late Checkout"})
    assert bad_key.status_code == 422
    off = api.put(
        f"/api/{h.slug}/extras/{extras['breakfast']['id']}",
        headers=hdr,
        json={**{k: extras["breakfast"][k] for k in x}, "active": False},
    )
    assert off.json()["active"] is False


def _png(size: tuple[int, int] = (2400, 1200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 150, 50)).save(buf, "PNG")
    return buf.getvalue()


def test_room_type_photo_is_checked_resized_and_served(
    api, make_hotel, staff_headers, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    h = make_hotel()
    hdr = staff_headers(h)
    rt_id = h.room_types["Deluxe"]
    res = api.put(
        f"/api/{h.slug}/room-types/{rt_id}/image",
        headers=hdr,
        files={"file": ("room.png", _png(), "image/png")},
    )
    assert res.status_code == 200, res.text
    url = res.json()["image_url"]
    assert url.startswith("/media/rooms/") and url.endswith(".webp")
    with Image.open(tmp_path / "rooms" / url.rsplit("/", 1)[1]) as img:
        assert max(img.size) == 1600
    assert api.get(f"/api/{h.slug}/public").json()["room_types"][0]["image_url"] == url
    fake = api.put(
        f"/api/{h.slug}/room-types/{rt_id}/image",
        headers=hdr,
        files={"file": ("x.png", b"<?php echo 1; ?>", "image/png")},
    )
    assert fake.status_code == 415


# ------------------------------------------------------------------ grid, bookings (AC-13)


def test_ac13_room_grid_states(api, make_hotel, staff_headers, app_engine) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel(out_of_service=("102",))
    hdr = staff_headers(h)
    today = _today(api, h, hdr)
    b = _book(h, app_engine, today + timedelta(days=3))
    grid = api.get(f"/api/{h.slug}/room-grid?date={today + timedelta(days=4)}", headers=hdr).json()
    states = {t["number"]: t["state"] for t in grid["rooms"]}
    assert states == {"101": "booked", "102": "out_of_service", "301": "free"}
    tile = next(t for t in grid["rooms"] if t["number"] == "101")
    assert tile["guest_name"] == "Asha Rao" and tile["booking_id"]
    # checkout day: the room is free that night (BR-10 range ends at checkout)
    after = api.get(f"/api/{h.slug}/room-grid?date={today + timedelta(days=5)}", headers=hdr)
    assert {t["number"]: t["state"] for t in after.json()["rooms"]}["101"] == "free"
    assert b.reference


def test_a_long_bookings_list_is_compressed_and_reads_extras_in_one_query(
    api, make_hotel, staff_headers, app_engine
) -> None:  # type: ignore[no-untyped-def]
    """23 Dec: the full list (150 KB) was cut off on Azure and ran one extras query per row."""
    h = make_hotel(extras=TEST_EXTRAS)
    hdr = staff_headers(h)
    today = _today(api, h, hdr)
    for i in range(6):
        extras = [{"extra": "breakfast"}] if i % 2 == 0 else []
        _book(h, app_engine, today + timedelta(days=3 + 2 * i), extras=extras)
    queries: list[str] = []

    def record(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        if "FROM booking_extras" in statement:
            queries.append(statement)

    event.listen(app_engine, "before_cursor_execute", record)
    try:
        r = api.get(f"/api/{h.slug}/bookings", headers={**hdr, "Accept-Encoding": "gzip"})
    finally:
        event.remove(app_engine, "before_cursor_execute", record)
    assert r.headers["content-encoding"] == "gzip"
    assert int(r.headers["content-length"]) < len(r.content) / 3
    rows = r.json()
    assert len(rows) == 6 and sorted(len(b["extras"]) for b in rows) == [0, 0, 0, 1, 1, 1]
    assert len(queries) == 1


def test_bookings_list_masks_phone_filters_and_actions(
    api, make_hotel, staff_headers, app_engine
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel(extras=TEST_EXTRAS)
    hdr = staff_headers(h)
    today = _today(api, h, hdr)
    b = _book(h, app_engine, today + timedelta(days=3), extras=[{"extra": "breakfast"}])
    rows = api.get(f"/api/{h.slug}/bookings", headers=hdr).json()
    assert len(rows) == 1
    row = rows[0]
    assert row["phone_masked"].endswith("3210") and "98765" not in str(row)  # SEC-08
    assert row["extras"][0]["key"] == "breakfast" and row["price_total"] == str(b.price_total)
    assert api.get(f"/api/{h.slug}/bookings?q=asha", headers=hdr).json()[0]["id"] == row["id"]
    assert api.get(f"/api/{h.slug}/bookings?q=zzz", headers=hdr).json() == []
    assert api.get(f"/api/{h.slug}/bookings?status=cancelled", headers=hdr).json() == []
    far = today + timedelta(days=30)
    assert api.get(f"/api/{h.slug}/bookings?from={far}", headers=hdr).json() == []
    act = lambda a: api.post(f"/api/{h.slug}/bookings/{row['id']}/{a}", headers=hdr)  # noqa: E731
    assert act("check-out").json()["code"] == "invalid_status"
    assert act("check-in").json()["status"] == "checked_in"
    assert act("cancel").status_code == 409
    assert act("check-out").json()["status"] == "completed"
    assert act("explode").status_code == 404
    with tenant_session(h.id, app_engine) as s:
        acts = s.scalars(select(AuditLog.action).where(AuditLog.actor == "manager")).all()
    assert {"booking.check_in", "booking.check_out"} <= set(acts)


def test_manager_cancel_ignores_guest_cutoff(api, make_hotel, staff_headers, app_engine) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    b = _book(h, app_engine, _today(api, h, hdr) + timedelta(days=1))
    with tenant_session(h.id, app_engine) as s:
        bid = s.scalar(select(Booking.id).where(Booking.reference == b.reference))
    assert (
        api.post(f"/api/{h.slug}/bookings/{bid}/cancel", headers=hdr).json()["status"]
        == "cancelled"
    )
    dash = api.get(f"/api/{h.slug}/dashboard", headers=hdr).json()
    assert dash["today"]["cancellations"] == 1


# ------------------------------------------------------------------ conversations, alerts


def test_conversation_detail_actions_from_tool_log(
    api, make_hotel, staff_headers, conversation, app_engine
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    conv = conversation(h)
    b = _book(h, app_engine, _today(api, h, hdr) + timedelta(days=5), conv=conv)
    with tenant_session(h.id, app_engine) as s:
        s.add_all(
            [
                Message(hotel_id=h.id, conversation_id=conv, role="user", content="book please"),
                Message(hotel_id=h.id, conversation_id=conv, role="assistant", content="Done"),
            ]
        )
        c = s.get(Conversation, conv)
        c.guest_phone, c.summary, c.outcome = "+919876543210", "Booked a Deluxe.", "booked"  # type: ignore[union-attr]
    lst = api.get(f"/api/{h.slug}/conversations", headers=hdr).json()
    assert lst[0]["guest_phone_masked"].endswith("3210") and "98765" not in str(lst)
    d = api.get(f"/api/{h.slug}/conversations/{conv}", headers=hdr).json()
    assert [m["role"] for m in d["transcript"]] == ["user", "assistant"]
    assert d["actions"][0]["tool"] == "create_booking"
    assert d["actions"][0]["summary"].startswith(f"Booked ({b.reference}")
    assert (
        api.get(f"/api/{h.slug}/dashboard", headers=hdr).json()["recent_conversations"][0][
            "outcome"
        ]
        == "booked"
    )


def test_alert_status_moves(api, make_hotel, staff_headers, conversation, app_engine) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    with tenant_session(h.id, app_engine) as s:
        a = Alert(
            hotel_id=h.id, conversation_id=conversation(h), reason="asked_for_human", summary="x"
        )
        s.add(a)
        s.flush()
        aid = a.id
    assert api.get(f"/api/{h.slug}/dashboard", headers=hdr).json()["open_alerts"][0]["id"] == str(
        aid
    )
    patch = lambda st: api.patch(f"/api/{h.slug}/alerts/{aid}", headers=hdr, json={"status": st})  # noqa: E731
    assert patch("taken").json()["status"] == "taken"
    assert patch("resolved").json()["status"] == "resolved"
    assert patch("open").status_code == 409
    assert patch("bogus").status_code == 422


def test_alert_shows_the_guests_call_back_number(
    api, make_hotel, staff_headers, conversation, app_engine
) -> None:  # type: ignore[no-untyped-def]
    # BR-41: the manager calls the guest back, so the alert carries the number they left
    # (owner, 16 Dec QA). An alert without a conversation or number has none.
    h = make_hotel()
    hdr = staff_headers(h)
    conv = conversation(h)
    with tenant_session(h.id, app_engine) as s:
        c = s.get(Conversation, conv)
        c.guest_phone = "+919876543210"  # type: ignore[union-attr]
        s.add(Alert(hotel_id=h.id, conversation_id=conv, reason="asked_for_human", summary="x"))
        s.add(Alert(hotel_id=h.id, conversation_id=None, reason="unsupported_request", summary="y"))
    alerts = api.get(f"/api/{h.slug}/alerts", headers=hdr).json()
    by_reason = {a["reason"]: a["callback_phone"] for a in alerts}
    assert by_reason == {"asked_for_human": "+919876543210", "unsupported_request": None}
    dash = api.get(f"/api/{h.slug}/dashboard", headers=hdr).json()["open_alerts"]
    assert {a["callback_phone"] for a in dash} == {"+919876543210", None}


def test_dashboard_counts(api, make_hotel, staff_headers, app_engine) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel(out_of_service=("301",))
    hdr = staff_headers(h)
    today = _today(api, h, hdr)
    _book(h, app_engine, today, nights=1)
    d = api.get(f"/api/{h.slug}/dashboard", headers=hdr).json()
    assert d["date"] == str(today)
    assert len(d["arrivals"]) == 1 and d["departures"] == []
    assert d["occupancy"] == {"booked": 1, "available": 1, "out_of_service": 1}
    assert d["today"]["chat_bookings"] == 1 and d["today"]["pending_requests"] is None


def test_manager_chat_waits_for_the_manager_agent(
    api, make_hotel, staff_headers, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    import sys
    import types

    h = make_hotel()
    hdr = staff_headers(h)
    seen: dict[str, Any] = {}

    def fake(hotel_id, message, *, history=None, engine=None):  # type: ignore[no-untyped-def]
        seen.update(hotel_id=hotel_id, message=message, history=history)
        return "12 rooms booked tonight."

    mod = types.ModuleType("hotelflow.agents.manager")
    mod.run_manager_turn = fake  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "hotelflow.agents.manager", mod)
    res = api.post(
        f"/api/{h.slug}/manager/chat",
        headers=hdr,
        json={"message": "How full are we?", "history": [{"role": "user", "content": "hi"}]},
    )
    assert res.json() == {"reply": "12 rooms booked tonight."}
    assert seen["hotel_id"] == h.id and seen["history"] == [{"role": "user", "content": "hi"}]
    monkeypatch.setitem(sys.modules, "hotelflow.agents.manager", None)  # not built yet → 503
    assert (
        api.post(f"/api/{h.slug}/manager/chat", headers=hdr, json={"message": "x"}).status_code
        == 503
    )


# ------------------------------------------------------------------ documents (AC-12, AC-17)


def test_upload_runs_ingestion_in_background_and_skips_duplicates(
    api, make_hotel, staff_headers, app_engine, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    jobs: list[Any] = []
    monkeypatch.setattr(doc_routes, "run_ingestion", lambda *a: jobs.append(a))
    pdf = b"%PDF-1.4 fake policy bytes"
    res = api.post(
        f"/api/{h.slug}/documents",
        headers=hdr,
        files={"file": ("policies.pdf", pdf, "application/pdf")},
    )
    assert res.status_code == 202 and res.json()["duplicate"] is False
    doc = res.json()["document"]
    assert doc["status"] == "uploaded" and doc["version"] == 1 and len(jobs) == 1
    from hotelflow.rag.ingest import content_hash

    with tenant_session(h.id, app_engine) as s:  # pretend the job finished
        d = s.get(Document, uuid.UUID(doc["id"]))
        d.status, d.content_hash = "ready", content_hash(pdf)  # type: ignore[union-attr]
    again = api.post(
        f"/api/{h.slug}/documents",
        headers=hdr,
        files={"file": ("copy.pdf", pdf, "application/pdf")},
    )
    assert again.json()["duplicate"] is True and again.json()["document"]["id"] == doc["id"]
    assert len(jobs) == 1
    big = api.post(
        f"/api/{h.slug}/documents",
        headers=hdr,
        files={"file": ("big.pdf", b"%PDF" + b"0" * (10 * 1024 * 1024), "application/pdf")},
    )
    assert big.status_code == 413
    # Archive: the live document stops being used; coverage re-runs in the background.
    reruns: list[Any] = []
    monkeypatch.setattr(doc_routes, "run_coverage", lambda *a: reruns.append(a))
    arch = api.post(f"/api/{h.slug}/documents/{doc['id']}/archive", headers=hdr)
    assert arch.json()["status"] == "superseded" and len(reruns) == 1
    assert api.post(f"/api/{h.slug}/documents/{doc['id']}/archive", headers=hdr).status_code == 409
    # ...and the same file can be uploaded again.
    assert (
        api.post(
            f"/api/{h.slug}/documents",
            headers=hdr,
            files={"file": ("policies.pdf", pdf, "application/pdf")},
        ).json()["duplicate"]
        is False
    )


def test_real_ingestion_job_with_offline_models(
    api, make_hotel, staff_headers, app_engine, hash_embedder, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import DEMO_PDF

    monkeypatch.setattr(doc_routes, "default_embedder", lambda: hash_embedder)
    h = make_hotel()
    hdr = staff_headers(h)
    from hotelflow.api.deps import get_gateway

    api.app_ref.dependency_overrides[get_gateway] = lambda: None  # no tagger, no coverage judge
    res = api.post(
        f"/api/{h.slug}/documents",
        headers=hdr,
        files={"file": ("lakeview.pdf", DEMO_PDF["lakeview"].read_bytes(), "application/pdf")},
    )
    docs = api.get(f"/api/{h.slug}/documents", headers=hdr).json()
    assert res.status_code == 202 and docs[0]["status"] == "ready" and docs[0]["page_count"]


def test_coverage_get_and_save(api, make_hotel, staff_headers, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    saved: dict[str, Any] = {}
    monkeypatch.setattr(
        doc_routes.coverage,
        "save_manager_answers",
        lambda ctx, answers, **kw: saved.update(answers=answers, role=ctx.role),
    )
    monkeypatch.setattr(doc_routes, "default_embedder", lambda: None)
    assert api.get(f"/api/{h.slug}/documents/coverage", headers=hdr).json() == []
    ok = api.put(
        f"/api/{h.slug}/documents/coverage",
        headers=hdr,
        json={"answers": [{"question_key": "pets", "answer": "Small dogs welcome."}]},
    )
    assert ok.status_code == 200 and saved == {
        "answers": {"pets": "Small dogs welcome."},
        "role": "manager",
    }
    bad = api.put(
        f"/api/{h.slug}/documents/coverage",
        headers=hdr,
        json={"answers": [{"question_key": "casino", "answer": "x"}]},
    )
    assert bad.status_code == 422


# ------------------------------------------------------------------ housekeeping (owner 15 Dec)


def test_housekeeping_read_only_view_without_guest_details(
    api, make_hotel, staff_headers, app_engine
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hk = staff_headers(h, "housekeeping")
    today = _today(api, h, staff_headers(h))
    _book(h, app_engine, today, nights=1)
    res = api.get(f"/api/{h.slug}/housekeeping/today", headers=hk)
    assert res.status_code == 200
    body = res.json()
    assert body["arrivals"][0]["room_number"] == "101" and body["checkout_time"] == "11:00"
    assert {r["number"]: r["state"] for r in body["rooms"]}["101"] == "booked"
    assert "Asha" not in res.text and "3210" not in res.text
    # housekeeping can't use manager routes
    for path in ("dashboard", "bookings", "settings", "conversations", "alerts", "documents"):
        assert api.get(f"/api/{h.slug}/{path}", headers=hk).status_code == 403, path


@pytest.mark.parametrize("path", ["dashboard", "bookings", "room-grid", "documents"])
def test_staff_routes_need_login(api, make_hotel, path) -> None:  # type: ignore[no-untyped-def]
    assert api.get(f"/api/{make_hotel().slug}/{path}").status_code == 401


def test_tool_log_actions_never_show_phone(
    api, make_hotel, staff_headers, conversation, app_engine
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    hdr = staff_headers(h)
    conv = conversation(h)
    with tenant_session(h.id, app_engine) as s:
        s.add(
            ToolCall(
                hotel_id=h.id,
                conversation_id=conv,
                tool="find_booking",
                args_json={"phone": "***3210"},
                result_json={"code": "not_verified"},
                ok=False,
            )
        )
    d = api.get(f"/api/{h.slug}/conversations/{conv}", headers=hdr).json()
    assert d["actions"][0]["summary"] == "Looked up a booking (failed: not_verified)"


def test_photo_with_too_many_pixels_is_refused_before_decoding(
    api, make_hotel, staff_headers, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path))
    h = make_hotel()
    buf = io.BytesIO()
    Image.new("1", (8000, 8000)).save(buf, "PNG")  # 64 MP, a few KB on disk
    res = api.put(
        f"/api/{h.slug}/room-types/{h.room_types['Deluxe']}/image",
        headers=staff_headers(h),
        files={"file": ("bomb.png", buf.getvalue(), "image/png")},
    )
    assert res.status_code == 415
    assert not (tmp_path / "rooms").exists()


@pytest.mark.parametrize(
    ("method", "path", "limit"),
    [
        ("post", "documents", 10 * 1024 * 1024),
        ("put", "room-types/{rt}/image", 5 * 1024 * 1024),
    ],
)
def test_oversized_upload_is_refused_from_its_headers(
    api, make_hotel, staff_headers, method, path, limit
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    url = f"/api/{h.slug}/" + path.format(rt=h.room_types["Deluxe"])
    res = getattr(api, method)(
        url,
        headers=staff_headers(h),
        files={"file": ("big.bin", b"\0" * (limit + 200 * 1024), "application/pdf")},
    )
    assert res.status_code == 413 and res.json()["code"] == "file_too_large"
