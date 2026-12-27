"""Reservation workflow (SPEC §5.4): a fixed LangGraph state machine, not a ReAct agent.

::

    START ─(new task)──────────► classify_task ─► extract_details
          └(collecting details)─────────────────► extract_details ─► check_missing
    check_missing ─ missing ─► ask_for_details ─► END (one question)
                  ├ needs identity ─► verify_identity ─► check_and_quote | ask | handoff
                  └ else ─► check_and_quote ─► propose ─► confirm_gate (interrupt)
    confirm_gate ─ yes ─► execute ─► result ─► END
                 ├ yes, expired ─► check_and_quote (re-check and read back again)
                 ├ no ─► result (pending action discarded)
                 ├ change ─► extract_details
                 └ unclear ─► reask ─► confirm_gate   (2 in a row ─► handoff)

* The LLM is used only to classify the task, extract details (both structured output) and
  phrase messages (``reservation_phrase``, kept only if every fact of the code-built text
  survives). **Every arrow is a code decision on state** (the ``_route_*`` functions).
* Tools are called through :func:`hotelflow.tools.contracts.invoke` with the ``ToolContext``
  from the runtime context (SEC-02). Only ``execute`` calls a write tool, with the pending
  action's stored args, ``idempotency_key`` and ``expires_at`` (BR-20, §5.8).
* ``confirm_gate`` calls ``interrupt()`` as its first statement: nothing with a side effect
  runs before it, because LangGraph re-runs the node from its start on resume (§5.8).
* Relative dates are resolved by code against the hotel's local date (``agents/dates.py``,
  BR-51) and every read-back shows the exact dates.
* Completed turns leave their reply in ``task_results[<task id>]["reply"]``; the guest graph's
  ``output_guard`` checks it and adds it to ``messages``. Turns that pause at the confirm gate
  add their (already checked) read-back to ``messages`` themselves.
"""

from __future__ import annotations

import inspect
import json
import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from langgraph.graph import START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field

from hotelflow.agents import dates
from hotelflow.agents.handoff import HOTEL_FULL, handoff, request_handoff
from hotelflow.agents.state import GuestDeps, GuestState
from hotelflow.db.models import ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.guards.input import check_input
from hotelflow.guards.output import check_output
from hotelflow.guards.pii import mask_phone_numbers
from hotelflow.llm import tracing
from hotelflow.llm.gateway import LLMError, fast_reasoning
from hotelflow.llm.prompts import get_prompt
from hotelflow.tools import contracts, readback
from hotelflow.tools.booking import NOT_VERIFIED_MESSAGE
from hotelflow.tools.booking_rules import mask_phone
from hotelflow.tools.contracts import PendingAction, ToolError

Task = Literal["book", "change", "cancel", "extend", "add_extras", "lookup", "none"]
IDENTITY_TASKS = frozenset({"change", "cancel", "extend", "add_extras", "lookup"})
MAX_IDENTITY_FAILURES = 3  # BR-22
MAX_CLARIFICATIONS = 2  # BR-40
MAX_ROOMS_IN_ONE_ASK = 5  # BR-17: one room per booking; more rooms = more bookings, one by one
WRITE_TOOLS = frozenset({"create_booking", "change_booking", "extend_booking", "cancel_booking"})

NOT_RESERVATION = (
    "I can help you book a stay, or change, extend, cancel or look up a booking. "
    "What would you like to do?"
)
DECLINED = "Okay, I haven't made any changes. Is there anything else I can help with?"
REASK = (
    "Sorry, I didn't catch that. Shall I go ahead? Please reply yes or no, or tell me what to "
    "change."
)
EXPIRED_NOTE = "That offer expired after 10 minutes, so I checked availability and the price again."

_YES = re.compile(
    r"^\s*(yes|yeah|yep|yup|y|sure|ok|okay|confirm|confirmed|go ahead|please do|do it|"
    r"yes please|correct|that's right|haan|ha|ji)\b[\s.!]*(please|thanks|thank you)?[\s.!]*$",
    re.IGNORECASE,
)
_NO = re.compile(
    r"^\s*(no|nope|nah|n|don't|do not|cancel that|never ?mind|stop|not now|no thanks|"
    r"no thank you|nahi)\b[\s.!]*$",
    re.IGNORECASE,
)

FIELD_LABELS: dict[str, str] = {
    "check_in": "your check-in date",
    "check_out": "your check-out date (or how many nights)",
    "room_type": "the room type",
    "adults": "how many adults (and children, if any)",
    "guest_name": "your name",
    "phone": "your phone number",
    "reference": "your booking reference (it looks like HF-123456)",
    "what_to_change": "what you'd like to change (new dates, room type or extras)",
    "new_check_out": "your new check-out date",
    "extras": "which extras you'd like to add",
}
REQUIRED: dict[str, tuple[str, ...]] = {
    "book": ("check_in", "check_out", "room_type", "adults", "guest_name", "phone"),
    "change": ("reference", "phone", "what_to_change"),
    "cancel": ("reference", "phone"),
    "extend": ("reference", "phone", "new_check_out"),
    "add_extras": ("reference", "phone", "extras"),
    "lookup": ("reference", "phone"),
}


# --------------------------------------------------------------------------- LLM schemas


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: Task
    language: str = Field(description="ISO 639-1 code of the guest's language")


class ExtraAsk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    extra: str
    count: int | None = None


class ExtractedDetails(BaseModel):
    """What the model may read out of the guest's words. Code validates everything again."""

    model_config = ConfigDict(extra="forbid")
    check_in_text: str | None = None
    check_out_text: str | None = None
    nights_text: str | None = None
    check_in: str | None = Field(default=None, description="YYYY-MM-DD")
    check_out: str | None = Field(default=None, description="YYYY-MM-DD")
    room_type: str | None = None
    adults: int | None = None
    children: int | None = None
    rooms: int | None = Field(default=None, description="How many rooms of this type (null = 1)")
    extras: list[ExtraAsk] | None = None
    remove_extras: list[str] | None = None
    guest_name: str | None = None
    phone: str | None = None
    email: str | None = None
    reference: str | None = None


class ConfirmReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["yes", "no", "change", "other", "unclear"]
    other_request: str | None = Field(
        default=None,
        description="Anything else the guest asks in the same message, besides the answer",
    )


