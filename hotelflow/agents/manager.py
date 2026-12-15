"""Manager agent (SPEC §5.10; SEC-01, SEC-05, SEC-08).

A ReAct loop like the concierge's: ``manager_agent`` (LLM with the six read-only report tools of
``tools/analytics.py``) ⇄ ``manager_tools`` (code runs them through ``contracts.invoke``) until
the model answers without a tool call, or ``MAX_TOOL_ROUNDS`` is reached (then one last call
without tools).

* The hotel comes from the staff JWT (the API passes ``hotel_id``) and travels in the runtime
  context as a ``ToolContext`` with role ``manager``; it is never in a tool schema, the prompt
  or the state (SEC-01, SEC-02).
* Every tool is read-only and listed only here; the guest graph never has them (SEC-05).
* The portal keeps the conversation and sends earlier turns as ``history`` (no checkpointer).
* **Grounding check:** every ₹ amount and booking reference in the reply must appear in a tool
  result of this turn (or in the manager's own question). Otherwise one more call (no tools)
  with a reminder; if that fails too, the reply is a code-built list of the tool results.

Entry point for the API (``POST /api/{hotel}/manager/chat``): :func:`run_manager_turn`.
"""

from __future__ import annotations

import json
import operator
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal, TypedDict
from zoneinfo import ZoneInfo

from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel
from sqlalchemy import Engine, select

from hotelflow.db.models import Hotel
from hotelflow.db.session import tenant_session
from hotelflow.llm import tracing
from hotelflow.llm.gateway import CallBudget, LLMError, LLMGateway, default_gateway
from hotelflow.llm.prompts import Prompt, get_prompt
from hotelflow.tools import contracts
from hotelflow.tools.context import ToolContext
from hotelflow.tools.rag import _openai_tool
from hotelflow.tools.readback import money

MAX_TOOL_ROUNDS = 4
MAX_HISTORY_TURNS = 20
FALLBACK_REPLY = (
    "Sorry, I can't answer that right now. The dashboard and the Bookings tab show the same "
    "figures."
)
RETRY_NOTE = (
    "Your answer had an amount or booking reference that is not in the tool results. Answer "
    "again using only amounts and references exactly as the tool results give them."
)

TOOL_DESCRIPTIONS = {
    "occupancy": "Rooms in service, rooms booked and free per night, occupancy % and the "
    "average, for the nights start_date..end_date (one night if end_date is left out).",
    "bookings": "Bookings (up to 50, earliest check-in first) filtered by status, check-in "
    "date range, room type or booking reference. Phones show the last 4 digits only.",
    "revenue": "Room revenue, extras revenue and total of stays checking in within "
    "start_date..end_date, cancelled and no-show left out.",
    "open_alerts": "Hand-off alerts that are open or taken: reason, status, summary, time.",
    "conversation_outcomes": "Guest chats that ended within start_date..end_date, counted by "
    "outcome (booked, changed, cancelled, info, handed_off).",
    "extras_sales": "Extras sold on stays checking in within start_date..end_date: units and "
    "revenue per extra, and the total.",
}
MANAGER_TOOL_NAMES = tuple(TOOL_DESCRIPTIONS)
# LLM-visible schemas built from the contract input models (SEC-02: no hotel or role in them).
MANAGER_TOOLS: list[dict[str, Any]] = [
    _openai_tool(name, desc, contracts.TOOL_CONTRACTS[name].input)
    for name, desc in TOOL_DESCRIPTIONS.items()
]

_MONEY_FIELDS = {"price_total", "room_revenue", "extras_revenue", "total_revenue", "revenue"}
_AMOUNT = re.compile(r"₹\s?(\d[\d,]*(?:\.\d+)?)")
_REFERENCE = re.compile(r"\bHF-\d+\b")


class ManagerState(TypedDict, total=False):
    messages: Annotated[list[dict[str, Any]], operator.add]
    tool_texts: Annotated[list[str], operator.add]
    tools_called: Annotated[list[str], operator.add]
    tool_rounds: int
    llm_calls: int
    prompt_version: str
    reply: str


