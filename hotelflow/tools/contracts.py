"""Tool contracts (SPEC §5.9, AC-18): every tool's input, success output and error models.

This module is the single place that says what each tool accepts and returns. The booking engine
(``tools/booking.py``) and the concierge tools import their models from here, and
``tests/unit/test_contracts.py`` reads the §5.9 table out of ``SPEC.md`` and checks this module
against it, so the spec, the contracts and the code can't drift apart silently.

Every tool:

* receives a :class:`~hotelflow.tools.context.ToolContext` from code. ``hotel_id`` and role are
  **never** fields of an input model below (SEC-02); every input model forbids extra keys, so a
  model that tries to pass ``hotel_id`` gets ``invalid_request``;
* returns its success model **or** a :class:`ToolError` whose ``code`` is in the closed list
  :data:`ERROR_CODES` (adding a code is a spec change);
* is run through :func:`invoke` by the reservation workflow (``agents/reservation.py``): it
  validates raw arguments (``invalid_request``), runs the tool, and turns any unexpected
  exception into ``internal_error``, so no raw exception reaches the LLM.

:data:`TOOL_CONTRACTS` is the registry: one :class:`ToolContract` per row of the §5.9 table
(the four write tools of the ``create_booking / ... / cancel_booking`` row get one entry each).
"""

from __future__ import annotations

import importlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from hotelflow.llm import tracing
from hotelflow.rag.topics import TopicKey  # the coverage checklist keys, defined once
from hotelflow.tools import booking_rules as rules
from hotelflow.tools.booking_rules import ExtraUnit
from hotelflow.tools.context import ToolContext

# --------------------------------------------------------------------------- errors

ErrorCode = Literal[
    "invalid_request",
    "invalid_phone",
    "past_date",
    "min_stay",
    "too_far_ahead",
    "unknown_room_type",
    "unknown_extra",
    "party_too_large",
    "not_available",
    "no_longer_available",
    "not_verified",
    "after_cutoff",
    "invalid_status",
    "expired_action",
    "rate_limited",
    "internal_error",
]
ERROR_CODES: frozenset[str] = frozenset(get_args(ErrorCode))

# Every tool can return these two: bad arguments (checked by `invoke`) and an unexpected failure.
COMMON_ERRORS: frozenset[ErrorCode] = frozenset({"invalid_request", "internal_error"})

MAX_EXTRAS_PER_BOOKING = 10
MAX_EXTRA_COUNT = 10


class RoomTypeAvailability(BaseModel):
    room_type: str
    available_rooms: int
    nightly_price: Decimal
    nights: int
    price_total: Decimal  # room only; extras are priced by get_price_quote
    fits_party: bool


class DateOption(BaseModel):
    check_in_date: date
    check_out_date: date
    available_rooms: int


class Alternatives(BaseModel):
    """BR-33 / BR-30: what to offer when the request can't be met."""

    other_room_types: list[RoomTypeAvailability] = Field(default_factory=list)
    nearest_dates: list[DateOption] = Field(default_factory=list)


class ToolError(BaseModel):
    """Typed error ``{code, message, alternatives?}`` returned to the workflow and the LLM."""

    ok: Literal[False] = False
    code: ErrorCode
    message: str
    alternatives: Alternatives | None = None


# --------------------------------------------------------------------------- inputs
# LLM-visible fields only. Field names follow the "Input" column of SPEC §5.9 exactly.


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class NoArgs(_Args):
    """For tools that take no arguments (the hotel comes from the ToolContext)."""


class ExtraRequest(_Args):
    """One extra the guest wants (BR-72). Matched to the hotel's active extras by key or name.

    ``count`` is how many of the item (``per_stay`` / ``per_night``) or how many guests it is
    for (``per_guest_per_night``). Left out: 1 item, or every guest in the party.
    """

    extra: str = Field(min_length=1, max_length=60, description="Extra key or name")
    count: int | None = Field(default=None, ge=1, le=MAX_EXTRA_COUNT)


def _no_duplicate_extras(extras: list[ExtraRequest] | None) -> list[ExtraRequest] | None:
    if extras is None:
        return None
    seen = [e.extra.strip().lower() for e in extras]
    if len(seen) != len(set(seen)):
        raise ValueError("each extra may be listed only once")
    return extras


