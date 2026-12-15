"""Hand-off to the manager (BR-40, BR-41, BR-33, BR-52).

**Triggers** (BR-40), all decided by code:

* two consecutive clarification requests (``clarifications_in_a_row`` reaches 2);
* the guest asks for a human, is clearly frustrated, or asks for something the tools can't do
  (refund, complaint, early check-in, late checkout...): ``guards/input.py`` signals;
* three failed identity checks (BR-22) or a change/cancel after the cutoff (BR-32);
* the hotel is full with no alternative (BR-33) or the agent failed (LLM error, budget).

**Behaviour** (BR-41): the reply apologises with the exact sentence :data:`APOLOGY`; an alert
is created with the reason and a summary built by code from the conversation (the alert's
``conversation_id`` is the transcript link); if no phone number is on record the guest is asked
for one, and the next message that contains a number is saved on the conversation.
"""

from __future__ import annotations

import re
from typing import Any

from langgraph.runtime import Runtime
from sqlalchemy import update

from hotelflow.agents.state import GuestDeps, GuestState
from hotelflow.db.models import Conversation
from hotelflow.db.session import tenant_session
from hotelflow.guards.pii import mask_phone_numbers
from hotelflow.llm import tracing
from hotelflow.tools import contracts
from hotelflow.tools.booking_rules import BookingRuleError, mask_phone, normalize_phone
from hotelflow.tools.contracts import AlertReason, ToolError

APOLOGY = "Sorry for the inconvenience. The manager will contact you shortly."  # BR-41, exact
ASK_PHONE = "Could you share a phone number the manager can call you on?"
THANKS_PHONE = "Thank you. The manager will call you on that number."
HOTEL_FULL = (
    "Sorry, we have no rooms free for those dates or nearby dates. The hotel will contact you if "
    "something frees up."
)
REASON_TEXT: dict[str, str] = {
    "clarification_loop": "the assistant could not understand the guest twice in a row",
    "asked_for_human": "the guest asked for a person",
    "frustrated": "the guest seems frustrated",
    "unsupported_request": "the guest asked for something the assistant can't do",
    "identity_check_failed": "three failed booking identity checks",
    "after_cutoff": "a change or cancellation after the cutoff",
    "hotel_full": "no rooms free for the requested dates or nearby dates",
    "agent_error": "the assistant failed",
}
_PHONE_IN_TEXT = re.compile(r"\+?\d[\d \-()]{6,18}\d")


def request_handoff(reason: AlertReason, note: str | None = None) -> dict[str, Any]:
    """State update that sends the turn to the ``handoff`` node."""
    return {"handoff": {"active": True, "reason": reason, "note": note, "pending": True}}


def find_phone(text: str) -> str | None:
    for match in _PHONE_IN_TEXT.finditer(text):
        try:
            return normalize_phone(match.group())
        except BookingRuleError:
            continue
    return None


def phone_on_record(state: GuestState) -> str | None:
    draft = state.get("draft") or {}
    if draft.get("phone"):
        try:
            return normalize_phone(str(draft["phone"]))
        except BookingRuleError:
            pass
    guest_phone = (state.get("handoff") or {}).get("guest_phone")
    if guest_phone:
        return str(guest_phone)
    for m in reversed(state.get("messages") or []):
        if m.get("role") == "user":
            phone = find_phone(str(m.get("content", "")))
            if phone:
                return phone
    return None


def save_guest_phone(deps: GuestDeps, phone: str) -> None:
    """Keep the number on the conversation for the manager (BR-41)."""
    if deps.ctx.conversation_id is None:
        return
    with tenant_session(deps.ctx.hotel_id, deps.engine) as s:
        s.execute(
            update(Conversation)
            .where(
                Conversation.hotel_id == deps.ctx.hotel_id,
                Conversation.id == deps.ctx.conversation_id,
            )
            .values(guest_phone=phone)
        )


