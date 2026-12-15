"""Public read routes (SPEC §8): the homepage list and a hotel's guest-page data.

``GET /api/hotels`` uses the ``hotelflow_listed_hotels`` lookup (SEC-04: slug and name of
listed hotels only). ``GET /api/{hotel}/public`` resolves the slug (SEC-01) and reads that one
hotel's room types inside its tenant session (RLS).
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select, text

from hotelflow.api.deps import EngineDep, GuestHotel
from hotelflow.api.schemas import HotelListItem, HotelPublic, RoomTypePublic
from hotelflow.db.models import Hotel, RoomType
from hotelflow.db.session import tenant_session

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/hotels", response_model=list[HotelListItem])
def list_hotels(engine: EngineDep) -> list[HotelListItem]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT slug, name FROM hotelflow_listed_hotels()")).all()
    return [HotelListItem(slug=r.slug, name=r.name) for r in rows]


@router.get("/{hotel}/public", response_model=HotelPublic)
def hotel_public(hotel: GuestHotel, engine: EngineDep) -> HotelPublic:
    with tenant_session(hotel.id, engine) as s:
        h = s.scalars(select(Hotel).where(Hotel.id == hotel.id)).one()
        types = s.scalars(
            select(RoomType)
            .where(RoomType.hotel_id == hotel.id)
            .order_by(RoomType.nightly_price, RoomType.name)
        ).all()
        return HotelPublic(
            slug=h.slug,
            name=h.name,
            timezone=h.timezone,
            checkin_time=h.checkin_time.strftime("%H:%M"),
            checkout_time=h.checkout_time.strftime("%H:%M"),
            room_types=[
                RoomTypePublic(
                    id=rt.id,
                    name=rt.name,
                    capacity_adults=rt.capacity_adults,
                    capacity_children=rt.capacity_children,
                    description=rt.description,
                    nightly_price=rt.nightly_price,
                    image_url=rt.image_url,
                )
                for rt in types
            ],
        )