ExtraList = list[ExtraRequest]


class _StayArgs(_Args):
    check_in: date
    check_out: date


class CheckAvailabilityArgs(_StayArgs):
    room_type: str | None = Field(default=None, max_length=100)
    adults: int = Field(ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)


class PriceQuoteArgs(_StayArgs):
    room_type: str = Field(min_length=1, max_length=100)
    adults: int = Field(ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)
    extras: ExtraList = Field(default_factory=list, max_length=MAX_EXTRAS_PER_BOOKING)

    _extras_unique = field_validator("extras")(_no_duplicate_extras)


class NewBookingArgs(_StayArgs):
    """BR-16: everything required to book, plus optional extras (BR-72)."""

    guest_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=6, max_length=32)
    email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    room_type: str = Field(min_length=1, max_length=100)
    adults: int = Field(ge=1, le=20)
    children: int = Field(default=0, ge=0, le=20)
    extras: ExtraList = Field(default_factory=list, max_length=MAX_EXTRAS_PER_BOOKING)

    _extras_unique = field_validator("extras")(_no_duplicate_extras)

    @field_validator("phone")
    @classmethod
    def _norm_phone(cls, v: str) -> str:
        return rules.normalize_phone(v)


# propose_booking takes exactly what create_booking will write.
ProposeBookingArgs = NewBookingArgs


class IdentityArgs(_Args):
    """BR-21: reference **and** phone."""

    reference: str = Field(min_length=1, max_length=32)
    phone: str = Field(min_length=1, max_length=32)


FindBookingArgs = IdentityArgs


class ChangeBookingArgs(IdentityArgs):
    """BR-30 / BR-72. ``extras`` is the **full new list** (``[]`` removes all); None keeps them."""

    new_check_in: date | None = None
    new_check_out: date | None = None
    new_room_type: str | None = Field(default=None, max_length=100)
    extras: ExtraList | None = Field(default=None, max_length=MAX_EXTRAS_PER_BOOKING)

    _extras_unique = field_validator("extras")(_no_duplicate_extras)

    @model_validator(mode="after")
    def _something_to_change(self) -> ChangeBookingArgs:
        if (
            self.new_check_in is None
            and self.new_check_out is None
            and self.new_room_type is None
            and self.extras is None
        ):
            raise ValueError("nothing to change")
        return self


ProposeChangeArgs = ChangeBookingArgs


class ExtendBookingArgs(IdentityArgs):
    new_check_out: date


ProposeExtendArgs = ExtendBookingArgs


class CancelBookingArgs(IdentityArgs):
    pass


ProposeCancelArgs = CancelBookingArgs


class SearchHotelDocsArgs(_Args):
    query: str = Field(min_length=2, max_length=300, description="The guest's question, in full")
    topic: TopicKey | None = None


AlertReason = Literal[
    "clarification_loop",
    "asked_for_human",
    "frustrated",
    "unsupported_request",
    "identity_check_failed",
    "after_cutoff",
    "hotel_full",
    "agent_error",
]


class CreateAlertArgs(_Args):
    """BR-41. Called by the handoff node with a reason decided by code (BR-40)."""

    reason: AlertReason
    summary: str = Field(min_length=1, max_length=2000)


# Manager agent (SPEC §5.10): read-only reports over a date range in hotel time, both ends
# included. A range is at most MAX_REPORT_DAYS long.
MAX_REPORT_DAYS = 62
BookingStatus = Literal["confirmed", "checked_in", "completed", "cancelled", "no_show"]


class DateRangeArgs(_Args):
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _range(self) -> DateRangeArgs:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if (self.end_date - self.start_date).days >= MAX_REPORT_DAYS:
            raise ValueError(f"a range covers at most {MAX_REPORT_DAYS} days")
        return self


class OccupancyArgs(_Args):
    """Nights from start_date to end_date (one night if end_date is left out)."""

    start_date: date
    end_date: date | None = None

    @model_validator(mode="after")
    def _range(self) -> OccupancyArgs:
        end = self.end_date or self.start_date
        if end < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if (end - self.start_date).days >= MAX_REPORT_DAYS:
            raise ValueError(f"a range covers at most {MAX_REPORT_DAYS} days")
        return self