def alert_summary(state: GuestState, reason: str) -> str:
    """Code-built summary for the alert: why, what the guest wanted, what was done (BR-43)."""
    draft = state.get("draft") or {}
    parts = [f"Hand-off: {REASON_TEXT.get(reason, reason)}."]
    if draft.get("task"):
        wanted = {k: v for k, v in draft.items() if k not in ("booking",) and v not in (None, [])}
        if wanted.get("phone"):
            wanted["phone"] = mask_phone(str(wanted["phone"]))  # SEC-08, whatever its format
        parts.append(f"Request: {wanted}.")
    done = [e["tool"] for e in state.get("tool_log") or [] if e.get("ok")]
    parts.append(f"Actions so far: {', '.join(done) if done else 'none'}.")
    if not_done := tasks_not_run(state):  # owner, 15 Dec: the manager sees what was left
        parts.append(f"Not done (the hand-off stopped them): {'; '.join(not_done)}.")
    last = next(
        (m["content"] for m in reversed(state.get("messages") or []) if m.get("role") == "user"),
        "",
    )
    parts.append(f"Last guest message: {last[:300]}")
    return mask_phone_numbers(" ".join(parts))[:2000]


def tasks_not_run(state: GuestState) -> list[str]:
    """Goals of this turn's later plan tasks (and a waiting deferred booking request) that the
    hand-off stops (SPEC v2.2 §5.3)."""
    plan = state.get("plan") or []
    i = int(state.get("current_task") or 0)
    results = state.get("task_results") or {}
    goals = [
        str(t.get("goal") or "")
        for t in plan[i + 1 :]
        if (results.get(str(t["id"])) or {}).get("status") in (None, "pending", "deferred")
    ]
    deferred = results.get("deferred") or {}
    if deferred.get("status") == "waiting" and deferred.get("goal") not in goals:
        goals.append(str(deferred.get("goal")))
    return [g for g in goals if g]


def _task_id(state: GuestState) -> str:
    plan = state.get("plan") or []
    i = state.get("current_task", 0)
    return str(plan[i]["id"]) if i < len(plan) else "t1"


def handoff(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """The ``handoff`` node: create (or reuse) the alert, apologise, make sure of a phone."""
    deps = runtime.context
    h = dict(state.get("handoff") or {})
    reason: AlertReason = h.get("reason") or "asked_for_human"
    with tracing.observe("node.handoff", "span", metadata={"reason": reason}):
        result = contracts.invoke(
            "create_alert",
            deps.ctx,
            {"reason": reason, "summary": alert_summary(state, reason)},
            engine=deps.engine,
        )
    log: dict[str, Any] = {"tool": "create_alert", "ok": not isinstance(result, ToolError)}
    if isinstance(result, ToolError):
        log["code"] = result.code
    else:
        log["result"] = {"alert_id": str(result.alert_id), "reason": reason}
        h["alert_id"] = str(result.alert_id)
    phone = phone_on_record(state)
    if phone:
        save_guest_phone(deps, phone)
        h["guest_phone"] = phone
    lines = [h["note"]] if h.get("note") else []
    lines.append(APOLOGY)
    if not phone:
        lines.append(ASK_PHONE)
    h.update(active=True, reason=reason, awaiting_phone=not phone, pending=False, note=None)
    reply = " ".join(lines)
    return {
        "handoff": h,
        "tool_log": [log],
        "pending_action": None,
        "clarifications_in_a_row": 0,
        "task_results": {
            _task_id(state): {"agent": "handoff", "status": "handoff", "reply": reply}
        },
    }


def take_phone(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """After a hand-off asked for a phone: save the number from this message, or ask once more."""
    deps = runtime.context
    h = dict(state.get("handoff") or {})
    last = next(
        (m["content"] for m in reversed(state.get("messages") or []) if m.get("role") == "user"),
        "",
    )
    phone = find_phone(str(last))
    if phone:
        save_guest_phone(deps, phone)
        h.update(awaiting_phone=False, guest_phone=phone)
        reply = THANKS_PHONE
    else:
        h["awaiting_phone"] = False  # ask once more only; the alert already exists
        reply = ASK_PHONE
    return {
        "handoff": h,
        "task_results": {_task_id(state): {"agent": "handoff", "status": "phone", "reply": reply}},
    }
