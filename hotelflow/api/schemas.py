"""Request and response bodies of the public, auth and chat routes (SPEC §8, §8.1).

Field names match ``web/src/api/types.ts`` and the tool contracts (``tools/contracts.py``):
money is a decimal string in INR, dates are ``YYYY-MM-DD`` in hotel time, timestamps ISO-8601
UTC. No request model has a ``hotel_id`` field (SEC-01): a test checks every schema.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

from hotelflow.api.deps import SLUG_PATTERN
from hotelflow.api.security import MIN_PASSWORD_LENGTH

# numeric(10,2) → "3500.00" (never a float, CLAUDE.md §5.8)
Money = Annotated[Decimal, PlainSerializer(lambda d: f"{d:.2f}", return_type=str)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- public


class HotelListItem(BaseModel):
    slug: str
    name: str
    # Not in the SPEC §6 schema yet: empty strings, the homepage hides them.
    city_or_type: str = ""
    tagline: str = ""


class RoomTypePublic(BaseModel):
    id: uuid.UUID
    name: str
    capacity_adults: int
    capacity_children: int
    description: str
    nightly_price: Money
    image_url: str | None


class HotelPublic(BaseModel):
    slug: str
    name: str
    tagline: str = ""
    timezone: str
    checkin_time: str  # "HH:MM"
    checkout_time: str
    room_types: list[RoomTypePublic]


# ---------------------------------------------------------------- auth

# Same simple shape check as the booking contract's email (no extra dependency); stored lowercase.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
Email = Annotated[str, Field(min_length=3, max_length=254, pattern=EMAIL_PATTERN)]


class LoginRequest(_In):
    email: Email
    password: str = Field(min_length=1, max_length=200)

    @field_validator("email", mode="before")
    @classmethod
    def _lower(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class SignupRequest(_In):
    email: Email
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)
    hotel_name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=1, max_length=50, pattern=SLUG_PATTERN)
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("slug", "email", mode="before")
    @classmethod
    def _lower(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class AuthSession(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (the OAuth2 word, not a secret)
    hotel_slug: str
    role: Literal["manager", "housekeeping"]
    email: str


# ---------------------------------------------------------------- chat (§8.1)


class ChatRequest(_In):
    conversation_id: uuid.UUID | None = None
    # Fresh per message; the same id twice returns the same reply (§5.8, AC-15).
    client_message_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")
    message: str = Field(min_length=1, max_length=4000)


class QuoteExtra(BaseModel):
    key: str
    name: str
    unit: Literal["per_stay", "per_night", "per_guest_per_night"]
    count: int
    nights: int
    quantity: int
    unit_price: Money
    total_price: Money


class QuoteView(BaseModel):
    room_type: str
    nights: int
    nightly_price: Money | None  # None on a change/extension quote (not priced per night)
    room_total: Money
    extras: list[QuoteExtra]
    extras_total: Money
    price_total: Money
    previous_price_total: Money | None = None  # change: the booking's total before (owner 14 Dec)
    currency: Literal["INR"] = "INR"


PendingType = Literal["create", "change", "extend", "cancel"]


class PendingActionView(BaseModel):
    type: PendingType
    reference: str | None
    guest_name: str | None
    room_type: str | None
    check_in: date
    check_out: date
    adults: int | None
    children: int | None
    quote: QuoteView | None  # None for cancel
    expires_at: datetime


class BookingConfirmation(BaseModel):
    action: PendingType
    reference: str
    status: str
    guest_name: str
    room_type: str
    check_in: date
    check_out: date
    checkin_time: str
    checkout_time: str
    adults: int
    children: int
    nights: int
    room_total: Money
    extras: list[QuoteExtra]
    extras_total: Money
    price_total: Money  # stored bookings.price_total = room + extras (AC-16)
    payment_status: str


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID | None
    reply: str
    quick_replies: list[str] = Field(default_factory=list)
    suggested_room_type_ids: list[uuid.UUID] = Field(default_factory=list)
    pending_action: PendingActionView | None = None
    booking: BookingConfirmation | None = None
    handoff: bool = False
