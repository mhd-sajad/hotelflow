"""SQLAlchemy 2 models for the P1 tables (SPEC §6).

The migrations in ``migrations/versions/`` (0001 P1 schema, 0002 extras, 0003 document
versions, 0004 sessions and idempotency) are the source of truth for constraints, RLS policies
and grants; these models mirror the columns for queries.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, Text, Time, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 384


class Base(DeclarativeBase):
    pass


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )


def _hotel_id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("hotels.id"), nullable=False)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Hotel(Base):
    __tablename__ = "hotels"

    id: Mapped[uuid.UUID] = _id()
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text, server_default="Asia/Kolkata")
    checkin_time: Mapped[time] = mapped_column(Time, server_default="12:00")
    checkout_time: Mapped[time] = mapped_column(Time, server_default="11:00")
    max_advance_days: Mapped[int] = mapped_column(Integer, server_default="90")
    cancel_cutoff_h: Mapped[int] = mapped_column(Integer, server_default="24")
    listed: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = _created()


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class RoomType(Base):
    __tablename__ = "room_types"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    name: Mapped[str] = mapped_column(Text)
    capacity_adults: Mapped[int] = mapped_column(Integer)
    capacity_children: Mapped[int] = mapped_column(Integer, server_default="0")
    description: Mapped[str] = mapped_column(Text, server_default="")
    nightly_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    image_url: Mapped[str | None] = mapped_column(Text)


class Extra(Base):
    """A bookable extra (BR-70). Price and availability come only from here (BR-71)."""

    __tablename__ = "extras"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    key: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(Text)  # per_stay | per_night | per_guest_per_night
    active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    created_at: Mapped[datetime] = _created()


class Room(Base):
    __tablename__ = "rooms"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    room_type_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("room_types.id"))
    number: Mapped[str] = mapped_column(Text)
    floor: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(Text, server_default="ready")


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    channel: Mapped[str] = mapped_column(Text, server_default="chat")
    status: Mapped[str] = mapped_column(Text, server_default="active")  # active | ended (§5.7)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A message to an ended conversation starts a new one linked to it (SPEC §5.7).
    previous_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id")
    )
    guest_phone: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    langfuse_trace_id: Mapped[str | None] = mapped_column(Text)


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    reference: Mapped[str] = mapped_column(Text)
    room_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("rooms.id"))
    guest_name: Mapped[str] = mapped_column(Text)
    phone: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    adults: Mapped[int] = mapped_column(Integer)
    children: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(Text, server_default="confirmed")
    price_total: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    payment_status: Mapped[str] = mapped_column(Text, server_default="pay_at_hotel")
    # Unique per hotel: a repeated create with the same key returns this booking (SPEC §5.8).
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    extends_booking_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bookings.id")
    )
    channel: Mapped[str] = mapped_column(Text, server_default="chat")
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id")
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BookingExtra(Base):
    """An extra on a booking, priced at quote time (BR-73): total = unit_price x quantity."""

    __tablename__ = "booking_extras"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    booking_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("bookings.id"))
    extra_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("extras.id"))
    quantity: Mapped[int] = mapped_column(Integer)  # billed units (booking_rules.extra_units)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    total_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    filename: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    # uploaded → processing → ready | failed; ready → superseded when a newer version goes live
    status: Mapped[str] = mapped_column(Text, server_default="uploaded")
    content_hash: Mapped[str | None] = mapped_column(Text)  # sha256 hex of the uploaded bytes
    error: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DocChunk(Base):
    __tablename__ = "doc_chunks"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("documents.id"))
    document_version: Mapped[int] = mapped_column(Integer, server_default="1")
    section_number: Mapped[str | None] = mapped_column(Text)
    section_title: Mapped[str] = mapped_column(Text, server_default="")
    page: Mapped[int] = mapped_column(Integer, server_default="1")
    topic_tags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    language: Mapped[str] = mapped_column(Text, server_default="en")
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM))
    chunk_index: Mapped[int] = mapped_column(Integer)


class CoverageCheck(Base):
    __tablename__ = "coverage_checks"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    question_key: Mapped[str] = mapped_column(Text)
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    manager_answer: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id")
    )
    # Unique per conversation: the same chat message twice is processed once (SPEC §5.8).
    client_message_id: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class ToolCall(Base):
    __tablename__ = "tool_calls"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id")
    )
    tool: Mapped[str] = mapped_column(Text)
    args_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    ok: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created()


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id")
    )
    reason: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text, server_default="open")
    created_at: Mapped[datetime] = _created()


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = _id()
    hotel_id: Mapped[uuid.UUID] = _hotel_id()
    actor: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[datetime] = _created()
