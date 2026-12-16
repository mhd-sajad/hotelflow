"""Turn the result of one guest turn into the chat reply of SPEC §8.1.

Everything here is built by **code** from the graph state the session layer returns
(``TurnResult.state``, SPEC §5.6) and from the database, never from the model's text:

* ``pending_action`` and ``quick_replies``: from ``state.pending_action`` while the
  conversation is paused at ``confirm_gate`` (BR-20, §5.8).
* ``booking``: when a write tool succeeded **this turn** (its ``tool_log`` entry), the stored
  booking is read back by reference (``tools.booking.summary_by_reference``), so the card shows
  the saved ``price_total`` = room + extras (AC-16) and each extra (BR-73).
* ``handoff``: the turn ran the ``handoff`` node (BR-41).
* ``suggested_room_type_ids``: this hotel's room types whose name appears in the reply.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, select

from hotelflow.agents.session import TurnResult
from hotelflow.api.schemas import (
    BookingConfirmation,
    ChatResponse,
    PendingActionView,
    PendingType,
    QuoteExtra,
    QuoteView,
)
from hotelflow.db.models import Hotel, Message, RoomType
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking
from hotelflow.tools.context import ToolContext
from hotelflow.tools.contracts import BookingSummary, ToolError

# "Change something" reaches the confirm gate like typed words: decision "change" (16 Dec QA).
YES_NO = ["Yes", "No", "Change something"]
WRITE_TYPES: dict[str, PendingType] = {
    "create_booking": "create",
    "change_booking": "change",
    "extend_booking": "extend",
    "cancel_booking": "cancel",
}


def _turn(state: dict[str, Any]) -> int:
    return sum(1 for m in state.get("messages") or [] if m.get("role") == "user")


def _extras(lines: list[dict[str, Any]] | None) -> list[QuoteExtra]:
    return [QuoteExtra.model_validate(x) for x in lines or []]


def quote_view(quote: dict[str, Any]) -> QuoteView | None:
    """``PriceQuote`` (create) or ``ChangeQuote`` (change/extend); ``None`` for a cancel."""
    if "price_total" not in quote:
        return None
    return QuoteView(
        room_type=str(quote.get("room_type", "")),
        nights=int(quote.get("nights", 0)),
        nightly_price=Decimal(str(quote["nightly_price"])) if quote.get("nightly_price") else None,
        room_total=Decimal(str(quote["room_total"])),
        extras=_extras(quote.get("extras")),
        extras_total=Decimal(str(quote.get("extras_total") or "0")),
        price_total=Decimal(str(quote["price_total"])),
        previous_price_total=(
            Decimal(str(quote["previous_price_total"]))
            if quote.get("previous_price_total") is not None
            else None
        ),
    )


def pending_view(state: dict[str, Any]) -> PendingActionView | None:
    pending = state.get("pending_action") or {}
    if not pending:
        return None
    kind = WRITE_TYPES.get(str(pending.get("action")))
    if kind is None:
        return None
    args: dict[str, Any] = pending.get("args") or {}
    quote: dict[str, Any] = pending.get("quote") or {}
    draft: dict[str, Any] = state.get("draft") or {}
    current: dict[str, Any] = draft.get("booking") or {}
    new = kind == "create"
    return PendingActionView(
        type=kind,
        reference=None if new else (quote.get("reference") or args.get("reference")),
        guest_name=args.get("guest_name") if new else (draft.get("guest_name") or None),
        room_type=quote.get("room_type") or args.get("room_type") or current.get("room_type"),
        check_in=quote.get("check_in_date") or args.get("check_in"),  # type: ignore[arg-type]
        check_out=quote.get("check_out_date") or args.get("check_out"),  # type: ignore[arg-type]
        adults=args.get("adults") if new else None,
        children=args.get("children", 0) if new else None,
        quote=quote_view(quote),
        expires_at=pending["expires_at"],
    )


def _written_this_turn(state: dict[str, Any]) -> tuple[PendingType, str] | None:
    """The write that succeeded in this turn, from the tool log (BR-43): (type, reference)."""
    turn = _turn(state)
    for entry in reversed(state.get("tool_log") or []):
        kind = WRITE_TYPES.get(str(entry.get("tool")))
        if kind and entry.get("ok") and entry.get("turn") == turn:
            ref = (entry.get("result") or {}).get("reference")
            if ref:
                return kind, str(ref)
    return None


def _hhmm(t: Any) -> str:
    return t.strftime("%H:%M")


def confirmation(
    ctx: ToolContext, kind: PendingType, reference: str, engine: Engine
) -> BookingConfirmation | None:
    summary = booking.summary_by_reference(ctx, reference, engine=engine)
    if isinstance(summary, ToolError) or not isinstance(summary, BookingSummary):
        return None
    with tenant_session(ctx.hotel_id, engine) as s:
        hotel = s.scalars(select(Hotel).where(Hotel.id == ctx.hotel_id)).one()
        checkin, checkout = _hhmm(hotel.checkin_time), _hhmm(hotel.checkout_time)
    return BookingConfirmation(
        action=kind,
        reference=summary.reference,
        status=summary.status,
        guest_name=summary.guest_name,
        room_type=summary.room_type,
        check_in=summary.check_in_date,
        check_out=summary.check_out_date,
        checkin_time=checkin,
        checkout_time=checkout,
        adults=summary.adults,
        children=summary.children,
        nights=summary.nights,
        room_total=summary.price_total - summary.extras_total,
        extras=[QuoteExtra.model_validate(x.model_dump()) for x in summary.extras],
        extras_total=summary.extras_total,
        price_total=summary.price_total,
        payment_status=summary.payment_status,
    )


def suggested_room_types(hotel_id: uuid.UUID, reply: str, engine: Engine) -> list[uuid.UUID]:
    if not reply:
        return []
    with tenant_session(hotel_id, engine) as s:
        types = s.execute(
            select(RoomType.id, RoomType.name).where(RoomType.hotel_id == hotel_id)
        ).all()
    found: list[tuple[int, uuid.UUID]] = []
    for rt_id, name in types:
        m = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", reply, flags=re.IGNORECASE)
        if m:
            found.append((m.start(), rt_id))
    return [rt_id for _, rt_id in sorted(found)]


def reply_message_id(
    hotel_id: uuid.UUID, conversation_id: uuid.UUID, client_message_id: str, engine: Engine
) -> uuid.UUID | None:
    """Id of the stored assistant message for this guest message (session stores it as
    ``<client_message_id>:reply``)."""
    with tenant_session(hotel_id, engine) as s:
        return s.scalar(
            select(Message.id).where(
                Message.hotel_id == hotel_id,
                Message.conversation_id == conversation_id,
                Message.client_message_id == f"{client_message_id}:reply",
            )
        )


def build_response(
    ctx: ToolContext, turn: TurnResult, client_message_id: str, engine: Engine
) -> ChatResponse:
    message_id = reply_message_id(ctx.hotel_id, turn.conversation_id, client_message_id, engine)
    if turn.duplicate or not turn.state:
        # A repeated client_message_id (or "please wait"): the stored reply only (§8.1).
        return ChatResponse(
            conversation_id=turn.conversation_id, message_id=message_id, reply=turn.reply
        )
    state = turn.state
    pending = pending_view(state) if turn.awaiting_confirmation else None
    written = _written_this_turn(state)
    conv_ctx = ToolContext(
        hotel_id=ctx.hotel_id, role=ctx.role, conversation_id=turn.conversation_id
    )
    return ChatResponse(
        conversation_id=turn.conversation_id,
        message_id=message_id,
        reply=turn.reply,
        quick_replies=list(YES_NO) if pending else [],
        suggested_room_type_ids=suggested_room_types(ctx.hotel_id, turn.reply, engine),
        pending_action=pending,
        booking=confirmation(conv_ctx, *written, engine) if written else None,
        handoff="handoff" in turn.path,
    )