class BookingsArgs(_Args):
    """Bookings by check-in date (hotel time), status and room type; all filters optional."""

    status: BookingStatus | None = None
    check_in_from: date | None = None
    check_in_to: date | None = None
    room_type: str | None = Field(default=None, max_length=80)
    reference: str | None = Field(default=None, max_length=20)


# --------------------------------------------------------------------------- outputs


class HotelRulesInfo(BaseModel):
    """get_hotel_rules: BR-02, BR-32, BR-15 settings and the hotel's local now (BR-51)."""

    ok: Literal[True] = True
    timezone: str
    checkin_time: time
    checkout_time: time
    cancel_cutoff_h: int
    max_advance_days: int
    local_now: datetime


class RoomTypeInfo(BaseModel):
    name: str
    capacity_adults: int
    capacity_children: int
    description: str
    nightly_price: Decimal
    image_url: str | None = None


class ExtraInfo(BaseModel):
    """An active extra as the hotel sells it (BR-70, BR-71: from the database only)."""

    key: str
    name: str
    description: str
    price: Decimal
    unit: ExtraUnit
    currency: Literal["INR"] = "INR"


class ExtraLine(BaseModel):
    """One priced extra in a quote, read-back or booking (BR-73)."""

    key: str
    name: str
    unit: ExtraUnit
    count: int
    nights: int
    quantity: int  # billed units = booking_extras.quantity
    unit_price: Decimal
    total_price: Decimal


class Availability(BaseModel):
    ok: Literal[True] = True
    check_in_date: date
    check_out_date: date
    nights: int
    room_types: list[RoomTypeAvailability]


class PriceQuote(BaseModel):
    """BR-13 / BR-73: room + each extra; ``price_total = room_total + extras_total``."""

    ok: Literal[True] = True
    room_type: str
    check_in_date: date
    check_out_date: date
    nights: int
    adults: int
    children: int
    nightly_price: Decimal
    room_total: Decimal
    extras: list[ExtraLine] = Field(default_factory=list)
    extras_total: Decimal
    price_total: Decimal
    currency: Literal["INR"] = "INR"


class BookingSummary(BaseModel):
    ok: Literal[True] = True
    reference: str
    status: str
    guest_name: str
    room_type: str
    room_number: str
    check_in_date: date
    check_out_date: date
    start_at: datetime
    end_at: datetime
    nights: int
    adults: int
    children: int
    extras: list[ExtraLine] = Field(default_factory=list)
    extras_total: Decimal = Decimal("0.00")
    price_total: Decimal  # stored total: room + extras (AC-16)
    currency: Literal["INR"] = "INR"
    payment_status: str
    cancel_deadline: datetime
    extends_reference: str | None = None


class DroppedExtra(BaseModel):
    """An extra on the booking that the hotel no longer offers, left out of a change or
    extension (owner, 14 Dec). The read-back must tell the guest."""

    key: str
    name: str
    reason: Literal["no_longer_offered"] = "no_longer_offered"


class ChangeQuote(BaseModel):
    """Read-back for a change or extension before the guest says yes."""

    ok: Literal[True] = True
    reference: str
    kind: Literal["change", "extend"]
    room_type: str
    room_number: str
    same_room: bool
    check_in_date: date
    check_out_date: date
    nights: int
    room_total: Decimal
    extras: list[ExtraLine] = Field(default_factory=list)
    extras_total: Decimal = Decimal("0.00")
    price_total: Decimal
    previous_price_total: Decimal
    # Switched-off extras dropped from the booking; the read-back says so with the new total.
    dropped_extras: list[DroppedExtra] = Field(default_factory=list)
    currency: Literal["INR"] = "INR"


class CancelQuote(BaseModel):
    ok: Literal[True] = True
    reference: str
    check_in_date: date
    check_out_date: date
    cancel_deadline: datetime


class Passage(BaseModel):
    section_title: str
    section_number: str | None = None
    page: int = Field(ge=1)
    document_kind: Literal["policy_pdf", "manager_faq"]
    score: float = Field(ge=0, le=1)


class SearchResult(BaseModel):
    ok: Literal[True] = True
    passages: list[Passage]


