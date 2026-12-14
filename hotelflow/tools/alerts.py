"""``create_alert``: the manager hand-off alert (BR-41, SPEC §5.9). Called by code only.

The ``handoff`` node calls it with a reason decided by code (BR-40) and a summary built from the
conversation's tool log. It is idempotent: while an alert for the same conversation and reason
is ``open``, a repeat returns that alert (``already_open=True``) instead of a second one; the
unique index ``alerts_one_open_per_reason`` (migration 0004) backs this up under races.
The alert's ``conversation_id`` is the transcript link the portal shows. Every new alert is
also an ``audit_log`` row (SEC-09) and a ``tool_calls`` row (BR-43).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, select, text

from hotelflow.db.models import Alert, AuditLog, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.guards.pii import mask_phone_numbers
from hotelflow.tools.context import ToolContext
from hotelflow.tools.contracts import AlertCreated, CreateAlertArgs, ToolError


def create_alert(
    ctx: ToolContext, args: CreateAlertArgs, *, engine: Engine | None = None
) -> AlertCreated | ToolError:
    summary = mask_phone_numbers(args.summary)  # SEC-08: the portal list never shows full phones
    with tenant_session(ctx.hotel_id, engine) as s:
        if ctx.conversation_id is not None:
            s.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"alert:{ctx.conversation_id}:{args.reason}"},
            )
            open_id = s.scalar(
                select(Alert.id).where(
                    Alert.hotel_id == ctx.hotel_id,
                    Alert.conversation_id == ctx.conversation_id,
                    Alert.reason == args.reason,
                    Alert.status == "open",
                )
            )
            if open_id is not None:
                return AlertCreated(alert_id=open_id, already_open=True)
        alert = Alert(
            hotel_id=ctx.hotel_id,
            conversation_id=ctx.conversation_id,
            reason=args.reason,
            summary=summary,
            status="open",
        )
        s.add(alert)
        s.flush()
        detail: dict[str, Any] = {"reason": args.reason}
        s.add(
            AuditLog(
                hotel_id=ctx.hotel_id,
                actor=ctx.actor,
                action="alert.create",
                entity="alert",
                entity_id=alert.id,
                detail_json=detail,
            )
        )
        result = AlertCreated(alert_id=alert.id)
        if ctx.conversation_id is not None:
            s.add(
                ToolCall(
                    hotel_id=ctx.hotel_id,
                    conversation_id=ctx.conversation_id,
                    tool="create_alert",
                    args_json={"reason": args.reason, "summary": summary},
                    result_json=result.model_dump(mode="json"),
                    ok=True,
                )
            )
        return result
