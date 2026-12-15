"""Guest graph, Day 4 shape (SPEC §5.2): guards around the reservation workflow and hand-off.

::

    START → load_context → input_guard ─ blocked ──────────────► output_guard → END
                                       ├ hand-off signal ─► handoff ─┤
                                       ├ phone for hand-off ─► take_phone ─┤
                                       └ else ─► reservation workflow nodes ─┘
                                                  (agents/reservation.py, entered by route_start)

Day 5 puts the coordinator, ``execute_plan``, the concierge and the responder between
``input_guard`` and ``output_guard`` (SPEC §5.2-§5.3). Until then every allowed message is one
reservation task (``plan`` = one task), and messages that are not reservation requests get a
short "I can help with bookings" reply from the workflow.

* ``load_context`` (code): the hotel's local date and time for this turn (BR-51), the
  conversation id, the one-task plan, and the call budget carried over from earlier turns.
* ``input_guard`` (code): ``guards/input.py``; a refusal counts as a clarification, so two in
  a row hand off (BR-40); hand-off signals go to ``handoff``.
* ``output_guard`` (code): ``guards/output.py`` PII and claim checks on the turn's reply, then
  the reply is added to ``messages``. A reply that fails is replaced by the safe fallback.

A turn that pauses at the confirm gate ends inside the workflow (its read-back was checked when
it was phrased); the next message resumes it there (``agents/session.py``).
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime

from hotelflow.agents import reservation
from hotelflow.agents.handoff import find_phone, handoff, request_handoff, take_phone
from hotelflow.agents.state import GuestDeps, GuestState
from hotelflow.guards.input import check_input
from hotelflow.guards.output import SAFE_REPLY, check_output
from hotelflow.llm import tracing
from hotelflow.tools import contracts
from hotelflow.tools.contracts import ToolError

TASK_ID = "t1"


def _last_user_text(state: GuestState) -> str:
    return reservation._last_user_text(state)


def load_context(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    deps = runtime.context
    deps.budget.used = max(deps.budget.used, int(state.get("llm_calls") or 0))
    with tracing.observe("node.load_context", "span"):
        rules = contracts.invoke(
            "get_hotel_rules", deps.ctx, {}, now=reservation._now(deps), engine=deps.engine
        )
    local_now = "" if isinstance(rules, ToolError) else rules.local_now.isoformat()
    return {
        "conversation_id": str(deps.ctx.conversation_id or ""),
        "local_now": local_now,
        "plan": [{"id": TASK_ID, "agent": "reservation", "goal": _last_user_text(state)}],
        "current_task": 0,
        "task_results": {TASK_ID: {"status": "started"}},  # this turn's reply starts empty
        "llm_calls": deps.budget.used,
    }


def input_guard(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    text = _last_user_text(state)
    with tracing.observe("node.input_guard", "span") as obs:
        check = check_input(text)
        obs.update(output={"category": check.category, "signals": sorted(check.signals)})
    if not check.ok:
        count = int(state.get("clarifications_in_a_row") or 0) + 1
        update: dict[str, Any] = {
            "clarifications_in_a_row": count,
            "plan": [{"id": TASK_ID, "agent": "refusal", "goal": check.category}],
            "task_results": {
                TASK_ID: {"agent": "input_guard", "status": "refused", "reply": check.reply}
            },
            "tool_log": [{"tool": "input_guard", "ok": False, "code": check.category}],
        }
        if count >= reservation.MAX_CLARIFICATIONS:
            reason = "frustrated" if check.category == "abuse" else "clarification_loop"
            update.update(request_handoff(reason))  # type: ignore[arg-type]
        return update
    if check.signals:
        reason = sorted(check.signals)[0]
        return {
            "plan": [{"id": TASK_ID, "agent": "handoff", "goal": reason}],
            **request_handoff(reason),
        }
    return {}


def route_after_guard(state: GuestState) -> str:
    if (state.get("handoff") or {}).get("pending"):
        return "handoff"
    result = (state.get("task_results") or {}).get(TASK_ID) or {}
    if result.get("status") == "refused":
        return "output_guard"
    h = state.get("handoff") or {}
    if h.get("awaiting_phone") and find_phone(_last_user_text(state)):
        return "take_phone"
    return reservation.route_start(state)


def output_guard(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    result = (state.get("task_results") or {}).get(TASK_ID) or {}
    reply = result.get("reply")
    if not reply:
        return {}
    with tracing.observe("node.output_guard", "span") as obs:
        check = check_output(
            str(reply),
            reservation.this_turn_log(state),
            own_phones=reservation._own_phones(state),
            own_emails=[str((state.get("draft") or {}).get("email") or "")],
        )
        obs.update(output={"ok": check.ok, "problems": list(check.problems)})
    text = str(reply) if check.ok else SAFE_REPLY
    update: dict[str, Any] = {"messages": [{"role": "assistant", "content": text}]}
    if not check.ok:
        update["tool_log"] = [{"tool": "output_guard", "ok": False, "code": check.problems[0]}]
    return update


def build_guest_graph(checkpointer: Any = None) -> Any:
    g = StateGraph(GuestState, context_schema=GuestDeps)
    g.add_node("load_context", load_context)
    g.add_node("input_guard", input_guard)
    g.add_node("handoff", handoff)
    reservation.add_workflow(g, end="output_guard")
    g.add_node("take_phone", take_phone)
    g.add_node("output_guard", output_guard)
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "input_guard")
    g.add_conditional_edges(
        "input_guard",
        route_after_guard,
        ["handoff", "output_guard", "take_phone", *reservation.ENTRY],
    )
    g.add_edge("handoff", "output_guard")
    g.add_edge("take_phone", "output_guard")
    g.add_edge("output_guard", "__end__")
    return g.compile(checkpointer=checkpointer)