WriteAction = Literal["create_booking", "change_booking", "extend_booking", "cancel_booking"]


class PendingAction(BaseModel):
    """What ``propose_*`` stores in graph state for ``confirm_gate`` (SPEC §5.6, §5.8).

    ``args`` are the validated write arguments; ``execute`` passes them and the key unchanged.
    """

    ok: Literal[True] = True
    action: WriteAction
    args: NewBookingArgs | ChangeBookingArgs | ExtendBookingArgs | CancelBookingArgs
    quote: PriceQuote | ChangeQuote | CancelQuote
    idempotency_key: uuid.UUID
    expires_at: datetime
    read_back: str


class AlertCreated(BaseModel):
    ok: Literal[True] = True
    alert_id: uuid.UUID
    already_open: bool = False


class NightOccupancy(BaseModel):
    night: date
    rooms_booked: int
    rooms_free: int
    occupancy_pct: Decimal


class OccupancyReport(BaseModel):
    ok: Literal[True] = True
    start_date: date
    end_date: date
    rooms_in_service: int
    nights: list[NightOccupancy]
    average_occupancy_pct: Decimal


class BookingRow(BaseModel):
    reference: str
    status: str
    guest_name: str
    phone_masked: str  # SEC-08: last 4 digits only
    room_type: str
    room_number: str
    check_in_date: date
    check_out_date: date
    nights: int
    adults: int
    children: int
    extras: list[str] = Field(default_factory=list)
    price_total: Decimal
    channel: str


class BookingList(BaseModel):
    ok: Literal[True] = True
    count: int
    bookings: list[BookingRow]
    truncated: bool = False  # more matched than were returned


class RevenueReport(BaseModel):
    """Stays checking in within the range, cancelled and no-show left out."""

    ok: Literal[True] = True
    start_date: date
    end_date: date
    bookings: int
    room_revenue: Decimal
    extras_revenue: Decimal
    total_revenue: Decimal


class AlertRow(BaseModel):
    reason: str
    status: str
    summary: str
    created_at: datetime


class AlertList(BaseModel):
    ok: Literal[True] = True
    count: int
    alerts: list[AlertRow]


class OutcomeReport(BaseModel):
    """Conversations that ended within the range (hotel time), by BR-42 outcome badge."""

    ok: Literal[True] = True
    start_date: date
    end_date: date
    ended: int
    by_outcome: dict[str, int]
    without_summary: int


class ExtraSale(BaseModel):
    extra: str
    name: str
    quantity: int
    revenue: Decimal


class ExtrasSalesReport(BaseModel):
    """Extras on stays checking in within the range, cancelled and no-show left out."""

    ok: Literal[True] = True
    start_date: date
    end_date: date
    lines: list[ExtraSale]
    total_revenue: Decimal


# --------------------------------------------------------------------------- registry

ToolName = Literal[
    "get_hotel_rules",
    "get_room_types",
    "get_extras",
    "search_hotel_docs",
    "check_availability",
    "get_price_quote",
    "find_booking",
    "propose_booking",
    "propose_change",
    "propose_extend",
    "propose_cancel",
    "create_booking",
    "change_booking",
    "extend_booking",
    "cancel_booking",
    "create_alert",
    "occupancy",
    "bookings",
    "revenue",
    "open_alerts",
    "conversation_outcomes",
    "extras_sales",
]

# SPEC §5.9 "as check + price" (propose_booking re-runs both checks).
_CHECK_ERRORS: frozenset[ErrorCode] = frozenset(
    {
        "past_date",
        "min_stay",
        "too_far_ahead",
        "unknown_room_type",
        "party_too_large",
        "not_available",
    }
)
_PRICE_ERRORS: frozenset[ErrorCode] = frozenset({"unknown_room_type", "unknown_extra", "min_stay"})
_IDENTITY_ERRORS: frozenset[ErrorCode] = frozenset({"not_verified"})
_WRITE_ERRORS: frozenset[ErrorCode] = frozenset({"no_longer_available", "expired_action"})


