"""Throw-away copies of a demo hotel, for evals and notebooks (never for the app).

A scratch hotel has the demo hotel's room types, prices, extras and times, a random id and
slug, and is not listed. It is created and deleted with the owner role (like the seed), and used
with the app role, so RLS applies to everything the agents do in it. Deleting it also removes
the LangGraph checkpoints of its conversations, which are keyed by conversation id (``thread_id``)
and so are not reached by the hotel's cascade.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Engine, delete, select, text

from hotelflow.db.models import Conversation, Extra, Hotel, Room, RoomType
from hotelflow.db.seed import HOTELS, HotelSeed
from hotelflow.db.session import tenant_session

CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
SCRATCH_PREFIXES = ("scratch-", "eval-", "nb-")


def demo_spec(slug: str = "sunrise-inn") -> HotelSeed:
    return next(h for h in HOTELS if h.slug == slug)


def create_scratch_hotel(
    owner: Engine,
    spec: HotelSeed | None = None,
    *,
    rooms: dict[str, int] | None = None,
    max_advance_days: int | None = None,
    prefix: str = "scratch",
) -> uuid.UUID:
    """Copy ``spec`` (default Sunrise Inn) into a new hotel and return its id.

    ``rooms`` = {room type: number of rooms} keeps only that many rooms of each listed type and
    none of the others (to make a hotel full quickly); ``None`` keeps every room.
    """
    if f"{prefix}-" not in SCRATCH_PREFIXES:
        raise ValueError(f"prefix must be one of {SCRATCH_PREFIXES}")
    spec = spec or demo_spec()
    hotel_id = uuid.uuid4()
    with tenant_session(hotel_id, owner, allow_owner=True) as s:
        s.add(
            Hotel(
                id=hotel_id,
                slug=f"{prefix}-{hotel_id.hex[:12]}",
                name=spec.name,
                timezone=spec.timezone,
                checkin_time=spec.checkin_time,
                checkout_time=spec.checkout_time,
                cancel_cutoff_h=spec.cancel_cutoff_h,
                max_advance_days=max_advance_days or spec.max_advance_days,
                listed=False,
            )
        )
        s.flush()
        for rt_spec in spec.room_types:
            keep = len(rt_spec.rooms) if rooms is None else rooms.get(rt_spec.name, 0)
            rt = RoomType(
                hotel_id=hotel_id,
                name=rt_spec.name,
                capacity_adults=rt_spec.capacity_adults,
                capacity_children=rt_spec.capacity_children,
                nightly_price=rt_spec.nightly_price,
                description=rt_spec.description,
            )
            s.add(rt)
            s.flush()
            s.add_all(
                Room(hotel_id=hotel_id, room_type_id=rt.id, number=number, floor=floor)
                for number, floor in rt_spec.rooms[:keep]
            )
        s.add_all(
            Extra(
                hotel_id=hotel_id,
                key=x.key,
                name=x.name,
                price=x.price,
                unit=x.unit,
                description=x.description,
                active=x.active,
            )
            for x in spec.extras
        )
    return hotel_id


def drop_scratch_hotel(owner: Engine, hotel_id: uuid.UUID) -> None:
    """Delete a scratch hotel, everything under it, and its conversations' checkpoints."""
    with tenant_session(hotel_id, owner, allow_owner=True) as s:
        hotel = s.get(Hotel, hotel_id)
        if hotel is None:
            return
        if not hotel.slug.startswith(SCRATCH_PREFIXES):
            raise ValueError("not a scratch hotel")  # never delete a demo or real hotel
        conv_ids = [
            str(c)
            for c in s.scalars(select(Conversation.id).where(Conversation.hotel_id == hotel_id))
        ]
        for table in CHECKPOINT_TABLES:
            s.execute(
                text(f"DELETE FROM {table} WHERE thread_id = ANY(:ids)"),  # noqa: S608 - fixed names
                {"ids": conv_ids},
            )
        s.execute(delete(Hotel).where(Hotel.id == hotel_id))