@dataclass
class ManagerDeps:
    """Injected by code for one turn. The model can't see or change any of it."""

    ctx: ToolContext
    gateway: LLMGateway = field(default_factory=default_gateway)
    engine: Engine | None = None
    now: datetime | None = None
    budget: CallBudget = field(default_factory=CallBudget)


# --------------------------------------------------------------------------- tool results


def display(value: Any, key: str = "") -> Any:
    """A tool result as the model sees it: money as ``₹1,234.00``, percentages with ``%``."""
    if isinstance(value, BaseModel):
        return display(value.model_dump(), key)
    if isinstance(value, dict):
        return {k: display(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [display(v, key) for v in value]
    if isinstance(value, Decimal):
        if key in _MONEY_FIELDS:
            return money(value)
        if key.endswith("_pct"):
            return f"{value}%"
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def run_tool(ctx: ToolContext, name: str, raw: str, engine: Engine | None) -> tuple[str, bool]:
    """Run one manager tool for the model; returns (JSON text, ok)."""
    if name not in MANAGER_TOOL_NAMES:
        unknown = {"ok": False, "code": "invalid_request", "message": "No such tool."}
        return json.dumps(unknown), False
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError:
        args = None
    if not isinstance(args, dict):
        return json.dumps(
            {"ok": False, "code": "invalid_request", "message": "Arguments must be a JSON object."}
        ), False
    result = contracts.invoke(name, ctx, args, engine=engine)
    ok = not isinstance(result, contracts.ToolError)
    return json.dumps(display(result), ensure_ascii=False), ok


def _amount(text: str) -> str | None:
    try:
        return f"{Decimal(text.replace(',', '')):.2f}"
    except InvalidOperation:
        return None


def facts(text: str) -> set[str]:
    """₹ amounts (normalised to two decimals) and booking references in a text."""
    out = {a for a in (_amount(m) for m in _AMOUNT.findall(text)) if a}
    out |= {f"ref:{r}" for r in _REFERENCE.findall(text)}
    return out


def reply_grounded(reply: str, tool_texts: list[str], question: str = "") -> bool:
    """Every ₹ amount and booking reference in the reply is in a tool result of this turn, or
    in the manager's own question (e.g. "set Deluxe to ₹5,000" → "I can't change prices")."""
    return facts(reply) <= facts("\n".join([*tool_texts, question]))


def code_reply(tool_texts: list[str], tools_called: list[str]) -> str:
    """The results themselves, when the model's wording can't be trusted."""
    if not tool_texts:
        return FALLBACK_REPLY
    lines = ["Here is what the records show:"]
    for name, body in zip(tools_called, tool_texts, strict=False):
        lines.append(f"- {name}: {body}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- graph


def _system_prompt(deps: ManagerDeps) -> tuple[Prompt, list[dict[str, Any]]]:
    with tenant_session(deps.ctx.hotel_id, deps.engine) as s:
        hotel = s.scalars(select(Hotel).where(Hotel.id == deps.ctx.hotel_id)).one()
        name, tz = hotel.name, hotel.timezone
    now = (deps.now or datetime.now(UTC)).astimezone(ZoneInfo(tz))
    prompt = get_prompt("manager")
    return prompt, prompt.compile(
        hotel_name=name, hotel_now=now.strftime("%A %d %B %Y, %H:%M"), hotel_timezone=tz
    )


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


def manager_agent(state: ManagerState, runtime: Runtime[ManagerDeps]) -> dict[str, Any]:
    deps = runtime.context
    prompt, system = _system_prompt(deps)
    rounds = state.get("tool_rounds", 0)
    use_tools = rounds < MAX_TOOL_ROUNDS
    with tracing.observe("node.manager_agent", "agent", metadata={"tool_round": rounds}):
        try:
            result = deps.gateway.chat(
                system + state["messages"],
                prompt=prompt,
                budget=deps.budget,
                tools=MANAGER_TOOLS if use_tools else None,
                name="llm.manager",
            )
        except LLMError:
            return {
                "reply": FALLBACK_REPLY,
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
        update["reply"] = message["content"].strip() or FALLBACK_REPLY
    return update


def manager_tools(state: ManagerState, runtime: Runtime[ManagerDeps]) -> dict[str, Any]:
    deps = runtime.context
    last = state["messages"][-1]
    messages, texts, names = [], [], []
    for call in last.get("tool_calls", []):
        fn = call["function"]
        body, _ok = run_tool(deps.ctx, fn["name"], fn["arguments"], deps.engine)
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": body})
        texts.append(body)
        names.append(fn["name"])
    return {
        "messages": messages,
        "tool_texts": texts,
        "tools_called": names,
        "tool_rounds": state.get("tool_rounds", 0) + 1,
    }


def _route(state: ManagerState) -> Literal["manager_tools", "__end__"]:
    last = state["messages"][-1] if state.get("messages") else {}
    return "manager_tools" if last.get("tool_calls") and not state.get("reply") else "__end__"


def build_manager_graph() -> Any:
    graph = StateGraph(ManagerState, context_schema=ManagerDeps)
    graph.add_node("manager_agent", manager_agent)
    graph.add_node("manager_tools", manager_tools)
    graph.add_edge(START, "manager_agent")
    graph.add_conditional_edges("manager_agent", _route)
    graph.add_edge("manager_tools", "manager_agent")
    return graph.compile()


_graph: Any = None


def manager_graph() -> Any:
    global _graph
    if _graph is None:
        _graph = build_manager_graph()
    return _graph


# --------------------------------------------------------------------------- entry point


def _history(history: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Earlier turns from the portal: plain user/assistant text only, the last 20."""
    turns = [
        {"role": t["role"], "content": str(t.get("content") or "")}
        for t in history or []
        if isinstance(t, dict) and t.get("role") in ("user", "assistant")
    ]
    return turns[-MAX_HISTORY_TURNS:]


@dataclass
class ManagerTurn:
    reply: str
    tools_called: list[str]
    grounded: bool
    retried: bool
    llm_calls: int


def manager_turn(
    hotel_id: uuid.UUID,
    message: str,
    *,
    history: list[dict[str, Any]] | None = None,
    engine: Engine | None = None,
    gateway: LLMGateway | None = None,
    now: datetime | None = None,
) -> ManagerTurn:
    """One manager question → one reply, with what happened (for evals and notebooks)."""
    deps = ManagerDeps(
        ctx=ToolContext(hotel_id=hotel_id, role="manager", channel="manager"),
        gateway=gateway or default_gateway(),
        engine=engine,
        now=now,
    )
    messages = [*_history(history), {"role": "user", "content": message}]
    scope = tracing.TraceScope(hotel_id, None)
    with tracing.trace_turn("manager.turn", scope, input={"message": message}) as root:
        out = manager_graph().invoke({"messages": messages}, context=deps)
        reply = str(out.get("reply") or FALLBACK_REPLY)
        texts = list(out.get("tool_texts") or [])
        called = list(out.get("tools_called") or [])
        grounded, retried = reply_grounded(reply, texts, message), False
        if not grounded:
            retried = True
            prompt, system = _system_prompt(deps)
            try:
                again = deps.gateway.chat(
                    [
                        *system,
                        *out["messages"],
                        {"role": "assistant", "content": reply},
                        {"role": "user", "content": RETRY_NOTE},
                    ],
                    prompt=prompt,
                    budget=deps.budget,
                    name="llm.manager_retry",
                )
                reply = (again.message.content or "").strip() or reply
            except LLMError:
                pass
            grounded = reply_grounded(reply, texts, message)
            if not grounded:
                reply = code_reply(texts, called)
        root.update(output={"reply": reply, "tools": called, "grounded": grounded})
    return ManagerTurn(reply, called, grounded, retried, deps.budget.used)


def run_manager_turn(
    hotel_id: uuid.UUID,
    message: str,
    *,
    history: list[dict[str, Any]] | None = None,
    engine: Engine | None = None,
    gateway: LLMGateway | None = None,
    now: datetime | None = None,
) -> str:
    """The API's entry point (``POST /api/{hotel}/manager/chat``): the reply text."""
    return manager_turn(
        hotel_id, message, history=history, engine=engine, gateway=gateway, now=now
    ).reply