@dataclass(frozen=True)
class ToolContract:
    """One row of SPEC §5.9."""

    name: ToolName
    used_by: frozenset[str]
    kind: Literal["read", "write"]
    llm_callable: bool  # False: only code (the execute / handoff nodes) may call it
    input: type[BaseModel]
    output: Any  # a model, or list[Model] for the list tools
    errors: frozenset[ErrorCode]  # tool-specific; COMMON_ERRORS are always possible too
    idempotent: str
    rules: tuple[str, ...]
    impl: str | None  # "module:function", or None while the tool is not built yet
    creates_pending_action: bool = False

    @property
    def all_errors(self) -> frozenset[ErrorCode]:
        return self.errors | COMMON_ERRORS

    def output_adapter(self) -> TypeAdapter[Any]:
        return TypeAdapter(self.output)

    def function(self) -> Callable[..., Any]:
        if self.impl is None:
            raise NotImplementedError(f"{self.name} is not built yet")
        module, attr = self.impl.split(":")
        fn: Callable[..., Any] = getattr(importlib.import_module(module), attr)
        return fn


_BK = "hotelflow.tools.booking"
_C = frozenset({"concierge"})
_R = frozenset({"reservation"})
_CR = frozenset({"concierge", "reservation"})
_EXEC = frozenset({"execute"})
_M = frozenset({"manager"})
_AN = "hotelflow.tools.analytics"

