"""Concierge agent (SPEC §5.5, AC-04): a LangGraph tool loop for hotel information.

``concierge_agent`` (LLM with ``search_hotel_docs``, ``get_hotel_rules``, ``get_room_types``,
``get_extras``)
⇄ ``concierge_tools`` (code runs the requested tools) until the model answers without a tool
call, or ``MAX_TOOL_ROUNDS`` is reached (then one last call without tools).

* The hotel and role travel in the LangGraph **runtime context** (:class:`ConciergeDeps`), never
  in graph state or a tool schema (SEC-02).
* The system prompt carries the hotel's local date/time (BR-51); times and the cancellation
  cutoff come from ``get_hotel_rules`` (database), not the PDF.
* Retrieved passages are collected in ``retrieved`` so evals can score the exact contexts.
* Citations are added by code (``agents/citations.py``): the final answer ends with
  ``Source: <section>`` for the document passages it used (owner QA, 16 Dec).
* LLM failures or a spent call budget give a safe reply and set ``handoff`` (BR-40, Day 3).

Day 4 mounts this subgraph in the guest graph, where the coordinator sends it tasks (SPEC §5.3).
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypedDict
from zoneinfo import ZoneInfo

from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy import Engine, select

from hotelflow.agents.citations import with_sources
from hotelflow.db.models import Hotel
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.llm.gateway import CallBudget, LLMError, LLMGateway, default_gateway
from hotelflow.llm.prompts import Prompt, get_prompt
from hotelflow.rag.embed import Embedder
from hotelflow.tools.context import ToolContext
from hotelflow.tools.rag import CONCIERGE_TOOLS, run_concierge_tool

MAX_TOOL_ROUNDS = 3
FALLBACK_REPLY = (
    "Sorry, I can't answer that right now. I can pass your question to the hotel manager, "
    "who will contact you."
)


class ConciergeState(TypedDict, total=False):
    messages: Annotated[list[dict[str, Any]], operator.add]
    retrieved: Annotated[list[dict[str, Any]], operator.add]
    tool_rounds: int
    llm_calls: int
    prompt_version: str
    handoff: bool
    reply: str


@dataclass
class ConciergeDeps:
    """Injected by code for one turn. The model can't see or change any of it."""

    ctx: ToolContext
    gateway: LLMGateway = field(default_factory=default_gateway)
    embedder: Embedder | None = None
    engine: Engine | None = None
    now: datetime | None = None
    budget: CallBudget = field(default_factory=CallBudget)


def _system_prompt(deps: ConciergeDeps) -> tuple[Prompt, dict[str, str]]:
    with tenant_session(deps.ctx.hotel_id, deps.engine) as s:
        hotel = s.scalars(select(Hotel).where(Hotel.id == deps.ctx.hotel_id)).one()
        name, tz = hotel.name, hotel.timezone
    now = (deps.now or datetime.now(UTC)).astimezone(ZoneInfo(tz))
    prompt = get_prompt("concierge")
    return prompt, {
        "hotel_name": name,
        "hotel_now": now.strftime("%A %d %B %Y, %H:%M"),
        "hotel_timezone": tz,
    }


def _assistant_message(message: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"role": "assistant", "content": message.content or ""}
    if message.tool_calls:
        out["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
            }
            for tc in message.tool_calls
        ]
    return out


def concierge_agent(state: ConciergeState, runtime: Runtime[ConciergeDeps]) -> dict[str, Any]:
    deps = runtime.context
    prompt, variables = _system_prompt(deps)
    system = prompt.compile(**variables)
    rounds = state.get("tool_rounds", 0)
    use_tools = rounds < MAX_TOOL_ROUNDS
    with tracing.observe("node.concierge_agent", "agent", metadata={"tool_round": rounds}):
        try:
            result = deps.gateway.chat(
                system + state["messages"],
                prompt=prompt,
                budget=deps.budget,
                tools=CONCIERGE_TOOLS if use_tools else None,
                name="llm.concierge",
            )
        except LLMError:
            return {
                "messages": [{"role": "assistant", "content": FALLBACK_REPLY}],
                "reply": FALLBACK_REPLY,
                "handoff": True,
                "llm_calls": deps.budget.used,
                "prompt_version": prompt.version,
            }
    message = _assistant_message(result.message)
    update: dict[str, Any] = {
        "messages": [message],
        "llm_calls": deps.budget.used,
        "prompt_version": prompt.version,
    }
    if not message.get("tool_calls"):
        content = message["content"].strip()
        # Citations by code (owner QA, 16 Dec): the sections of the passages the answer used.
        update["reply"] = (
            with_sources(content, state.get("retrieved") or []) if content else FALLBACK_REPLY
        )
    return update


def concierge_tools(state: ConciergeState, runtime: Runtime[ConciergeDeps]) -> dict[str, Any]:
    deps = runtime.context
    last = state["messages"][-1]
    tool_messages: list[dict[str, Any]] = []
    retrieved: list[dict[str, Any]] = []
    for call in last.get("tool_calls", []):
        fn = call["function"]
        out = run_concierge_tool(
            deps.ctx, fn["name"], fn["arguments"], embedder=deps.embedder, engine=deps.engine
        )
        tool_messages.append({"role": "tool", "tool_call_id": call["id"], "content": out.content})
        retrieved += [
            {"section_title": c.section_title, "content": c.content, "similarity": c.similarity}
            for c in out.chunks
        ]
        if fn["name"] in ("get_hotel_rules", "get_room_types", "get_extras") and out.ok:
            # Database facts are context too (evals check the answer is grounded in them).
            retrieved.append(
                {"section_title": fn["name"], "content": out.content, "similarity": 1.0}
            )
    return {
        "messages": tool_messages,
        "retrieved": retrieved,
        "tool_rounds": state.get("tool_rounds", 0) + 1,
    }


