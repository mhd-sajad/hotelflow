"""Housekeeping read-only staff view (owner decision 15 Dec; SPEC v2.3 §2, §8).

``GET /api/{hotel}/housekeeping/today``: tonight's room states and today's departures and
arrivals by room number, for any staff role (manager or housekeeping). Read-only, no guest names
or phones (staff need rooms, not identities; SEC-08). The P2 board (cleaning tasks, room states
``needs_cleaning``/``cleaning``) is still after P1.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from sqlalchemy import and_, select

from hotelflow.api import views
from hotelflow.api.deps import AnyStaffDep, EngineDep
from hotelflow.api.schemas_manager import HousekeepingMove, HousekeepingRoom, HousekeepingToday
from hotelflow.db.models import Booking, Room, RoomType
from hotelflow.db.session import tenant_session

router = APIRouter(prefix="/api/{hotel}/housekeeping", tags=["housekeeping"])


@router.get("/today", response_model=HousekeepingToday)
def today(staff: AnyStaffDep, engine: EngineDep) -> HousekeepingToday:
    hid = staff.hotel_id
    with tenant_session(hid, engine) as s:
        hotel = views.load_hotel(s, hid)
        hr = views.hotel_rules(hotel)
        day = views.hotel_today(hotel)
        start, end = views.day_bounds(day, hr)
        grid = views.room_grid(s, hotel, day)

        def moves(*where: Any) -> list[HousekeepingMove]:
            rows = s.execute(
                select(Booking, Room.number, RoomType.name)
                .join(Room, and_(Room.id == Booking.room_id, Room.hotel_id == hid))
                .join(RoomType, and_(RoomType.id == Room.room_type_id, RoomType.hotel_id == hid))
                .where(Booking.hotel_id == hid, *where)
                .order_by(Room.number)
            ).all()
            return [
                HousekeepingMove(
                    room_number=number,
                    room_type=rt,
                    status=b.status,
                    adults=b.adults,
                    children=b.children,
                )
                for b, number, rt in rows
            ]

        active = Booking.status.in_(("confirmed", "checked_in"))
        return HousekeepingToday(
            date=day,
            checkout_time=hotel.checkout_time.strftime("%H:%M"),
            checkin_time=hotel.checkin_time.strftime("%H:%M"),
            rooms=[
                HousekeepingRoom(
                    room_id=t.room_id,
                    number=t.number,
                    floor=t.floor,
                    room_type=t.room_type,
                    state=t.state,
                )
                for t in grid
            ],
            departures=moves(
                Booking.status.in_(("confirmed", "checked_in", "completed")),
                Booking.end_at >= start,
                Booking.end_at < end,
            ),
            arrivals=moves(active, Booking.start_at >= start, Booking.start_at < end),
        )