TOOL_CONTRACTS: dict[str, ToolContract] = {
    c.name: c
    for c in [
        ToolContract(
            name="get_hotel_rules",
            used_by=_CR,
            kind="read",
            llm_callable=True,
            input=NoArgs,
            output=HotelRulesInfo,
            errors=frozenset(),
            idempotent="yes",
            rules=("BR-02", "BR-32", "BR-51"),
            impl=f"{_BK}:get_hotel_rules",
        ),
        ToolContract(
            name="get_room_types",
            used_by=_CR,
            kind="read",
            llm_callable=True,
            input=NoArgs,
            output=list[RoomTypeInfo],
            errors=frozenset(),
            idempotent="yes",
            rules=("BR-03", "BR-60"),
            impl=f"{_BK}:get_room_types",
        ),
        ToolContract(
            name="get_extras",
            used_by=_CR,
            kind="read",
            llm_callable=True,
            input=NoArgs,
            output=list[ExtraInfo],
            errors=frozenset(),
            idempotent="yes",
            rules=("BR-70", "BR-71"),
            impl=f"{_BK}:get_extras",
        ),
        # Built in tools/rag.py (Day 2), which moves to these models once Day 3A is merged.
        ToolContract(
            name="search_hotel_docs",
            used_by=_C,
            kind="read",
            llm_callable=True,
            input=SearchHotelDocsArgs,
            output=SearchResult,
            errors=frozenset(),
            idempotent="yes",
            rules=("§7", "AC-04"),
            impl=None,
        ),
        ToolContract(
            name="check_availability",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=CheckAvailabilityArgs,
            output=Availability,
            errors=_CHECK_ERRORS,
            idempotent="yes",
            rules=("BR-11", "BR-14", "BR-15", "BR-33"),
            impl=f"{_BK}:check_availability",
        ),
        ToolContract(
            name="get_price_quote",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=PriceQuoteArgs,
            output=PriceQuote,
            errors=_PRICE_ERRORS,
            idempotent="yes",
            rules=("BR-13", "BR-73"),
            impl=f"{_BK}:get_price_quote",
        ),
        ToolContract(
            name="find_booking",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=FindBookingArgs,
            output=BookingSummary,
            errors=_IDENTITY_ERRORS,
            idempotent="yes",
            rules=("BR-21", "BR-22"),
            impl=f"{_BK}:find_booking",
        ),
        # propose_* (tools/proposals.py) run booking.quote_* and build the pending action.
        ToolContract(
            name="propose_booking",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=ProposeBookingArgs,
            output=PendingAction,
            errors=frozenset(_CHECK_ERRORS | _PRICE_ERRORS | {"invalid_phone"}),
            idempotent="yes",
            rules=("BR-16", "BR-20"),
            impl="hotelflow.tools.proposals:propose_booking",
            creates_pending_action=True,
        ),
        ToolContract(
            name="propose_change",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=ProposeChangeArgs,
            output=PendingAction,
            errors=frozenset(
                _IDENTITY_ERRORS
                | _CHECK_ERRORS
                | {"after_cutoff", "invalid_status", "unknown_extra"}
            ),
            idempotent="yes",
            rules=("BR-30", "BR-72"),
            impl="hotelflow.tools.proposals:propose_change",
            creates_pending_action=True,
        ),
        ToolContract(
            name="propose_extend",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=ProposeExtendArgs,
            output=PendingAction,
            errors=frozenset(
                _IDENTITY_ERRORS | {"not_available", "min_stay", "too_far_ahead", "invalid_status"}
            ),
            idempotent="yes",
            rules=("BR-31",),
            impl="hotelflow.tools.proposals:propose_extend",
            creates_pending_action=True,
        ),
        ToolContract(
            name="propose_cancel",
            used_by=_R,
            kind="read",
            llm_callable=True,
            input=ProposeCancelArgs,
            output=PendingAction,
            errors=frozenset(_IDENTITY_ERRORS | {"after_cutoff", "invalid_status"}),
            idempotent="yes",
            rules=("BR-32",),
            impl="hotelflow.tools.proposals:propose_cancel",
            creates_pending_action=True,
        ),
        # Write tools: only the execute node calls them, with the stored pending-action args.
        ToolContract(
            name="create_booking",
            used_by=_EXEC,
            kind="write",
            llm_callable=False,
            input=NewBookingArgs,
            output=BookingSummary,
            errors=frozenset(_WRITE_ERRORS | _CHECK_ERRORS | _PRICE_ERRORS),
            idempotent="yes (key)",
            rules=("BR-12", "BR-20", "§5.8"),
            impl=f"{_BK}:create_booking",
        ),
        ToolContract(
            name="change_booking",
            used_by=_EXEC,
            kind="write",
            llm_callable=False,
            input=ChangeBookingArgs,
            output=BookingSummary,
            errors=frozenset(
                _WRITE_ERRORS
                | _IDENTITY_ERRORS
                | _CHECK_ERRORS
                | {"after_cutoff", "invalid_status", "unknown_extra"}
            ),
            idempotent="yes (key)",
            rules=("BR-12", "BR-20", "§5.8"),
            impl=f"{_BK}:change_booking",
        ),
        ToolContract(
            name="extend_booking",
            used_by=_EXEC,
            kind="write",
            llm_callable=False,
            input=ExtendBookingArgs,
            output=BookingSummary,
            errors=frozenset(
                _WRITE_ERRORS
                | _IDENTITY_ERRORS
                | {"not_available", "min_stay", "too_far_ahead", "invalid_status"}
            ),
            idempotent="yes (key)",
            rules=("BR-12", "BR-20", "§5.8"),
            impl=f"{_BK}:extend_booking",
        ),
        ToolContract(
            name="cancel_booking",
            used_by=_EXEC,
            kind="write",
            llm_callable=False,
            input=CancelBookingArgs,
            output=BookingSummary,
            errors=frozenset(_WRITE_ERRORS | _IDENTITY_ERRORS | {"after_cutoff", "invalid_status"}),
            idempotent="yes (key)",
            rules=("BR-12", "BR-20", "§5.8"),
            impl=f"{_BK}:cancel_booking",
        ),
        # Called by the handoff node (agents/handoff.py) with a reason decided by code.
        ToolContract(
            name="create_alert",
            used_by=frozenset({"handoff"}),
            kind="write",
            llm_callable=False,
            input=CreateAlertArgs,
            output=AlertCreated,
            errors=frozenset(),
            idempotent="yes (one open alert per conversation and reason)",
            rules=("BR-41",),
            impl="hotelflow.tools.alerts:create_alert",
        ),
        # Manager agent (SPEC §5.10): read-only, LLM-callable by the manager graph only (SEC-05).
        ToolContract(
            name="occupancy",
            used_by=_M,
            kind="read",
            llm_callable=True,
            input=OccupancyArgs,
            output=OccupancyReport,
            errors=frozenset(),
            idempotent="yes",
            rules=("SEC-05", "§5.10"),
            impl=f"{_AN}:occupancy",
        ),
        ToolContract(
            name="bookings",
            used_by=_M,
            kind="read",
            llm_callable=True,
            input=BookingsArgs,
            output=BookingList,
            errors=frozenset({"unknown_room_type"}),
            idempotent="yes",
            rules=("SEC-05", "SEC-08", "§5.10"),
            impl=f"{_AN}:bookings",
        ),
        ToolContract(
            name="revenue",
            used_by=_M,
            kind="read",
            llm_callable=True,
            input=DateRangeArgs,
            output=RevenueReport,
            errors=frozenset(),
            idempotent="yes",
            rules=("SEC-05", "§5.10"),
            impl=f"{_AN}:revenue",
        ),
        ToolContract(
            name="open_alerts",
            used_by=_M,
            kind="read",
            llm_callable=True,
            input=NoArgs,
            output=AlertList,
            errors=frozenset(),
            idempotent="yes",
            rules=("SEC-05", "BR-41", "§5.10"),
            impl=f"{_AN}:open_alerts",
        ),
        ToolContract(
            name="conversation_outcomes",
            used_by=_M,
            kind="read",
            llm_callable=True,
            input=DateRangeArgs,
            output=OutcomeReport,
            errors=frozenset(),
            idempotent="yes",
            rules=("SEC-05", "BR-42", "§5.10"),
            impl=f"{_AN}:conversation_outcomes",
        ),
        ToolContract(
            name="extras_sales",
            used_by=_M,
            kind="read",
            llm_callable=True,
            input=DateRangeArgs,
            output=ExtrasSalesReport,
            errors=frozenset(),
            idempotent="yes",
            rules=("SEC-05", "BR-70", "§5.10"),
            impl=f"{_AN}:extras_sales",
        ),
    ]
}