def _route(state: ConciergeState) -> Literal["concierge_tools", "__end__"]:
    last = state["messages"][-1]
    return "concierge_tools" if last.get("tool_calls") and not state.get("reply") else "__end__"


def build_concierge_graph() -> Any:
    graph = StateGraph(ConciergeState, context_schema=ConciergeDeps)
    graph.add_node("concierge_agent", concierge_agent)
    graph.add_node("concierge_tools", concierge_tools)
    graph.add_edge(START, "concierge_agent")
    graph.add_conditional_edges("concierge_agent", _route)
    graph.add_edge("concierge_tools", "concierge_agent")
    return graph.compile()


_graph: Any = None


def concierge_graph() -> Any:
    global _graph
    if _graph is None:
        _graph = build_concierge_graph()
    return _graph


@dataclass(frozen=True)
class ConciergeAnswer:
    reply: str
    contexts: list[dict[str, Any]]
    tools_called: list[str]
    prompt_version: str
    llm_calls: int
    handoff: bool


def answer_question(
    question: str,
    deps: ConciergeDeps,
    *,
    history: list[dict[str, Any]] | None = None,
) -> ConciergeAnswer:
    """Run one concierge turn in its own Langfuse trace (used by evals and, Day 3, the graph)."""
    scope = tracing.TraceScope(deps.ctx.hotel_id, deps.ctx.conversation_id)
    with tracing.trace_turn("concierge.turn", scope, input={"question": question}) as root:
        state = concierge_graph().invoke(
            {"messages": [*(history or []), {"role": "user", "content": question}]},
            context=deps,
        )
        root.update(output={"reply": state.get("reply")})
    tools = [
        tc["function"]["name"]
        for m in state["messages"]
        if m["role"] == "assistant"
        for tc in m.get("tool_calls", [])
    ]
    return ConciergeAnswer(
        reply=state.get("reply") or FALLBACK_REPLY,
        contexts=state.get("retrieved", []),
        tools_called=tools,
        prompt_version=state.get("prompt_version", ""),
        llm_calls=state.get("llm_calls", 0),
        handoff=bool(state.get("handoff")),
    )


# --------------------------------------------------------------------------- guest graph task


def concierge_task(state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
    """The ``concierge`` node of the guest graph: run this subgraph for the current plan task.

    The question is the guest's own message when the plan has one task (keeps their language
    and wording), otherwise the coordinator's self-contained ``goal``. Recent chat turns go in
    as history. The hotel, engine, gateway and call budget are shared with the guest turn
    through :class:`ConciergeDeps` (SEC-02, SPEC §9.1). The answer becomes the task's result;
    the tools it called go to ``tool_log`` (BR-43) and the passages to ``retrieved`` (evals).
    """
    from hotelflow.agents import reservation
    from hotelflow.agents.handoff import request_handoff

    deps = runtime.context
    reservation._sync_budget(state, deps)
    plan = state.get("plan") or []
    i = int(state.get("current_task") or 0)
    task = plan[i] if i < len(plan) else {"id": "t1", "goal": ""}
    question = reservation._last_user_text(state) if len(plan) == 1 else str(task.get("goal"))
    history = [
        {"role": m["role"], "content": str(m.get("content", ""))}
        for m in (state.get("messages") or [])[-7:-1]
        if m.get("role") in ("user", "assistant")
    ]
    cdeps = ConciergeDeps(
        ctx=deps.ctx,
        gateway=deps.gateway,
        embedder=deps.embedder,
        engine=deps.engine,
        now=deps.now,
        budget=deps.budget,
    )
    with tracing.observe("node.concierge", "agent", input={"question": question}):
        out = concierge_graph().invoke(
            {"messages": [*history, {"role": "user", "content": question}]}, context=cdeps
        )
    tools = [
        tc["function"]["name"]
        for m in out["messages"]
        if m["role"] == "assistant"
        for tc in m.get("tool_calls", [])
    ]
    turn = reservation.turn_number(state)
    at = reservation._now(deps).isoformat()
    versions = dict(state.get("prompt_versions") or {})
    if out.get("prompt_version"):
        versions["concierge"] = str(out["prompt_version"])
    update: dict[str, Any] = {
        "task_results": {
            str(task["id"]): {
                "agent": "concierge",
                "goal": task.get("goal", ""),
                "status": "failed" if out.get("handoff") else "answered",
                "reply": out.get("reply") or FALLBACK_REPLY,
                "tools": tools,
            }
        },
        "retrieved": list(out.get("retrieved") or []),
        "tool_log": [{"tool": t, "ok": True, "at": at, "turn": turn} for t in tools],
        "llm_calls": deps.budget.used,
        "prompt_versions": versions,
    }
    if out.get("handoff"):  # the model failed or the budget ran out (BR-40)
        update.update(request_handoff("agent_error"))
    return update


def route_after_concierge(state: Any) -> str:
    return "handoff" if (state.get("handoff") or {}).get("pending") else "execute_plan"
