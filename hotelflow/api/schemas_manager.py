"""Request and response bodies of the staff routes (SPEC §8, §11.1), named as in
``web/src/api/types.ts``. Phones are always masked here (SEC-08); no body carries ``hotel_id``
(SEC-01). Money is a decimal string, dates are hotel-local ``YYYY-MM-DD``.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from hotelflow.api.schemas import Money, QuoteExtra, _In

BookingStatus = Literal["confirmed", "checked_in", "completed", "cancelled", "no_show"]
ExtraUnit = Literal["per_stay", "per_night", "per_guest_per_night"]
Outcome = Literal["booked", "changed", "cancelled", "info", "handed_off"]
AlertStatus = Literal["open", "taken", "resolved"]


def _hhmm(v: object) -> object:
    return v.strftime("%H:%M") if isinstance(v, time) else v


# ---------------------------------------------------------------- settings


class HotelSettings(BaseModel):
    name: str
    slug: str
    timezone: str
    checkin_time: str
    checkout_time: str
    cancel_cutoff_h: int
    max_advance_days: int
    listed: bool

    _t = field_validator("checkin_time", "checkout_time", mode="before")(_hhmm)


class SettingsUpdate(_In):
    name: str = Field(min_length=2, max_length=120)
    checkin_time: time  # "HH:MM" (BR-02)
    checkout_time: time
    cancel_cutoff_h: int = Field(ge=0, le=720)  # BR-32
    max_advance_days: int = Field(ge=1, le=730)  # BR-15
    listed: bool

    @model_validator(mode="after")
    def _checkout_first(self) -> SettingsUpdate:
        # The gap is the cleaning window (BR-02); the DB checks the same.
        if self.checkout_time > self.checkin_time:
            raise ValueError("checkout time must not be after check-in time")
        return self


# ---------------------------------------------------------------- inventory


class RoomTypeInput(_In):
    name: str = Field(min_length=1, max_length=100)
    capacity_adults: int = Field(ge=1, le=20)
    capacity_children: int = Field(ge=0, le=20)
    description: str = Field(default="", max_length=2000)
    nightly_price: Decimal = Field(ge=0, le=Decimal("9999999.99"), decimal_places=2)


class RoomTypeOut(BaseModel):
    id: uuid.UUID
    name: str
    capacity_adults: int
    capacity_children: int
    description: str
    nightly_price: Money
    image_url: str | None
    room_count: int


RoomStatus = Literal["ready", "out_of_service"]


class RoomInput(_In):
    room_type_id: uuid.UUID
    number: str = Field(min_length=1, max_length=20)
    floor: int = Field(ge=-5, le=200)
    status: RoomStatus = "ready"


class RoomOut(BaseModel):
    id: uuid.UUID
    room_type_id: uuid.UUID
    number: str
    floor: int
    status: str


class ExtraInput(_In):
    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    price: Decimal = Field(ge=0, le=Decimal("9999999.99"), decimal_places=2)
    unit: ExtraUnit
    active: bool = True


class ExtraOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str
    price: Money
    unit: str
    active: bool


# ---------------------------------------------------------------- room grid, bookings


GridState = Literal["free", "booked", "out_of_service"]


class RoomGridTile(BaseModel):
    room_id: uuid.UUID
    number: str
    floor: int
    room_type_id: uuid.UUID
    room_type: str
    state: GridState
    booking_id: uuid.UUID | None
    guest_name: str | None


class RoomGrid(BaseModel):
    date: date
    rooms: list[RoomGridTile]


class BookingOut(BaseModel):
    id: uuid.UUID
    reference: str
    room_id: uuid.UUID
    room_number: str
    room_type: str
    guest_name: str
    phone_masked: str  # SEC-08
    email: str | None
    check_in: date
    check_out: date
    adults: int
    children: int
    status: str
    extras: list[QuoteExtra]
    price_total: Money
    payment_status: str
    channel: str
    extends_booking_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    created_at: datetime


# ---------------------------------------------------------------- conversations, alerts


class ToolCallView(BaseModel):
    tool: str
    ok: bool
    summary: str  # one line built by code from the tool log (BR-43)
    created_at: datetime


class TranscriptMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime


class ConversationSummary(BaseModel):
    id: uuid.UUID
    channel: str
    status: str
    started_at: datetime
    last_message_at: datetime
    guest_phone_masked: str | None
    summary: str | None
    outcome: str | None


class ConversationDetail(ConversationSummary):
    actions: list[ToolCallView]
    transcript: list[TranscriptMessage]


class AlertOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID | None
    reason: str
    summary: str
    status: str
    created_at: datetime
    # The number the guest left for the call back (BR-41). Shown in full: the manager has to call
    # it, and only the signed-in manager of this hotel gets alerts (owner, 16 Dec QA).
    callback_phone: str | None = None


class AlertUpdate(_In):
    status: AlertStatus


# ---------------------------------------------------------------- dashboard


class Occupancy(BaseModel):
    booked: int
    available: int
    out_of_service: int


class TodayNumbers(BaseModel):
    chat_bookings: int
    cancellations: int
    handoffs: int
    pending_requests: int | None = None  # P2 service requests


class DashboardData(BaseModel):
    date: date
    arrivals: list[BookingOut]
    departures: list[BookingOut]
    occupancy: Occupancy
    open_alerts: list[AlertOut]
    today: TodayNumbers
    recent_conversations: list[ConversationSummary]
    missing_info_count: int


# ---------------------------------------------------------------- documents


class DocumentOut(BaseModel):
    id: uuid.UUID
    filename: str
    kind: str
    version: int
    status: str
    error: str | None
    page_count: int | None
    uploaded_at: datetime


class UploadResult(BaseModel):
    document: DocumentOut
    duplicate: bool


class CoverageItem(BaseModel):
    question_key: str
    question: str
    status: str
    manager_answer: str | None
    checked_at: datetime


class CoverageAnswer(_In):
    question_key: str = Field(min_length=1, max_length=40)
    answer: str = Field(max_length=1000)


class CoverageAnswers(_In):
    answers: list[CoverageAnswer] = Field(max_length=20)


# ---------------------------------------------------------------- manager agent


class ChatTurn(_In):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ManagerChatRequest(_In):
    message: str = Field(min_length=1, max_length=2000)
    # Earlier turns, kept by the portal (the manager agent has no checkpointer).
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class ManagerChatResponse(BaseModel):
    reply: str


# ---------------------------------------------------------------- housekeeping (read-only)


class HousekeepingRoom(BaseModel):
    room_id: uuid.UUID
    number: str
    floor: int
    room_type: str
    state: GridState  # tonight; no guest names for housekeeping


class HousekeepingMove(BaseModel):
    room_number: str
    room_type: str
    status: str
    adults: int
    children: int


class HousekeepingToday(BaseModel):
    date: date
    checkout_time: str
    checkin_time: str
    rooms: list[HousekeepingRoom]
    departures: list[HousekeepingMove]
    arrivals: list[HousekeepingMove]
