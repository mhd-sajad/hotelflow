"""Conversation summaries (SPEC BR-42, BR-43; AC-07).

When a conversation ends (30 minutes idle, or the guest closed the chat), it gets one summary
with four parts: what the guest wanted, the outcome, the actions taken and the open items.

* **Outcome and actions come from the tool-call log by code** (BR-43): ``outcome_from_log`` and
  ``actions_from_log`` read the ``tool_calls`` rows of the conversation; the alerts table adds
  the hand-off lines. The model never writes them.
* **The model writes only two short texts** (``SummaryText``): what the guest wanted and any
  open items in the guest's words. Code checks them (``text_ok``): no claim of a booking,
  change or cancellation the log lacks (the output guard's claim rules), no amount, reference
  or exact date that is neither in the actions nor in the transcript, phones masked (SEC-08).
  If the check fails or the model is down, a code-only text is used, so every ended
  conversation still gets a summary (AC-07).
* The summary is written once: ``UPDATE … WHERE summary IS NULL``; a later call returns it.

Entry point: :func:`summarize_conversation` (``hotelflow/jobs/conversations.py`` calls it for
every ended conversation without a summary). It reads and writes only through the hotel's
tenant session (SEC-01, SEC-03).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Engine, select, update

from hotelflow.db.models import Alert, Conversation, Hotel, Message, ToolCall
from hotelflow.db.session import tenant_session
from hotelflow.guards.output import check_output
from hotelflow.guards.pii import mask_phone_numbers
from hotelflow.llm import tracing
from hotelflow.llm.gateway import LLMError, LLMGateway, default_gateway, fast_reasoning
from hotelflow.llm.prompts import get_prompt
from hotelflow.tools import readback

# The badge values of the manager portal (SPEC §11.1; web/src/api/types.ts `Outcome`).
OUTCOMES = ("handed_off", "booked", "changed", "cancelled", "info")
_WRITES = {
    "create_booking": ("booked", "Booked"),
    "change_booking": ("changed", "Changed"),
    "extend_booking": ("changed", "Extended"),
    "cancel_booking": ("cancelled", "Cancelled"),
}
_PROPOSALS = {
    "propose_booking": "a booking read-back",
    "propose_change": "a change read-back",
    "propose_extend": "an extension read-back",
    "propose_cancel": "a cancellation read-back",
}
MAX_TRANSCRIPT_MESSAGES = 40
MAX_TRANSCRIPT_CHARS = 8000
MAX_FIELD_CHARS = 400


@dataclass(frozen=True)
class LoggedCall:
    """One ``tool_calls`` row, as the summary reads it."""

    tool: str
    ok: bool
    args: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)


class SummaryText(BaseModel):
    """The only part the model writes (BR-43). No outcome, no actions, no ids."""

    model_config = ConfigDict(extra="forbid")
    wanted: str = Field(description="One sentence: what the guest wanted.")
    open_items: str = Field(description='What the guest still needs, or "none".')


# --------------------------------------------------------------------------- code parts (BR-43)


def outcome_from_log(calls: Iterable[LoggedCall]) -> str:
    """The outcome badge from the successful writes. A hand-off wins: the manager has to act;
    then booked, changed, cancelled; no successful write = ``info``."""
    done = {c.tool for c in calls if c.ok}
    if "create_alert" in done:
        return "handed_off"
    for outcome in ("booked", "changed", "cancelled"):
        if any(_WRITES.get(t, ("",))[0] == outcome for t in done):
            return outcome
    return "info"


def _money(value: Any) -> str:
    try:
        return readback.money(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return str(value)


def _action_line(call: LoggedCall) -> str:
    _, verb = _WRITES[call.tool]
    r = call.result
    ref = r.get("reference") or "a booking"
    if call.tool == "cancel_booking" or not r.get("room_type"):
        return f"{verb} {ref}"
    nights = int(r.get("nights") or 0)
    stay = f"{r.get('check_in_date')} to {r.get('check_out_date')}"
    if nights:
        stay += f" ({nights} night{'s' if nights != 1 else ''})"
    line = f"{verb} {ref}: {r['room_type']}, {stay}"
    if r.get("price_total") is not None:
        line += f", total {_money(r['price_total'])}"
    return line


def actions_from_log(calls: Iterable[LoggedCall], alerts: Sequence[str] = ()) -> list[str]:
    """Readable lines for every successful write, in order, then one line per hand-off alert."""
    lines = [_action_line(c) for c in calls if c.ok and c.tool in _WRITES]
    lines += [f"Handed off to the manager ({reason})" for reason in alerts]
    return lines


def code_open_items(calls: Sequence[LoggedCall], open_alerts: Sequence[str] = ()) -> list[str]:
    """Open items code can see: open alerts, and a read-back the guest never confirmed."""
    items = [f"Manager to follow up: open alert ({reason})" for reason in open_alerts]
    last_write = max((i for i, c in enumerate(calls) if c.ok and c.tool in _WRITES), default=-1)
    unconfirmed = [
        _PROPOSALS[c.tool]
        for i, c in enumerate(calls)
        if i > last_write and c.ok and c.tool in _PROPOSALS
    ]
    if unconfirmed:
        items.append(f"Not confirmed by the guest: {unconfirmed[-1]}")
    return items


def compose(wanted: str, outcome: str, actions: Sequence[str], open_items: Sequence[str]) -> str:
    """The stored summary: four labelled lines (BR-42)."""
    return "\n".join(
        [
            f"Guest wanted: {wanted}",
            f"Outcome: {outcome}",
            f"Actions: {'; '.join(actions) if actions else 'none'}",
            f"Open items: {'; '.join(open_items) if open_items else 'none'}",
        ]
    )


# --------------------------------------------------------------------------- model part


def clean(text: SummaryText) -> SummaryText:
    """Phones masked (SEC-08), whitespace trimmed, length capped."""
    return SummaryText(
        wanted=" ".join(str(mask_phone_numbers(text.wanted)).split())[:MAX_FIELD_CHARS],
        open_items=" ".join(str(mask_phone_numbers(text.open_items)).split())[:MAX_FIELD_CHARS],
    )


def text_ok(text: SummaryText, calls: Sequence[LoggedCall], transcript: str = "") -> bool:
    """BR-43: the model's text claims no write the log lacks and adds no amount, reference or
    exact date that is neither in the actions nor in the transcript."""
    words = f"{text.wanted} {text.open_items}"
    log = [{"tool": c.tool, "ok": c.ok} for c in calls]
    if not check_output(words, log).ok:
        return False
    known = readback.fact_tokens(" ".join(actions_from_log(calls)) + " " + transcript)
    return readback.fact_tokens(words) <= known


def _none(value: str) -> bool:
    return value.strip().lower().rstrip(".") in ("", "none", "nothing", "n/a", "no")


def _fallback_wanted(messages: Sequence[tuple[str, str]]) -> str:
    first = next((content for role, content in messages if role == "user"), "")
    if not first:
        return "(no guest message)"
    return f'(first message) "{mask_phone_numbers(" ".join(first.split()))[:200]}"'


def _transcript(messages: Sequence[tuple[str, str]]) -> str:
    rows = [f"{role}: {' '.join(content.split())}" for role, content in messages]
    text = "\n".join(rows[-MAX_TRANSCRIPT_MESSAGES:])
    return str(mask_phone_numbers(text))[-MAX_TRANSCRIPT_CHARS:]


# --------------------------------------------------------------------------- entry point


@dataclass
class _Loaded:
    hotel_name: str
    messages: list[tuple[str, str]]
    calls: list[LoggedCall]
    alerts: list[tuple[str, str]]  # (reason, status)


def _load(hotel_id: uuid.UUID, conversation_id: uuid.UUID, engine: Engine | None) -> Any:
    """(existing summary or None, loaded data or None when the conversation isn't ended)."""
    with tenant_session(hotel_id, engine) as s:
        conv = s.scalars(
            select(Conversation).where(
                Conversation.hotel_id == hotel_id, Conversation.id == conversation_id
            )
        ).one_or_none()
        if conv is None:
            return None, None
        if conv.summary:
            return conv.summary, None
        if conv.status != "ended":
            return None, None
        hotel = s.scalars(select(Hotel.name).where(Hotel.id == hotel_id)).one()
        messages = [
            (m.role, m.content)
            for m in s.scalars(
                select(Message)
                .where(Message.hotel_id == hotel_id, Message.conversation_id == conversation_id)
                .order_by(Message.created_at)
            )
        ]
        calls = [
            LoggedCall(r.tool, bool(r.ok), r.args_json or {}, r.result_json or {})
            for r in s.scalars(
                select(ToolCall)
                .where(ToolCall.hotel_id == hotel_id, ToolCall.conversation_id == conversation_id)
                .order_by(ToolCall.created_at)
            )
        ]
        alerts = [
            (a.reason, a.status)
            for a in s.scalars(
                select(Alert)
                .where(Alert.hotel_id == hotel_id, Alert.conversation_id == conversation_id)
                .order_by(Alert.created_at)
            )
        ]
        return None, _Loaded(hotel, messages, calls, alerts)


def _model_text(
    data: _Loaded, actions: list[str], open_items: list[str], gateway: LLMGateway
) -> tuple[SummaryText | None, str]:
    transcript = _transcript(data.messages)
    prompt = get_prompt("summary")
    messages = prompt.compile(
        hotel_name=data.hotel_name,
        actions="; ".join(actions) or "none",
        open_items="; ".join(open_items) or "none",
        transcript=transcript,
    )
    try:
        out = gateway.structured(
            messages, SummaryText, prompt=prompt, name="llm.summary", reasoning=fast_reasoning()
        )
    except (LLMError, ValidationError):
        return None, transcript
    return clean(out), transcript


def summarize_conversation(
    hotel_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    engine: Engine | None = None,
    gateway: LLMGateway | None = None,
) -> str | None:
    """Write the BR-42 summary of an ended conversation and return it.

    Returns the existing summary if there is one, and None for an unknown (or other hotel's)
    conversation or one that has not ended yet.
    """
    existing, data = _load(hotel_id, conversation_id, engine)
    if data is None:
        return existing
    outcome = outcome_from_log(data.calls)
    actions = actions_from_log(data.calls, [reason for reason, _ in data.alerts])
    open_items = code_open_items(data.calls, [r for r, st in data.alerts if st != "resolved"])

    scope = tracing.TraceScope(hotel_id, conversation_id)
    with tracing.trace_turn("conversation.summary", scope, input={"outcome": outcome}) as root:
        text, transcript = _model_text(data, actions, open_items, gateway or default_gateway())
        used_model = text is not None and text_ok(text, data.calls, transcript)
        wanted = text.wanted if used_model and text else _fallback_wanted(data.messages)
        if used_model and text and not _none(text.open_items):
            open_items = [*open_items, text.open_items]
        summary = compose(wanted, outcome, actions, open_items)
        root.update(output={"outcome": outcome, "model_text_used": used_model})

    with tenant_session(hotel_id, engine) as s:
        written = s.execute(
            update(Conversation)
            .where(
                Conversation.hotel_id == hotel_id,
                Conversation.id == conversation_id,
                Conversation.summary.is_(None),
            )
            .values(summary=summary, outcome=outcome)
            .returning(Conversation.id)
        ).first()
        if written is None:  # another run wrote it first: keep that one
            return s.scalars(
                select(Conversation.summary).where(
                    Conversation.hotel_id == hotel_id, Conversation.id == conversation_id
                )
            ).one_or_none()
    return summary
