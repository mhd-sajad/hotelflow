"""Guest graph (SPEC §5.2): guards around the coordinator, its specialists and the responder.

::

    START → load_context → input_guard ─ refused ───────────────────────────► responder
                                       ├ hand-off signal ─► handoff ─► execute_plan
                                       ├ phone for hand-off ─► take_phone ──► responder
                                       └ else ─► coordinator ─► execute_plan
    execute_plan ─┬► concierge ──────────────────────┐
                  ├► reservation workflow nodes ────┤ (each task goes back to execute_plan)
                  ├► handoff ────────────────────────┘
                  └► responder (every task done; smalltalk tasks have no node)
    responder → output_guard ─ read-back waiting ─► confirm_gate (interrupt) ─► …
                             └ else ─► END

* ``load_context`` (code): the hotel's local date and time for this turn (BR-51), the
  conversation id, an empty one-task plan for the guard paths, and the call budget carried over
  from earlier turns.
* ``input_guard`` (code): ``guards/input.py``; a refusal counts as a clarification, so two in
  a row hand off (BR-40); hand-off signals go to ``handoff`` as a one-task plan.
* ``coordinator`` / ``execute_plan``: ``agents/coordinator.py`` (SPEC §5.3).
* ``concierge``: the Day 2 ReAct subgraph run for one task (``agents/concierge.py``).
* reservation: the fixed workflow (``agents/reservation.py``), entered by ``route_start``.
* ``responder``: one reply from all task results (``agents/responder.py``).
* ``output_guard`` (code): ``guards/output.py`` PII and claim checks on the reply, then the
  reply is added to ``messages``. A reply that fails is replaced by the safe fallback.
* ``confirm_gate`` is the **last** step of a turn that ends with a read-back: the guest sees
  the read-back (combined with any other answers of the turn) and the graph pauses there. The
  next message resumes it (``agents/session.py``). An answer about something else goes back to
  ``load_context`` and the coordinator, and the read-back keeps waiting (SPEC §5.2).
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime

from hotelflow.agents import reservation
from hotelflow.agents.concierge import concierge_task, route_after_concierge
from hotelflow.agents.coordinator import (
    coordinator,
    execute_plan,
    route_after_coordinator,
    route_plan,
)
from hotelflow.agents.handoff import find_phone, handoff, request_handoff, take_phone
from hotelflow.agents.responder import RESULT_KEY, responder, waiting_for_yes
from hotelflow.agents.state import GuestDeps, GuestState
from hotelflow.guards import injection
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
    text = _last_user_text(state)
    return {
        "conversation_id": str(deps.ctx.conversation_id or ""),
        "local_now": local_now,
        # The guard paths answer as task t1; the coordinator replaces this plan.
        "plan": [{"id": TASK_ID, "agent": "guard", "goal": text}],
        "current_task": 0,
        "task_results": {TASK_ID: {"status": "pending"}},  # this turn's reply starts empty
        "llm_calls": deps.budget.used,
    }


def input_guard(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    text = _last_user_text(state)
    with tracing.observe("node.input_guard", "span") as obs:
        check = check_input(text)
        obs.update(
            output={
                "category": check.category,
                "signals": sorted(check.signals),
                "injection_score": check.injection_score,
                "injection_flagged": check.injection_flagged,
            }
        )
        if check.injection_flagged:  # filterable in Langfuse (monitor and block mode)
            tracing.tag_trace(obs, [injection.FLAG_TAG])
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
            update.update(_handoff_task(reason))
        return update
    if check.signals:
        return _handoff_task(sorted(check.signals)[0])
    return {}


def _handoff_task(reason: str) -> dict[str, Any]:
    """A one-task plan run by the ``handoff`` node, which then returns to ``execute_plan``."""
    return {
        "plan": [{"id": TASK_ID, "agent": "handoff", "goal": reason}],
        "current_task": 0,
        "task_results": {TASK_ID: {"agent": "handoff", "status": "running", "goal": reason}},
        **request_handoff(reason),  # type: ignore[arg-type]
    }


def route_after_guard(state: GuestState) -> str:
    if (state.get("handoff") or {}).get("pending"):
        return "handoff"
    result = (state.get("task_results") or {}).get(TASK_ID) or {}
    if result.get("status") == "refused":
        return "responder"
    h = state.get("handoff") or {}
    if h.get("awaiting_phone") and find_phone(_last_user_text(state)):
        return "take_phone"
    return "coordinator"


def output_guard(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    result = (state.get("task_results") or {}).get(RESULT_KEY) or {}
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
    update: dict[str, Any] = {
        "messages": [{"role": "assistant", "content": text}],
        # Spent: a later turn that pauses before the responder must not send it again.
        "task_results": {RESULT_KEY: {"agent": "responder", "status": "sent"}},
    }
    if not check.ok:
        update["tool_log"] = [{"tool": "output_guard", "ok": False, "code": check.problems[0]}]
        if state.get("pending_action"):
            update["pending_action"] = None  # the guest never saw a valid read-back
    return update


def route_after_output(state: GuestState) -> str:
    return "confirm_gate" if waiting_for_yes(state) else "__end__"


def build_guest_graph(checkpointer: Any = None) -> Any:
    g = StateGraph(GuestState, context_schema=GuestDeps)
    g.add_node("load_context", load_context)
    g.add_node("input_guard", input_guard)
    g.add_node("coordinator", coordinator)
    g.add_node("execute_plan", execute_plan)
    g.add_node("concierge", concierge_task)
    g.add_node("handoff", handoff)
    reservation.add_workflow(g, end="execute_plan", gate="execute_plan", replan="load_context")
    g.add_node("take_phone", take_phone)
    g.add_node("responder", responder)
    g.add_node("output_guard", output_guard)
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "input_guard")
    g.add_conditional_edges(
        "input_guard",
        route_after_guard,
        ["handoff", "responder", "take_phone", "coordinator"],
    )
    g.add_conditional_edges("coordinator", route_after_coordinator, ["execute_plan", "handoff"])
    g.add_conditional_edges(
        "execute_plan",
        route_plan,
        ["concierge", "handoff", "responder", "coordinator", *reservation.ENTRY],
    )
    g.add_conditional_edges("concierge", route_after_concierge, ["execute_plan", "handoff"])
    g.add_edge("handoff", "execute_plan")
    g.add_edge("take_phone", "responder")
    g.add_edge("responder", "output_guard")
    g.add_conditional_edges("output_guard", route_after_output, ["confirm_gate", "__end__"])
    return g.compile(checkpointer=checkpointer)