def llm_visible_schema(name: str) -> dict[str, Any]:
    """The JSON schema a model would see for this tool's input (SEC-02 tests inspect it)."""
    return TOOL_CONTRACTS[name].input.model_json_schema()


# --------------------------------------------------------------------------- runner


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err.get("loc", ())) or "arguments"
    return f"{where}: {err['msg']}"


def invoke(name: str, ctx: ToolContext, raw_args: dict[str, Any] | None, **deps: Any) -> Any:
    """Run one built tool under its contract.

    Validates ``raw_args`` with the input model (``invalid_request`` on failure, including any
    attempt to pass ``hotel_id``/``role``), calls the tool with ``ctx`` from code, and turns an
    unexpected exception into ``internal_error``. A result whose type or error code is outside
    the contract is also ``internal_error``: the workflow never sees an undeclared shape.
    ``deps`` (``engine``, ``now``) are passed through by code.
    """
    contract = TOOL_CONTRACTS.get(name)
    if contract is None or contract.impl is None:
        return ToolError(code="invalid_request", message="No such tool.")
    with tracing.observe(f"tool.{name}", "tool", input=raw_args) as obs:
        try:
            args = contract.input.model_validate(raw_args or {})
        except ValidationError as exc:
            result: Any = ToolError(code="invalid_request", message=_first_error(exc))
        except rules.BookingRuleError as exc:  # e.g. phone normalisation inside a validator
            result = ToolError(code=exc.code, message=exc.message)  # type: ignore[arg-type]
        else:
            fn = contract.function()
            try:
                result = fn(ctx, **deps) if contract.input is NoArgs else fn(ctx, args, **deps)
            except Exception:  # noqa: BLE001 - no raw exception reaches the LLM (SPEC §5.9)
                result = ToolError(code="internal_error", message="Something went wrong.")
        result = _within_contract(contract, result)
        obs.update(
            output=_dump(result), level="WARNING" if isinstance(result, ToolError) else "DEFAULT"
        )
    return result


def _within_contract(contract: ToolContract, result: Any) -> Any:
    if isinstance(result, ToolError):
        if result.code in contract.all_errors:
            return result
        return ToolError(code="internal_error", message="Something went wrong.")
    try:
        contract.output_adapter().validate_python(result, from_attributes=True)
    except ValidationError:
        return ToolError(code="internal_error", message="Something went wrong.")
    return result


def _dump(result: Any) -> Any:
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    if isinstance(result, list):
        return [r.model_dump(mode="json") if isinstance(r, BaseModel) else r for r in result]
    return result
