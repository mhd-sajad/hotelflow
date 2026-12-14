"""BR-41 / SPEC §5.9 create_alert: one open alert per conversation and reason, phones masked."""

from __future__ import annotations

from sqlalchemy import select

from hotelflow.db.models import Alert, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.tools import contracts
from hotelflow.tools.contracts import AlertCreated


def test_br41_create_alert_is_idempotent_per_open_reason(
    app_engine, make_hotel, conversation
) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    conv = conversation(h)
    ctx = h.ctx(conversation_id=conv)
    args = {"reason": "asked_for_human", "summary": "Guest on 98765 43210 wants a person"}
    a1 = contracts.invoke("create_alert", ctx, args, engine=app_engine)
    a2 = contracts.invoke("create_alert", ctx, args, engine=app_engine)
    a3 = contracts.invoke("create_alert", ctx, {**args, "reason": "frustrated"}, engine=app_engine)
    assert isinstance(a1, AlertCreated) and isinstance(a2, AlertCreated)
    assert a2.alert_id == a1.alert_id and a2.already_open and not a1.already_open
    assert isinstance(a3, AlertCreated) and a3.alert_id != a1.alert_id
    with tenant_session(h.id, app_engine) as s:
        rows = s.scalars(select(Alert).where(Alert.hotel_id == h.id)).all()
        logged = s.scalars(select(ToolCall.tool).where(ToolCall.conversation_id == conv)).all()
    assert len(rows) == 2 and all(r.status == "open" for r in rows)
    assert all("98765" not in r.summary and "3210" in r.summary for r in rows)  # SEC-08
    assert logged == ["create_alert", "create_alert"]
    # Once resolved, the same reason may open a new alert.
    with tenant_session(h.id, app_engine) as s:
        s.get(Alert, a1.alert_id).status = "resolved"  # type: ignore[union-attr]
    a4 = contracts.invoke("create_alert", ctx, args, engine=app_engine)
    assert isinstance(a4, AlertCreated) and a4.alert_id != a1.alert_id


def test_sec02_create_alert_is_not_llm_callable() -> None:
    assert not contracts.TOOL_CONTRACTS["create_alert"].llm_callable