class Phrased(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str


# --------------------------------------------------------------------------- helpers


def _now(deps: GuestDeps) -> datetime:
    return deps.now if deps.now is not None else datetime.now(UTC)


def _task_id(state: GuestState) -> str:
    plan = state.get("plan") or []
    i = state.get("current_task", 0)
    return str(plan[i]["id"]) if i < len(plan) else "t1"


def _last_user_text(state: GuestState) -> str:
    for m in reversed(state.get("messages") or []):
        if m.get("role") == "user":
            return str(m.get("content", ""))
    return ""


def task_message(state: GuestState) -> str:
    """The words the workflow reads for the current task: the guest's message, or the task's
    own ``message`` when the coordinator or code gave it one (a deferred second request, a
    request from an earlier turn the guest now accepts, a request after "yes, and ...")."""
    plan = state.get("plan") or []
    i = int(state.get("current_task") or 0)
    if i < len(plan) and plan[i].get("message"):
        return str(plan[i]["message"])
    return _last_user_text(state)


def _history(state: GuestState, n: int = 6) -> str:
    rows = [
        f"{m['role']}: {m['content']}"
        for m in (state.get("messages") or [])[-n - 1 : -1]
        if m.get("role") in ("user", "assistant")
    ]
    return "\n".join(rows) or "(none)"


def _sync_budget(state: GuestState, deps: GuestDeps) -> None:
    """The budget spans the conversation: resume turns don't re-run load_context."""
    deps.budget.used = max(deps.budget.used, int(state.get("llm_calls") or 0))


def _llm_update(state: GuestState, deps: GuestDeps, prompt_name: str, version: str) -> dict:
    versions = dict(state.get("prompt_versions") or {})
    versions[prompt_name] = version
    return {"llm_calls": deps.budget.used, "prompt_versions": versions}


def _hotel_now(deps: GuestDeps) -> tuple[datetime, str]:
    rules = contracts.invoke("get_hotel_rules", deps.ctx, {}, now=_now(deps), engine=deps.engine)
    if isinstance(rules, ToolError):
        raise LLMError("hotel rules unavailable")
    return rules.local_now, rules.timezone


def _reply(state: GuestState, reply: str, status: str, **extra: Any) -> dict[str, Any]:
    return {
        "task_results": {
            _task_id(state): {"agent": "reservation", "status": status, "reply": reply, **extra}
        }
    }


def _merge(*updates: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for u in updates:
        for k, v in u.items():
            if k in ("tool_log", "messages", "retrieved") and k in out:
                out[k] = out[k] + v
            else:
                out[k] = v
    return out


def _traced(name: str) -> Callable[[Callable[..., dict[str, Any]]], Callable[..., dict[str, Any]]]:
    """Each workflow step is its own Langfuse span (SPEC §5.4)."""

    def wrap(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        def node(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
            with tracing.observe(f"node.{name}", "span") as obs:
                out = fn(state, runtime)
                obs.update(output={k: v for k, v in out.items() if k != "messages"})
            return out

        node.__name__ = name
        node.__wrapped__ = fn  # type: ignore[attr-defined]  # inspect/tests see the step itself
        return node

    return wrap


def call_tool(
    state: GuestState, deps: GuestDeps, name: str, raw: dict[str, Any], **extra: Any
) -> tuple[Any, dict[str, Any]]:
    """Run one tool under its contract; return the result and the state ``tool_log`` entry.

    Successful writes log their own ``tool_calls`` row inside their transaction (SEC-09);
    everything else is logged here (BR-43). ``find_booking`` failures are already counted by the
    engine without the guest's details (BR-22).
    """
    kwargs: dict[str, Any] = {"engine": deps.engine, **extra}
    fn = contracts.TOOL_CONTRACTS[name].function()
    if "now" in inspect.signature(fn).parameters:
        kwargs["now"] = _now(deps)
    result = contracts.invoke(name, deps.ctx, raw, **kwargs)
    ok = not isinstance(result, ToolError)
    entry: dict[str, Any] = {
        "tool": name,
        "ok": ok,
        "at": _now(deps).isoformat(),
        "turn": turn_number(state),
    }
    if not ok:
        entry["code"] = result.code
    elif hasattr(result, "reference"):
        entry["result"] = {
            "reference": result.reference,
            "status": getattr(result, "status", None),
            "price_total": str(getattr(result, "price_total", "")) or None,
        }
    skip = (name in WRITE_TOOLS and ok) or (name == "find_booking" and not ok)
    if deps.ctx.conversation_id is not None and not skip:
        with tenant_session(deps.ctx.hotel_id, deps.engine) as s:
            s.add(
                ToolCall(
                    hotel_id=deps.ctx.hotel_id,
                    conversation_id=deps.ctx.conversation_id,
                    tool=name,
                    args_json=mask_phone_numbers(_mask_args(raw)),
                    result_json=_result_json(result),
                    ok=ok,
                )
            )
    return result, entry


def turn_number(state: GuestState) -> int:
    """The guest turn we are in: how many guest messages the conversation has so far."""
    return sum(1 for m in state.get("messages") or [] if m.get("role") == "user")


def this_turn_log(state: GuestState) -> list[dict[str, Any]]:
    """Tool-log entries of the current turn only: a reply may only claim this turn's writes."""
    turn = turn_number(state)
    return [e for e in state.get("tool_log") or [] if e.get("turn") == turn]


def _mask_args(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: (mask_phone(str(v)) if k == "phone" and v else v) for k, v in raw.items()}


def _result_json(result: Any) -> dict[str, Any]:
    if isinstance(result, BaseModel):
        data = result.model_dump(mode="json")
        data.pop("read_back", None)
        if "args" in data and isinstance(data["args"], dict):
            data["args"] = _mask_args(data["args"])
        return data
    if isinstance(result, list):
        return {"items": [r.model_dump(mode="json") for r in result]}
    return {}


def phrasing_mode() -> str:
    """``llm`` (default): the model phrases messages; ``template``: code-built text only."""
    return os.environ.get("RESERVATION_PHRASING", "llm").lower()


# A line that echoes a prompt variable ("language: en") instead of talking to the guest.
_PROMPT_FIELD_LINE = re.compile(r"(?im)^\s*(language|kind|draft|hotel_name)\s*:")


def say(state: GuestState, deps: GuestDeps, kind: str, draft: str) -> tuple[str, dict[str, Any]]:
    """Phrase a code-built message with the LLM, keeping it only if no fact was lost.

    The phrased text must contain every amount, reference and exact date of ``draft``
    (:func:`readback.fact_tokens`) and pass the output guard; otherwise (or on any LLM error)
    the code-built ``draft`` is used. Returns the text and the LLMOps state update.
    """
    if phrasing_mode() != "llm":
        return draft, {}
    _sync_budget(state, deps)
    prompt = get_prompt("reservation_phrase")
    try:
        messages = prompt.compile(
            hotel_name=_hotel_name(deps),
            language=state.get("language") or "en",
            kind=kind,
            draft=draft,
        )
        out = deps.gateway.structured(
            messages, Phrased, prompt=prompt, budget=deps.budget, name="llm.reservation_phrase"
        )
    except LLMError:
        return draft, {"llm_calls": deps.budget.used}
    update = _llm_update(state, deps, prompt.name, prompt.version)
    text = out.message.strip()
    # Same facts, no more and no fewer: the model may reword, never add a price, date or reference.
    if not text or readback.fact_tokens(draft) != readback.fact_tokens(text):
        return draft, update
    if _PROMPT_FIELD_LINE.search(text):  # echoed "language: en" etc. (NIM run, 15 Dec)
        return draft, update
    if not check_output(text, this_turn_log(state), own_phones=_own_phones(state)).ok:
        return draft, update
    return text, update


def _own_phones(state: GuestState) -> list[str]:
    phones = [str((state.get("draft") or {}).get("phone") or "")]
    phones += [
        m["content"] for m in state.get("messages") or [] if m.get("role") == "user"
    ]  # numbers the guest typed are the guest's own
    from hotelflow.agents.handoff import find_phone

    return [p for p in (find_phone(x) for x in phones if x) if p]


def _hotel_name(deps: GuestDeps) -> str:
    from sqlalchemy import select

    from hotelflow.db.models import Hotel

    with tenant_session(deps.ctx.hotel_id, deps.engine) as s:
        return str(s.scalar(select(Hotel.name).where(Hotel.id == deps.ctx.hotel_id)))


# --------------------------------------------------------------------------- nodes


@_traced("classify_task")
def classify_task(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """LLM, structured: which reservation task is this message (SPEC §5.4)."""
    deps = runtime.context
    _sync_budget(state, deps)
    prompt = get_prompt("reservation_classify")
    try:
        out = deps.gateway.structured(
            prompt.compile(
                hotel_name=_hotel_name(deps),
                history=_history(state),
                message=task_message(state),
            ),
            Classification,
            prompt=prompt,
            budget=deps.budget,
            name="llm.reservation_classify",
            reasoning=fast_reasoning(),
        )
    except LLMError:
        return _merge({"llm_calls": deps.budget.used}, request_handoff("agent_error"))
    keep = {
        k: v for k, v in (state.get("draft") or {}).items() if k in ("guest_name", "phone", "email")
    }
    return _merge(
        _llm_update(state, deps, prompt.name, prompt.version),
        {
            "draft": {**keep, "task": out.task},
            "missing_fields": [],
            "language": (out.language or "en")[:5].lower(),
        },
    )


def _parse_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _merge_extras(current: list[dict[str, Any]], asks: list[ExtraAsk]) -> list[dict[str, Any]]:
    by_key = {str(e["extra"]).lower(): dict(e) for e in current}
    for a in asks:
        by_key[a.extra.strip().lower()] = {"extra": a.extra.strip(), "count": a.count}
    return list(by_key.values())


_FILLER = frozenset({"the", "a", "an", "on", "in", "at", "for", "of", "to", "from", "and", "then"})


def _words_in(text: str | None, said: str) -> bool:
    """The guest's message shares a real word with the date text ("12th January" ~ "the 12th")."""
    words = {w for w in re.findall(r"\w+", str(text or "").lower()) if w not in _FILLER}
    return bool(words & set(re.findall(r"\w+", said.lower())))


# "Sun 10 Jan 2027 to Tue 12 Jan 2027": a stay as readback.day() writes it (BR-33 nearest dates).
_SPOKEN_DAY = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} [A-Z][a-z]{2} \d{4}"
_SPOKEN_STAY = re.compile(rf"({_SPOKEN_DAY}) to ({_SPOKEN_DAY})")


def offered_stays(text: str) -> set[tuple[date, date]]:
    """The stays (check-in, check-out) written in an assistant message."""
    out: set[tuple[date, date]] = set()
    for a, b in _SPOKEN_STAY.findall(text or ""):
        try:
            out.add(
                (
                    datetime.strptime(a, "%a %d %b %Y").date(),
                    datetime.strptime(b, "%a %d %b %Y").date(),
                )
            )
        except ValueError:
            continue
    return out


def _last_assistant_text(state: GuestState) -> str:
    for m in reversed(state.get("messages") or []):
        if m.get("role") == "assistant":
            return str(m.get("content") or "")
    return ""


def _dates_from_guest(
    draft: dict[str, Any],
    got: ExtractedDetails,
    said: str,
    offered: set[tuple[date, date]] | frozenset[tuple[date, date]] = frozenset(),
) -> ExtractedDetails:
    """Once the draft has dates, only the guest's own date words may change them (BR-51).

    The model sees the conversation, so it may return dates the assistant only offered
    ("nearest dates: Sun 10 Jan ...") when the guest just picked another room type (NIM run,
    15 Dec). A date text not found in the guest's message is dropped; with no date words of
    the guest's left, the model's ISO dates are dropped too."""
    if not draft.get("check_in"):
        return got
    keep = {
        f: getattr(got, f) if _words_in(getattr(got, f), said) else None
        for f in ("check_in_text", "check_out_text", "nights_text")
    }
    if not any(keep.values()):
        # "ok, those dates work" (owner, 16 Dec): an acceptance may take a stay the assistant
        # offered in its last message, for the same room type (BR-33 nearest dates). The
        # read-back still waits for a yes (BR-20).
        stay = (_parse_iso(got.check_in), _parse_iso(got.check_out))
        same_type = not got.room_type or got.room_type == draft.get("room_type")
        if not (same_type and stay in offered):
            keep |= {"check_in": None, "check_out": None}
    return got.model_copy(update=keep)


def apply_details(
    draft: dict[str, Any],
    got: ExtractedDetails,
    today: date,
    said: str | None = None,
    offered: set[tuple[date, date]] | frozenset[tuple[date, date]] = frozenset(),
) -> dict[str, Any]:
    """Merge extracted details into the draft (code, testable without an LLM).

    Dates: the guest's words are resolved by ``agents/dates.py`` first (BR-51); the model's ISO
    reading is the fallback. For change/extend tasks, dates and room type are the new ones.
    ``said`` is the text the guest wrote for this task: once a booking draft has dates, only
    date words found in it may change them, or an acceptance of a stay in ``offered`` (the
    assistant's last message) (:func:`_dates_from_guest`).
    """
    task = draft.get("task")
    if said is not None and task == "book":
        got = _dates_from_guest(draft, got, said, offered)
    new = dict(draft)
    ci, co = dates.resolve_stay(got.check_in_text, got.check_out_text, got.nights_text, today)
    ci = ci or _parse_iso(got.check_in)
    co = co or _parse_iso(got.check_out)
    nights = dates.resolve_nights(got.nights_text) or dates.resolve_nights(got.check_out_text)
    if task in ("change", "extend"):
        if task == "change" and ci:
            new["new_check_in"] = ci.isoformat()
        if co:
            new["new_check_out"] = co.isoformat()
        if nights:
            new["extra_nights" if task == "extend" else "new_nights"] = nights
        if task == "change" and got.room_type:
            new["new_room_type"] = got.room_type
    else:
        if ci:
            new["check_in"] = ci.isoformat()
            if co is None and nights:
                co = ci + timedelta(days=nights)
        elif nights and new.get("check_in"):
            co = date.fromisoformat(new["check_in"]) + timedelta(days=nights)
        if co:
            new["check_out"] = co.isoformat()
        if got.room_type:
            new["room_type"] = got.room_type
        if got.rooms is not None and task == "book":
            new["rooms"] = max(1, min(int(got.rooms), MAX_ROOMS_IN_ONE_ASK))
    for key in ("adults", "children", "guest_name", "phone", "email"):
        value = getattr(got, key)
        if key == "phone" and value and is_masked_phone(str(value), new.get("phone")):
            continue  # never the guest's phone: keep the one we have, or ask (owner, 15 Dec)
        if value not in (None, ""):
            new[key] = value
    if got.reference:
        new["reference"] = got.reference.strip().upper()
    if got.extras:
        new["extras"] = _merge_extras(list(new.get("extras") or []), got.extras)
    if got.remove_extras:
        new["remove_extras"] = sorted(
            {*(new.get("remove_extras") or []), *(r.strip().lower() for r in got.remove_extras)}
        )
    return new


def _room_key(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
    return " ".join(w for w in words if w not in ("room", "rooms", "the", "a"))


def check_room_type(draft: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """Code: a room type the hotel doesn't have is never kept (owner QA, 16 Dec).

    The extractor copies the guest's words when they name a type that isn't in the hotel's list
    ("Penthouse"). That name goes to ``unknown_room_type`` and the field is cleared, so the
    next question says the type doesn't exist and lists the hotel's room types
    (:func:`_ask_text`) instead of just asking for the room type again. A case or "room"
    difference ("deluxe room") is the hotel's own name.
    """
    new = dict(draft)
    new.pop("unknown_room_type", None)  # only this message's words count
    by_key = {_room_key(n): n for n in names}
    for key in ("room_type", "new_room_type"):
        value = new.get(key)
        if not value:
            continue
        match = by_key.get(_room_key(str(value)))
        if match:
            new[key] = match
        else:
            new.pop(key)
            new["unknown_room_type"] = str(value).strip()
    return new


# Characters a masked phone is shown with (SEC-08 masks with "•"; models re-type it as * or x).
_MASK_CHARS = re.compile(r"[•*xX…·●]")
MIN_PHONE_DIGITS = 10


def is_masked_phone(value: str, known: Any = None) -> bool:
    """A masked phone, or the visible tail of the one we already have, is not a phone.

    The model sees the draft and the read-back with the phone masked (``••••••3210``) and may
    copy it, with or without the mask characters. Taking it would replace the guest's real
    number with a fragment (seen with Nemotron, 15 Dec).
    """
    if _MASK_CHARS.search(value):
        return True
    digits = re.sub(r"\D", "", value)
    known_digits = re.sub(r"\D", "", str(known or ""))
    return bool(
        digits and len(digits) < MIN_PHONE_DIGITS and known_digits and known_digits.endswith(digits)
    )


@_traced("extract_details")
def extract_details(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """LLM, structured: details from the guest's words; code resolves dates (BR-51)."""
    deps = runtime.context
    _sync_budget(state, deps)
    draft = dict(state.get("draft") or {})
    prompt = get_prompt("reservation_extract")
    try:
        local_now, _tz = _hotel_now(deps)
        room_types = contracts.invoke("get_room_types", deps.ctx, {}, engine=deps.engine)
        extras = contracts.invoke("get_extras", deps.ctx, {}, engine=deps.engine)
        shown = {k: v for k, v in draft.items() if k != "booking"}
        out = deps.gateway.structured(
            prompt.compile(
                hotel_name=_hotel_name(deps),
                hotel_now=local_now.strftime("%A %d %B %Y, %H:%M"),
                task=str(draft.get("task")),
                draft=json.dumps(_mask_args(shown)),
                room_types=", ".join(r.name for r in room_types)
                if isinstance(room_types, list)
                else "",
                extras=", ".join(f"{e.key} ({e.name}, {e.unit})" for e in extras)
                if isinstance(extras, list)
                else "",
                history=_history(state),
                message=task_message(state),
            ),
            ExtractedDetails,
            prompt=prompt,
            budget=deps.budget,
            name="llm.reservation_extract",
            reasoning=fast_reasoning(),
        )
    except LLMError:
        return _merge({"llm_calls": deps.budget.used}, request_handoff("agent_error"))
    new = apply_details(
        draft,
        out,
        local_now.date(),
        said=task_message(state),
        offered=offered_stays(_last_assistant_text(state)),
    )
    if isinstance(room_types, list):
        new = check_room_type(new, [r.name for r in room_types])
    # A turn that added nothing is a clarification (BR-40); progress resets the count.
    progressed = {k: v for k, v in new.items() if k != "status"} != {
        k: v for k, v in draft.items() if k != "status"
    }
    return _merge(
        _llm_update(state, deps, prompt.name, prompt.version),
        {
            "draft": new,
            "clarifications_in_a_row": 0
            if progressed
            else int(state.get("clarifications_in_a_row") or 0) + 1,
        },
    )


def missing_for(draft: dict[str, Any]) -> list[str]:
    """Code: which required fields (BR-16, BR-21) are still missing for the task."""
    task = draft.get("task") or "book"
    missing = []
    for f in REQUIRED.get(task, ()):
        if f == "what_to_change":
            if not any(
                draft.get(k)
                for k in (
                    "new_check_in",
                    "new_check_out",
                    "new_room_type",
                    "extras",
                    "remove_extras",
                )
            ):
                missing.append(f)
        elif f == "new_check_out":
            if not (draft.get("new_check_out") or draft.get("extra_nights")):
                missing.append(f)
        elif draft.get(f) in (None, "", []):
            missing.append(f)
    return missing


@_traced("check_missing")
def check_missing(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    return {"missing_fields": missing_for(state.get("draft") or {})}


def _ask_text(state: GuestState, deps: GuestDeps) -> str:
    missing = state.get("missing_fields") or []
    draft = state.get("draft") or {}
    labels = [FIELD_LABELS.get(f, f) for f in missing]
    what = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]
    task_words = {
        "book": "To book your stay",
        "change": "To change your booking",
        "cancel": "To cancel your booking",
        "extend": "To extend your stay",
        "add_extras": "To add extras to your booking",
        "lookup": "To find your booking",
    }.get(str(draft.get("task")), "To help you")
    unknown = draft.get("unknown_room_type")
    lines = [f"{task_words}, could you tell me {what}?"]
    tail = "Which one would you like?"
    if unknown:
        # Owner QA, 16 Dec: say the type doesn't exist and list ours, from get_room_types.
        rest = [
            label
            for f, label in zip(missing, labels, strict=True)
            if f not in ("room_type", "what_to_change")
        ]
        lines = [f'Sorry, we don\'t have a "{unknown}" room type. These are our room types:']
        if rest:
            more = rest[0] if len(rest) == 1 else ", ".join(rest[:-1]) + " and " + rest[-1]
            tail = f"Which one would you like? {task_words}, could you also tell me {more}?"
    if "room_type" in missing or unknown:
        types = contracts.invoke("get_room_types", deps.ctx, {}, engine=deps.engine)
        if isinstance(types, list):
            lines += [
                f"- {t.name}: {readback.money(t.nightly_price)} per night, up to "
                f"{t.capacity_adults} adults"
                for t in types
            ]
        if unknown:
            lines.append(tail)
    if "extras" in missing or ("what_to_change" in missing and draft.get("task") == "change"):
        extras = contracts.invoke("get_extras", deps.ctx, {}, engine=deps.engine)
        if isinstance(extras, list) and extras:
            lines.append("Extras we offer:")
            lines += [
                f"- {e.name}: {readback.money(e.price)} {e.unit.replace('_', ' ')}" for e in extras
            ]
    return "\n".join(lines)


@_traced("ask_for_details")
def ask_for_details(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """One question for everything still missing (LLM phrases it). Ends the turn."""
    deps = runtime.context
    if int(state.get("clarifications_in_a_row") or 0) >= MAX_CLARIFICATIONS:
        return request_handoff("clarification_loop")
    text, llm = say(state, deps, "question", _ask_text(state, deps))
    draft = {**(state.get("draft") or {}), "status": "asked"}
    draft.pop("unknown_room_type", None)  # said once
    return _merge(llm, {"draft": draft}, _reply(state, text, "asked"))


@_traced("verify_identity")
def verify_identity(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """BR-21/BR-22: reference and phone must match; one message for every failure."""
    deps = runtime.context
    draft = dict(state.get("draft") or {})
    result, log = call_tool(
        state,
        deps,
        "find_booking",
        {"reference": str(draft.get("reference")), "phone": str(draft.get("phone"))},
    )
    if isinstance(result, ToolError):
        failures = int(state.get("failed_identity_checks") or 0) + 1
        draft.pop("reference", None)
        draft.pop("phone", None)
        draft["status"] = "not_verified"
        update = {"draft": draft, "failed_identity_checks": failures, "tool_log": [log]}
        if result.code != "not_verified":
            return _merge(update, request_handoff("agent_error"))
        if failures >= MAX_IDENTITY_FAILURES:
            return _merge(update, request_handoff("identity_check_failed", NOT_VERIFIED_MESSAGE))
        # BR-22: exactly this sentence, never which detail was wrong; not LLM-phrased.
        return _merge(update, _reply(state, NOT_VERIFIED_MESSAGE, "not_verified"))
    draft["booking"] = {
        "reference": result.reference,
        "status": result.status,
        "check_in": result.check_in_date.isoformat(),
        "check_out": result.check_out_date.isoformat(),
        "room_type": result.room_type,
        "nights": result.nights,
        "extras": [{"extra": e.key, "count": e.count} for e in result.extras],
        "price_total": str(result.price_total),
    }
    update = {
        "draft": draft,
        "verified_reference": result.reference,
        "failed_identity_checks": 0,
        "tool_log": [log],
    }
    if draft.get("task") == "lookup":
        _, tz = _hotel_now(deps)
        text, llm = say(state, deps, "result", readback.lookup_text(result, tz))
        draft["status"] = "done"
        return _merge(update, llm, {"draft": draft}, _reply(state, text, "done"))
    return update


def _identity(draft: dict[str, Any]) -> dict[str, str]:
    return {"reference": str(draft["reference"]), "phone": str(draft["phone"])}


def _extras_list(draft: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {k: v for k, v in e.items() if v is not None and k in ("extra", "count")}
        for e in draft.get("extras") or []
    ]


def build_tool_args(draft: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Code: the ``propose_*`` tool and its raw arguments for the task in the draft."""
    task = draft.get("task")
    booking = draft.get("booking") or {}
    if task == "book":
        raw: dict[str, Any] = {
            k: draft[k]
            for k in ("guest_name", "phone", "email", "room_type", "check_in", "check_out")
            if draft.get(k)
        }
        raw["adults"] = int(draft["adults"])
        raw["children"] = int(draft.get("children") or 0)
        raw["extras"] = _extras_list(draft)
        return "propose_booking", raw
    if task == "cancel":
        return "propose_cancel", _identity(draft)
    if task == "extend":
        new_co = draft.get("new_check_out")
        if not new_co and draft.get("extra_nights") and booking.get("check_out"):
            new_co = (
                date.fromisoformat(booking["check_out"])
                + timedelta(days=int(draft["extra_nights"]))
            ).isoformat()
        return "propose_extend", {**_identity(draft), "new_check_out": new_co}
    # change and add_extras both go through propose_change (BR-30, BR-72)
    raw = dict(_identity(draft))
    if draft.get("new_check_in"):
        raw["new_check_in"] = draft["new_check_in"]
        if not draft.get("new_check_out") and booking.get("check_in"):
            length = (
                date.fromisoformat(booking["check_out"]) - date.fromisoformat(booking["check_in"])
            ).days
            n = int(draft.get("new_nights") or length)
            raw["new_check_out"] = (
                date.fromisoformat(draft["new_check_in"]) + timedelta(days=n)
            ).isoformat()
    if draft.get("new_check_out"):
        raw["new_check_out"] = draft["new_check_out"]
    if draft.get("new_room_type"):
        raw["new_room_type"] = draft["new_room_type"]
    if draft.get("extras") or draft.get("remove_extras"):
        # The full new list (contracts.ChangeBookingArgs): current extras, minus removed,
        # plus added (an added extra replaces the count of the same one).
        removed = set(draft.get("remove_extras") or [])
        current = [e for e in booking.get("extras") or [] if str(e["extra"]).lower() not in removed]
        merged = {str(e["extra"]).lower(): e for e in current}
        for e in _extras_list(draft):
            merged[str(e["extra"]).lower()] = e
        raw["extras"] = [e for k, e in merged.items() if k not in removed]
    return "propose_change", raw


def _alternatives_text(err: ToolError) -> str:
    alts = err.alternatives
    lines = [err.message]
    if alts and alts.other_room_types:
        lines.append("Other rooms free for those dates:")
        lines += [
            f"- {a.room_type}: {readback.money(a.nightly_price)} per night, "
            f"{readback.money(a.price_total)} for {a.nights} night(s)"
            for a in alts.other_room_types
        ]
    if alts and alts.nearest_dates:
        lines.append("Nearest dates with a room free:")
        lines += [
            f"- {readback.day(o.check_in_date)} to {readback.day(o.check_out_date)}"
            for o in alts.nearest_dates
        ]
    lines.append("Would one of these work for you?")
    return "\n".join(lines)


def _on_error(
    state: GuestState, deps: GuestDeps, err: ToolError, log: dict[str, Any]
) -> dict[str, Any]:
    """Code decides what a tool error means for the conversation (BR-30..BR-33, BR-74)."""
    draft = dict(state.get("draft") or {})
    base: dict[str, Any] = {"tool_log": [log], "pending_action": None}
    if err.code == "after_cutoff":
        return _merge(base, request_handoff("after_cutoff", err.message.split(" The manager")[0]))
    if err.code in ("not_available", "no_longer_available", "party_too_large"):
        alts = err.alternatives
        if err.code != "party_too_large" and not (
            alts and (alts.other_room_types or alts.nearest_dates)
        ):
            return _merge(base, request_handoff("hotel_full", HOTEL_FULL))
        text = _alternatives_text(err)
        draft["status"] = "unavailable"
        return _merge(base, {"draft": draft}, _reply(state, text, "unavailable", code=err.code))
    if err.code == "not_verified":  # details changed after verify_identity: counts too (BR-22)
        failures = int(state.get("failed_identity_checks") or 0) + 1
        if failures >= MAX_IDENTITY_FAILURES:
            return _merge(
                base, {"failed_identity_checks": failures}, request_handoff("identity_check_failed")
            )
        draft.pop("reference", None)
        draft.pop("phone", None)
        draft["status"] = "not_verified"
        return _merge(
            base,
            {"draft": draft, "failed_identity_checks": failures},
            _reply(state, NOT_VERIFIED_MESSAGE, "not_verified"),
        )
    if err.code == "invalid_status":
        draft = {k: v for k, v in draft.items() if k in ("guest_name", "phone", "email")}
        return _merge(base, {"draft": draft}, _reply(state, err.message, "failed", code=err.code))
    if err.code in ("internal_error", "rate_limited"):
        return _merge(base, request_handoff("agent_error"))
    if err.code == "invalid_request":
        return _merge(base, _clarify_invalid(state, deps, draft, err.message))
    # past_date, min_stay, too_far_ahead, invalid_phone, unknown_room_type, unknown_extra,
    # invalid_request: clear what was wrong and ask again.
    clear = {
        "past_date": ("check_in", "check_out", "new_check_in", "new_check_out"),
        "min_stay": ("check_out", "new_check_out", "extra_nights"),
        "too_far_ahead": ("check_in", "check_out", "new_check_in", "new_check_out"),
        "invalid_phone": ("phone",),
        "unknown_room_type": ("room_type", "new_room_type"),
        "unknown_extra": ("extras",),
    }.get(err.code, ())
    for key in clear:
        draft.pop(key, None)
    message = err.message
    if err.code == "unknown_extra":  # BR-74: say so, list what we do offer, offer the manager
        offered = contracts.invoke("get_extras", deps.ctx, {}, engine=deps.engine)
        listed = [
            f"- {e.name}: {readback.money(e.price)} {e.unit.replace('_', ' ')}"
            for e in (offered if isinstance(offered, list) else [])
        ]
        message = "\n".join(
            [
                "Sorry, we don't offer that extra. If you need it anyway, I can pass the request "
                "to the manager.",
                *(["Extras we offer:", *listed] if listed else []),
                "Shall I go on without it, or add one of these?",
            ]
        )
    draft["status"] = "asked"
    missing = missing_for(draft)
    ask = _ask_text({**state, "draft": draft, "missing_fields": missing}, deps) if missing else ""
    return _merge(
        base,
        {"draft": draft, "missing_fields": missing},
        _reply(state, f"{message}\n{ask}".strip(), "asked", code=err.code),
    )


# Tool input fields → the draft keys they come from (tool inputs use the SPEC §5.9 names).
_FIELD_TO_DRAFT = {
    "new_check_in": "new_check_in",
    "new_check_out": "new_check_out",
    "new_room_type": "new_room_type",
    "extra_nights": "extra_nights",
}


def _clarify_invalid(
    state: GuestState, deps: GuestDeps, draft: dict[str, Any], raw: str
) -> dict[str, Any]:
    """A validation error never reaches the guest (owner, 15 Dec): clear the field it names
    and ask for it again. It is a clarification: counts toward the BR-40 hand-off."""
    count = int(state.get("clarifications_in_a_row") or 0) + 1
    if count >= MAX_CLARIFICATIONS:
        return _merge({"clarifications_in_a_row": count}, request_handoff("clarification_loop"))
    match = re.match(r"\s*([a-z_]+)", raw)
    field = _FIELD_TO_DRAFT.get(match.group(1), match.group(1)) if match else ""
    if field in draft and field != "task":
        draft.pop(field, None)
    draft["status"] = "asked"
    missing = missing_for(draft)
    if missing:
        lead = (
            "Sorry, that detail didn't look right."
            if field in FIELD_LABELS
            else ("Sorry, I didn't get that.")
        )
        ask = _ask_text({**state, "draft": draft, "missing_fields": missing}, deps)
        text = f"{lead}\n{ask}"
    else:
        text = "Sorry, something in those details didn't look right. Could you check them for me?"
    return _merge(
        {"draft": draft, "missing_fields": missing, "clarifications_in_a_row": count},
        _reply(state, text, "asked", code="invalid_request"),
    )


@_traced("check_and_quote")
def check_and_quote(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """Code: availability and price incl. extras for a new booking; alternatives if not
    available (BR-33). Change, extend and cancel are checked by their ``propose_*`` tool,
    which also checks the cutoff and treats the current booking as released (BR-30)."""
    deps = runtime.context
    draft = state.get("draft") or {}
    quoted = {"draft": {**draft, "status": "quoted"}}
    if draft.get("task") != "book":
        return quoted
    name, raw = build_tool_args(draft)
    avail_args = {
        "room_type": raw["room_type"],
        "check_in": raw["check_in"],
        "check_out": raw["check_out"],
        "adults": raw["adults"],
        "children": raw["children"],
    }
    result, log = call_tool(state, deps, "check_availability", avail_args)
    if isinstance(result, ToolError):
        return _on_error(state, deps, result, log)
    quote_args = {**{k: avail_args[k] for k in avail_args}, "extras": raw["extras"]}
    quote, qlog = call_tool(state, deps, "get_price_quote", quote_args)
    if isinstance(quote, ToolError):
        return _merge({"tool_log": [log]}, _on_error(state, deps, quote, qlog))
    return _merge(quoted, {"tool_log": [log, qlog]})


@_traced("propose")
def propose(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """Code: create the pending action (new idempotency key, 10-minute expiry); the LLM may
    phrase the read-back. The read-back is the task's reply; the guest graph's responder and
    output guard send it, and the turn then waits at the confirm gate."""
    deps = runtime.context
    draft = dict(state.get("draft") or {})
    draft.pop("confirm", None)
    name, raw = build_tool_args(draft)
    result, log = call_tool(state, deps, name, raw)
    if isinstance(result, ToolError):
        return _on_error(state, deps, result, log)
    pending: PendingAction = result
    template = pending.read_back
    if draft.pop("expired_note", False):
        template = f"{EXPIRED_NOTE}\n{template}"
    more = _more_rooms(draft)
    text, llm = say(state, deps, "read_back", template)
    if more:  # code text after phrasing: the guest must always see it (owner, 15 Dec)
        text = f"{text}\n\n{more['note']}"
    draft["status"] = "proposed"
    data = pending.model_dump(mode="json")
    data["read_back"] = text
    update = _merge(
        llm,
        {
            "draft": draft,
            "pending_action": data,
            "tool_log": [log],
            "clarifications_in_a_row": 0,
        },
        _reply(state, text, "proposed"),
    )
    if more:  # the next room is the next booking request (agents/coordinator.py, deferred)
        update["task_results"]["deferred"] = {"status": "waiting", "goal": more["goal"]}
    return update


def _more_rooms(draft: dict[str, Any]) -> dict[str, str] | None:
    """BR-17: one room per booking. For "two Deluxe rooms" this booking is room 1; the rest
    becomes a deferred booking request with every detail, started after this one's "yes"."""
    rooms = int(draft.get("rooms") or 1)
    if draft.get("task") != "book" or rooms < 2:
        return None
    left = rooms - 1
    room = str(draft.get("room_type"))
    plural = "room" if left == 1 else "rooms"
    guests = f"{draft.get('adults')} adults" + (
        f" and {draft['children']} children" if draft.get("children") else ""
    )
    extras = ", ".join(str(e.get("extra")) for e in draft.get("extras") or [])
    goal = (
        f"Book {left} more {room} {plural} from {draft.get('check_in')} to "
        f"{draft.get('check_out')} for {guests} per room"
        + (f" with {extras}" if extras else "")
        + f", guest {draft.get('guest_name')}, phone {draft.get('phone')}"
        + (f" ({left} rooms)" if left > 1 else "")
    )
    rest = "the second" if left == 1 else f"the other {left}, one at a time,"
    note = (
        f"You asked for {rooms} {room} rooms. Bookings are one room each, so I'll book the "
        f"first {room} now and set up {rest} right after you confirm this one."
    )
    return {"goal": goal, "note": note}


def read_confirmation(text: str) -> Literal["yes", "no", "unclear"]:
    """Code rules for plain answers; anything else goes to the ``reservation_confirm`` LLM."""
    if _YES.match(text):
        return "yes"
    if _NO.match(text):
        return "no"
    return "unclear"


def confirm_gate(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """BR-20: wait for the guest's answer to the read-back.

    ``interrupt()`` is the first statement: no side effect runs before it, because LangGraph
    re-runs this node from the start when the guest replies (§5.8). The reply is classified by
    code rules, then by a structured LLM call only if the rules can't tell.
    """
    pending = state.get("pending_action") or {}
    answer = interrupt(
        {"read_back": pending.get("read_back"), "expires_at": pending.get("expires_at")}
    )
    deps = runtime.context
    text = str(answer)
    # A new turn starts here (load_context does not run on resume): one reservation task.
    update: dict[str, Any] = {
        "messages": [{"role": "user", "content": text}],
        "plan": [{"id": "t1", "agent": "reservation", "goal": text}],
        "current_task": 0,
        "task_results": {"t1": {"agent": "reservation", "status": "running", "goal": text}},
    }
    with tracing.observe("node.confirm_gate", "span", input={"reply": text}) as obs:
        guard = check_input(text)
        decision: str
        also = ""
        if not guard.ok:
            decision = "unclear"
        elif guard.signals:
            reason = sorted(guard.signals)[0]
            obs.update(output={"decision": "handoff"})
            return _merge(update, request_handoff(reason))
        else:
            decision = read_confirmation(text)
            if decision == "unclear":
                _sync_budget(state, deps)
                prompt = get_prompt("reservation_confirm")
                try:
                    out = deps.gateway.structured(
                        prompt.compile(read_back=str(pending.get("read_back")), message=text),
                        ConfirmReply,
                        prompt=prompt,
                        budget=deps.budget,
                        name="llm.reservation_confirm",
                    )
                    decision = out.decision
                    also = (out.other_request or "").strip()
                    update = _merge(update, _llm_update(state, deps, prompt.name, prompt.version))
                except LLMError:
                    decision = "unclear"
        draft = dict(state.get("draft") or {})
        if decision == "yes":
            expires = datetime.fromisoformat(str(pending.get("expires_at")))
            if _now(deps) > expires:
                decision = "expired"
                draft["expired_note"] = True
        draft["confirm"] = decision
        update["draft"] = draft
        if decision == "no":
            update["pending_action"] = None
        if decision == "change":
            update["pending_action"] = None
        if decision == "unclear":
            update["clarifications_in_a_row"] = int(state.get("clarifications_in_a_row") or 0) + 1
        elif decision == "other":
            pass  # the pending action stays; the coordinator re-plans this message (§5.2)
        else:
            update["clarifications_in_a_row"] = 0
        if decision in ("yes", "no", "expired"):
            update = _merge(update, _follow_on_tasks(state, text, also))
        obs.update(output={"decision": decision, "also": bool(also)})
    return update


def _follow_on_tasks(state: GuestState, text: str, also: str) -> dict[str, Any]:
    """After the guest answered the read-back: the deferred second booking request (if one is
    waiting) and anything else asked in the same message ("yes, and what time is breakfast?")
    become later tasks of this turn. The first runs only after this task finished without a
    hand-off; the second is planned by the coordinator (agents/coordinator.py, ``replan``)."""
    plan = [{"id": "t1", "agent": "reservation", "goal": text}]
    results: dict[str, Any] = {"t1": {"agent": "reservation", "status": "running", "goal": text}}
    deferred = (state.get("task_results") or {}).get("deferred") or {}
    if deferred.get("status") == "waiting":
        goal = str(deferred.get("goal") or "")
        plan.append(
            {"id": "t2", "agent": "reservation", "goal": goal, "message": goal, "depends_on": "t1"}
        )
        results["t2"] = {"agent": "reservation", "status": "pending", "goal": goal}
    if also:
        tid = f"t{len(plan) + 1}"
        plan.append({"id": tid, "agent": "replan", "goal": also, "message": also})
        results[tid] = {"agent": "replan", "status": "pending", "goal": also}
    if len(plan) == 1:
        return {}
    return {"plan": plan, "task_results": results}


@_traced("reask")
def reask(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """The reply was unclear: ask again and wait at the gate (a clarification, BR-40)."""
    if int(state.get("clarifications_in_a_row") or 0) >= MAX_CLARIFICATIONS:
        return request_handoff("clarification_loop")
    return _reply(state, REASK, "reask")


@_traced("execute")
def execute(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """BR-20, §5.8: the only node that writes. Stored args + idempotency key, unchanged."""
    deps = runtime.context
    pending = state.get("pending_action") or {}
    action = str(pending["action"])
    result, log = call_tool(
        state,
        deps,
        action,
        dict(pending["args"]),
        idempotency_key=pending["idempotency_key"],
        expires_at=datetime.fromisoformat(str(pending["expires_at"])),
    )
    draft = dict(state.get("draft") or {})
    if isinstance(result, ToolError):
        if result.code == "expired_action":
            draft["expired_note"] = True
            draft["confirm"] = "expired"
            return {"draft": draft, "pending_action": None, "tool_log": [log]}
        return _on_error(state, deps, result, log)
    quote = pending.get("quote") or {}
    if action == "create_booking":
        template = readback.created_text(result)
    elif action == "change_booking":
        from decimal import Decimal

        template = readback.changed_text(result, Decimal(str(quote.get("previous_price_total"))))
    elif action == "extend_booking":
        template = readback.extended_text(result)
    else:
        template = readback.cancelled_text(result)
    keep = {k: v for k, v in draft.items() if k in ("guest_name", "phone", "email")}
    return {
        "draft": {**keep, "status": "done", "result_template": template},
        "pending_action": None,
        "tool_log": [log],
    }


@_traced("result")
def result(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """Tell the guest the outcome, from the tool result only, then end the task.

    In English this is the code-built text, so a "yes" never waits for a model (SPEC §5.4,
    v2.25). The code-built texts are English: for another language the LLM still phrases them.
    """
    deps = runtime.context
    draft = dict(state.get("draft") or {})
    if draft.get("task") == "none":
        return _merge({"draft": {}}, _reply(state, NOT_RESERVATION, "not_reservation"))
    if draft.get("confirm") == "no":
        keep = {k: v for k, v in draft.items() if k in ("guest_name", "phone", "email")}
        return _merge({"draft": keep}, _reply(state, DECLINED, "declined"))
    text = str(draft.pop("result_template", ""))
    llm: dict[str, Any] = {}
    if not (state.get("language") or "en").startswith("en"):
        text, llm = say(state, deps, "result", text)
    return _merge(llm, {"draft": draft}, _reply(state, text, "done"))


# --------------------------------------------------------------------------- routing (code)


def route_start(state: GuestState) -> str:
    draft = state.get("draft") or {}
    if draft.get("task") and draft.get("status") in ("asked", "unavailable", "not_verified"):
        return "extract_details"  # the guest is answering our question for the same task
    return "classify_task"


def _handoff_requested(state: GuestState) -> bool:
    return bool((state.get("handoff") or {}).get("pending"))


def route_after_classify(state: GuestState) -> str:
    if _handoff_requested(state):
        return "handoff"
    return "result" if (state.get("draft") or {}).get("task") == "none" else "extract_details"


def route_after_extract(state: GuestState) -> str:
    return "handoff" if _handoff_requested(state) else "check_missing"


def route_after_missing(state: GuestState) -> str:
    draft = state.get("draft") or {}
    if state.get("missing_fields"):
        return "ask_for_details"
    needs_id = draft.get("task") in IDENTITY_TASKS
    if needs_id and (
        state.get("verified_reference") != str(draft.get("reference", "")).upper()
        or not draft.get("booking")
    ):
        return "verify_identity"
    return "check_and_quote"


def route_after_verify(state: GuestState) -> str:
    if _handoff_requested(state):
        return "handoff"
    status = (state.get("draft") or {}).get("status")
    if status in ("not_verified", "done"):
        return "__end__"
    return "check_and_quote"


def route_after_quote(state: GuestState) -> str:
    if _handoff_requested(state):
        return "handoff"
    return "propose" if (state.get("draft") or {}).get("status") == "quoted" else "__end__"


def route_after_propose(state: GuestState) -> str:
    if _handoff_requested(state):
        return "handoff"
    return "__gate__" if state.get("pending_action") else "__end__"


def route_after_confirm(state: GuestState) -> str:
    if _handoff_requested(state):
        return "handoff"
    decision = (state.get("draft") or {}).get("confirm")
    return {
        "yes": "execute",
        "expired": "check_and_quote",
        "no": "result",
        "change": "extract_details",
        "other": "__replan__",
    }.get(str(decision), "reask")


def route_after_reask(state: GuestState) -> str:
    return "handoff" if _handoff_requested(state) else "__gate__"


def route_after_execute(state: GuestState) -> str:
    if _handoff_requested(state):
        return "handoff"
    draft = state.get("draft") or {}
    if draft.get("confirm") == "expired":
        return "check_and_quote"
    return "result" if draft.get("status") == "done" else "__end__"


def route_after_ask(state: GuestState) -> str:
    return "handoff" if _handoff_requested(state) else "__end__"


NODES: dict[str, Callable[..., dict[str, Any]]] = {
    "classify_task": classify_task,
    "extract_details": extract_details,
    "check_missing": check_missing,
    "ask_for_details": ask_for_details,
    "verify_identity": verify_identity,
    "check_and_quote": check_and_quote,
    "propose": propose,
    "confirm_gate": confirm_gate,
    "reask": reask,
    "execute": execute,
    "result": result,
}

# node -> (router, targets). Placeholders, mapped by add_workflow: "__end__" = the workflow is
# done for this turn; "__gate__" = a read-back is ready, wait for the guest's answer;
# "__replan__" = at the gate the guest asked about something else.
EDGES: dict[str, tuple[Callable[[GuestState], str], list[str]]] = {
    "classify_task": (route_after_classify, ["extract_details", "result", "handoff"]),
    "extract_details": (route_after_extract, ["check_missing", "handoff"]),
    "check_missing": (
        route_after_missing,
        ["ask_for_details", "verify_identity", "check_and_quote"],
    ),
    "ask_for_details": (route_after_ask, ["handoff", "__end__"]),
    "verify_identity": (route_after_verify, ["check_and_quote", "handoff", "__end__"]),
    "check_and_quote": (route_after_quote, ["propose", "handoff", "__end__"]),
    "propose": (route_after_propose, ["__gate__", "handoff", "__end__"]),
    "confirm_gate": (
        route_after_confirm,
        [
            "execute",
            "check_and_quote",
            "result",
            "extract_details",
            "reask",
            "handoff",
            "__replan__",
        ],
    ),
    "reask": (route_after_reask, ["__gate__", "handoff"]),
    "execute": (route_after_execute, ["result", "check_and_quote", "handoff", "__end__"]),
}
ENTRY = ["classify_task", "extract_details"]


def add_workflow(
    graph: StateGraph[Any, Any, Any, Any],
    *,
    end: str,
    gate: str = "confirm_gate",
    replan: str | None = None,
) -> None:
    """Add the workflow's nodes and code-decided edges to ``graph``.

    The workflow's nodes live in the graph they are added to (not a compiled subgraph), so its
    state updates go through the same reducers once and ``interrupt()`` pauses the whole
    conversation. ``end`` is where a finished task goes (``execute_plan`` in the guest graph);
    ``gate`` is where a ready read-back goes (the guest graph sends it through the responder
    and output guard first, then to ``confirm_gate``); ``replan`` is where a gate answer about
    something else goes (``load_context``, then the coordinator; default ``end``). The graph
    must already have a ``handoff`` node. Enter with :func:`route_start`.
    """
    names = {"__end__": end, "__gate__": gate, "__replan__": replan or end}
    for name, fn in NODES.items():
        graph.add_node(name, fn)
    for name, (router, targets) in EDGES.items():
        graph.add_conditional_edges(name, router, {t: names.get(t, t) for t in targets})
    graph.add_edge("result", end)


def build_reservation_graph(checkpointer: Any = None) -> Any:
    """The workflow on its own (unit tests, notebook): START → route_start → … → END."""
    g = StateGraph(GuestState, context_schema=GuestDeps)
    g.add_node("handoff", handoff)
    add_workflow(g, end="__end__")
    g.add_conditional_edges(START, route_start, ENTRY)
    g.add_edge("handoff", "__end__")
    return g.compile(checkpointer=checkpointer)
