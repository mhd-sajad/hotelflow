"""``propose_*`` tools: validate, price and build a pending action; never write (BR-20, §5.8).

Each one runs the same checks as its write tool through the booking engine's ``quote_*``
function (availability, cutoffs, identity, room + extras price), then returns a
:class:`~hotelflow.tools.contracts.PendingAction` with:

* ``args``: the validated write arguments, passed unchanged to the write tool by ``execute``;
* ``quote``: the priced read-back data;
* a fresh ``idempotency_key`` (uuid4) and ``expires_at`` = now + 10 minutes (SPEC §5.7);
* ``read_back``: the code-built read-back text (``tools/readback.py``).

The pending action lives in graph state, not in the database: nothing is stored until the guest
says yes. ``hotel_id`` comes from the ``ToolContext`` only (SEC-02).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine

from hotelflow.tools import booking, readback
from hotelflow.tools.context import ToolContext
from hotelflow.tools.contracts import (
    CancelBookingArgs,
    ChangeBookingArgs,
    ExtendBookingArgs,
    HotelRulesInfo,
    NewBookingArgs,
    PendingAction,
    ToolError,
    WriteAction,
)

PENDING_ACTION_TTL = timedelta(minutes=10)  # SPEC §5.7


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def _pending(
    action: WriteAction, args: Any, quote: Any, read_back: str, now: datetime
) -> PendingAction:
    return PendingAction(
        action=action,
        args=args,
        quote=quote,
        idempotency_key=uuid.uuid4(),
        expires_at=now + PENDING_ACTION_TTL,
        read_back=read_back,
    )


def _rules(ctx: ToolContext, now: datetime, engine: Engine | None) -> HotelRulesInfo | ToolError:
    return booking.get_hotel_rules(ctx, now=now, engine=engine)


def propose_booking(
    ctx: ToolContext,
    args: NewBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> PendingAction | ToolError:
    """BR-16, BR-20: every create check + price (room and extras), then the read-back."""
    t = _now(now)
    quote = booking.quote_booking(ctx, args, now=t, engine=engine)
    if isinstance(quote, ToolError):
        return quote
    rules = _rules(ctx, t, engine)
    if isinstance(rules, ToolError):
        return rules
    text = readback.booking_read_back(
        quote,
        guest_name=args.guest_name,
        phone=args.phone,
        email=args.email,
        checkin_time=rules.checkin_time,
        checkout_time=rules.checkout_time,
    )
    return _pending("create_booking", args, quote, text, t)


def propose_change(
    ctx: ToolContext,
    args: ChangeBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> PendingAction | ToolError:
    """BR-30, BR-72: identity, cutoff, availability as if released, re-priced total."""
    t = _now(now)
    quote = booking.quote_change(ctx, args, now=t, engine=engine)
    if isinstance(quote, ToolError):
        return quote
    return _pending("change_booking", args, quote, readback.change_read_back(quote), t)


def propose_extend(
    ctx: ToolContext,
    args: ExtendBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> PendingAction | ToolError:
    """BR-31: a new linked booking for the extra nights (no cutoff)."""
    t = _now(now)
    quote = booking.quote_extend(ctx, args, now=t, engine=engine)
    if isinstance(quote, ToolError):
        return quote
    return _pending("extend_booking", args, quote, readback.extend_read_back(quote), t)


def propose_cancel(
    ctx: ToolContext,
    args: CancelBookingArgs,
    *,
    now: datetime | None = None,
    engine: Engine | None = None,
) -> PendingAction | ToolError:
    """BR-32: identity and cutoff; after the cutoff the workflow hands off."""
    t = _now(now)
    quote = booking.quote_cancel(ctx, args, now=t, engine=engine)
    if isinstance(quote, ToolError):
        return quote
    rules = _rules(ctx, t, engine)
    if isinstance(rules, ToolError):
        return rules
    return _pending(
        "cancel_booking", args, quote, readback.cancel_read_back(quote, rules.timezone), t
    )
