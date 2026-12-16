"""Manager portal routes (SPEC §8, §11.1). Every route needs a manager JWT for the hotel in the
URL (``api/deps.py``: the hotel id comes from the token, SEC-01) and runs inside that hotel's
tenant session (RLS, SEC-04). Phones are masked in every list (SEC-08). Every change a manager
makes is written to ``audit_log`` with actor ``manager`` (SEC-09 covers agent writes; the
portal follows the same rule).

Prices, rooms and extras change only here, through forms, never through the manager agent
(SPEC §5.10, SEC-05).
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, File, Query, UploadFile
from psycopg import errors as pg_errors
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hotelflow.api import media, views
from hotelflow.api.deps import EngineDep, ManagerDep
from hotelflow.api.errors import ApiError
from hotelflow.api.media import save_room_photo
from hotelflow.api.schemas_manager import (
    AlertOut,
    AlertUpdate,
    BookingOut,
    BookingStatus,
    ConversationDetail,
    ConversationSummary,
    DashboardData,
    ExtraInput,
    ExtraOut,
    HotelSettings,
    ManagerChatRequest,
    ManagerChatResponse,
    Occupancy,
    RoomGrid,
    RoomInput,
    RoomOut,
    RoomTypeInput,
    RoomTypeOut,
    SettingsUpdate,
    TodayNumbers,
    TranscriptMessage,
)
from hotelflow.db.models import (
    Alert,
    AuditLog,
    Booking,
    Conversation,
    CoverageCheck,
    Extra,
    Message,
    Room,
    RoomType,
    ToolCall,
)
from hotelflow.db.session import tenant_session

router = APIRouter(prefix="/api/{hotel}", tags=["manager"])

MAX_GRID_DAYS_AHEAD = 730


def audit(
    s: Session,
    staff: Any,
    action: str,
    entity: str,
    entity_id: uuid.UUID | None,
    detail: dict[str, Any] | None = None,
) -> None:
    s.add(
        AuditLog(
            hotel_id=staff.hotel_id,
            actor="manager",
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail_json={"user_id": str(staff.claims.user_id), **(detail or {})},
        )
    )


def _unique_violation(exc: IntegrityError, code: str, message: str) -> ApiError:
    if isinstance(exc.orig, pg_errors.UniqueViolation):
        return ApiError(409, code, message)
    if isinstance(exc.orig, pg_errors.ForeignKeyViolation):
        return ApiError(422, "invalid_request", "That room type doesn't exist.")
    if isinstance(exc.orig, pg_errors.CheckViolation):
        return ApiError(422, "invalid_request", "Some values are not allowed.")
    raise exc


def _get(s: Session, model: Any, hotel_id: uuid.UUID, id_: uuid.UUID) -> Any:
    row = s.scalars(select(model).where(model.hotel_id == hotel_id, model.id == id_)).one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "Not found.")
    return row


# ---------------------------------------------------------------- settings (BR-02, BR-15, BR-32)


@router.get("/settings", response_model=HotelSettings)
def get_settings_(staff: ManagerDep, engine: EngineDep) -> HotelSettings:
    with tenant_session(staff.hotel_id, engine) as s:
        return HotelSettings.model_validate(
            views.load_hotel(s, staff.hotel_id), from_attributes=True
        )


@router.put("/settings", response_model=HotelSettings)
def put_settings(body: SettingsUpdate, staff: ManagerDep, engine: EngineDep) -> HotelSettings:
    with tenant_session(staff.hotel_id, engine) as s:
        hotel = views.load_hotel(s, staff.hotel_id)
        for k, v in body.model_dump().items():
            setattr(hotel, k, v)
        audit(s, staff, "update_settings", "hotel", hotel.id, body.model_dump(mode="json"))
        s.flush()
        return HotelSettings.model_validate(hotel, from_attributes=True)


# ---------------------------------------------------------------- room types (BR-03, BR-60)


@router.get("/room-types", response_model=list[RoomTypeOut])
def list_room_types(staff: ManagerDep, engine: EngineDep) -> list[RoomTypeOut]:
    with tenant_session(staff.hotel_id, engine) as s:
        types = s.scalars(
            select(RoomType).where(RoomType.hotel_id == staff.hotel_id).order_by(RoomType.name)
        ).all()
        return [views.room_type_out(s, staff.hotel_id, rt) for rt in types]


def _save_room_type(
    staff: Any, engine: Any, body: RoomTypeInput, id_: uuid.UUID | None
) -> RoomTypeOut:
    try:
        with tenant_session(staff.hotel_id, engine) as s:
            if id_ is None:
                rt = RoomType(hotel_id=staff.hotel_id, **body.model_dump())
                s.add(rt)
            else:
                rt = _get(s, RoomType, staff.hotel_id, id_)
                for k, v in body.model_dump().items():
                    setattr(rt, k, v)
            s.flush()
            audit(s, staff, "save_room_type", "room_type", rt.id, body.model_dump(mode="json"))
            return views.room_type_out(s, staff.hotel_id, rt)
    except IntegrityError as exc:
        raise _unique_violation(exc, "name_taken", "A room type with that name exists.") from exc


@router.post("/room-types", response_model=RoomTypeOut, status_code=201)
def create_room_type(body: RoomTypeInput, staff: ManagerDep, engine: EngineDep) -> RoomTypeOut:
    return _save_room_type(staff, engine, body, None)


@router.put("/room-types/{room_type_id}", response_model=RoomTypeOut)
def update_room_type(
    room_type_id: uuid.UUID, body: RoomTypeInput, staff: ManagerDep, engine: EngineDep
) -> RoomTypeOut:
    return _save_room_type(staff, engine, body, room_type_id)


@router.put(
    "/room-types/{room_type_id}/image",
    response_model=RoomTypeOut,
)
def upload_room_type_image(
    room_type_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    staff: ManagerDep,
    engine: EngineDep,
) -> RoomTypeOut:
    with tenant_session(staff.hotel_id, engine) as s:
        _get(s, RoomType, staff.hotel_id, room_type_id)  # 404 before storing anything
    url = save_room_photo(file.file.read(media.MAX_BYTES + 1))
    with tenant_session(staff.hotel_id, engine) as s:
        rt = _get(s, RoomType, staff.hotel_id, room_type_id)
        rt.image_url = url
        audit(s, staff, "set_room_type_image", "room_type", rt.id, {"image_url": url})
        s.flush()
        return views.room_type_out(s, staff.hotel_id, rt)


# ---------------------------------------------------------------- rooms


@router.get("/rooms", response_model=list[RoomOut])
def list_rooms(staff: ManagerDep, engine: EngineDep) -> list[RoomOut]:
    with tenant_session(staff.hotel_id, engine) as s:
        rooms = s.scalars(
            select(Room).where(Room.hotel_id == staff.hotel_id).order_by(Room.floor, Room.number)
        ).all()
        return [views.room_out(r) for r in rooms]


def _save_room(staff: Any, engine: Any, body: RoomInput, id_: uuid.UUID | None) -> RoomOut:
    try:
        with tenant_session(staff.hotel_id, engine) as s:
            _get(s, RoomType, staff.hotel_id, body.room_type_id)  # must be this hotel's type
            if id_ is None:
                room = Room(hotel_id=staff.hotel_id, **body.model_dump())
                s.add(room)
            else:
                room = _get(s, Room, staff.hotel_id, id_)
                for k, v in body.model_dump().items():
                    setattr(room, k, v)
            s.flush()
            audit(s, staff, "save_room", "room", room.id, body.model_dump(mode="json"))
            return views.room_out(room)
    except IntegrityError as exc:
        raise _unique_violation(exc, "number_taken", "A room with that number exists.") from exc


@router.post("/rooms", response_model=RoomOut, status_code=201)
def create_room(body: RoomInput, staff: ManagerDep, engine: EngineDep) -> RoomOut:
    return _save_room(staff, engine, body, None)


@router.put("/rooms/{room_id}", response_model=RoomOut)
def update_room(
    room_id: uuid.UUID, body: RoomInput, staff: ManagerDep, engine: EngineDep
) -> RoomOut:
    return _save_room(staff, engine, body, room_id)


# ---------------------------------------------------------------- extras (BR-70, BR-71)


@router.get("/extras", response_model=list[ExtraOut])
def list_extras(staff: ManagerDep, engine: EngineDep) -> list[ExtraOut]:
    with tenant_session(staff.hotel_id, engine) as s:
        rows = s.scalars(
            select(Extra).where(Extra.hotel_id == staff.hotel_id).order_by(Extra.name)
        ).all()
        return [views.extra_out(x) for x in rows]


def _save_extra(staff: Any, engine: Any, body: ExtraInput, id_: uuid.UUID | None) -> ExtraOut:
    try:
        with tenant_session(staff.hotel_id, engine) as s:
            if id_ is None:
                x = Extra(hotel_id=staff.hotel_id, **body.model_dump())
                s.add(x)
            else:
                x = _get(s, Extra, staff.hotel_id, id_)
                for k, v in body.model_dump().items():
                    setattr(x, k, v)
            s.flush()
            audit(s, staff, "save_extra", "extra", x.id, body.model_dump(mode="json"))
            return views.extra_out(x)
    except IntegrityError as exc:
        raise _unique_violation(
            exc, "extra_taken", "An extra with that key or name exists."
        ) from exc


@router.post("/extras", response_model=ExtraOut, status_code=201)
def create_extra(body: ExtraInput, staff: ManagerDep, engine: EngineDep) -> ExtraOut:
    return _save_extra(staff, engine, body, None)


@router.put("/extras/{extra_id}", response_model=ExtraOut)
def update_extra(
    extra_id: uuid.UUID, body: ExtraInput, staff: ManagerDep, engine: EngineDep
) -> ExtraOut:
    return _save_extra(staff, engine, body, extra_id)


# ---------------------------------------------------------------- room grid (AC-13)


@router.get("/room-grid", response_model=RoomGrid)
def get_room_grid(
    staff: ManagerDep, engine: EngineDep, date_: Annotated[date | None, Query(alias="date")] = None
) -> RoomGrid:
    with tenant_session(staff.hotel_id, engine) as s:
        hotel = views.load_hotel(s, staff.hotel_id)
        day = date_ or views.hotel_today(hotel)
        if abs((day - views.hotel_today(hotel)).days) > MAX_GRID_DAYS_AHEAD:
            raise ApiError(422, "invalid_request", "Pick a date within two years.")
        return RoomGrid(date=day, rooms=views.room_grid(s, hotel, day))


# ---------------------------------------------------------------- bookings


@router.get("/bookings", response_model=list[BookingOut])
def list_bookings(
    staff: ManagerDep,
    engine: EngineDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: BookingStatus | None = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> list[BookingOut]:
    with tenant_session(staff.hotel_id, engine) as s:
        hotel = views.load_hotel(s, staff.hotel_id)
        hr = views.hotel_rules(hotel)
        stmt = select(Booking).where(Booking.hotel_id == staff.hotel_id)
        if q:
            like = f"%{q.strip().replace('%', '').replace('_', '')}%"
            stmt = stmt.where(or_(Booking.reference.ilike(like), Booking.guest_name.ilike(like)))
        if status:
            stmt = stmt.where(Booking.status == status)
        if from_:  # stays overlapping [from, to)
            stmt = stmt.where(Booking.end_at > views.day_bounds(from_, hr)[0])
        if to:
            stmt = stmt.where(Booking.start_at < views.day_bounds(to, hr)[0])
        rows = s.scalars(stmt.order_by(Booking.start_at.desc()).limit(500)).all()
        return views.bookings_out(s, hotel, rows)


# action → (allowed from, new status)
BOOKING_ACTIONS = {
    "check-in": ({"confirmed"}, "checked_in"),
    "check-out": ({"checked_in"}, "completed"),
    "cancel": ({"confirmed"}, "cancelled"),
}


@router.post("/bookings/{booking_id}/{action}", response_model=BookingOut)
def booking_action(
    booking_id: uuid.UUID, action: str, staff: ManagerDep, engine: EngineDep
) -> BookingOut:
    """Front-desk actions. A manager cancel is not bound by the guest cutoff (BR-32 limits the
    agent; after the cutoff the agent hands off to the manager, who decides)."""
    if action not in BOOKING_ACTIONS:
        raise ApiError(404, "not_found", "Not found.")
    allowed, new = BOOKING_ACTIONS[action]
    with tenant_session(staff.hotel_id, engine) as s:
        b = s.scalars(
            select(Booking)
            .where(Booking.hotel_id == staff.hotel_id, Booking.id == booking_id)
            .with_for_update()
        ).one_or_none()
        if b is None:
            raise ApiError(404, "not_found", "Not found.")
        if b.status not in allowed:
            raise ApiError(409, "invalid_status", f"This booking is {b.status.replace('_', ' ')}.")
        old, b.status = b.status, new
        # Same action names as the agent's writes (tools/booking.py), so counts include both.
        audit(
            s,
            staff,
            f"booking.{action.replace('-', '_')}",
            "booking",
            b.id,
            {"from": old, "to": new},
        )
        s.flush()
        return views.bookings_out(s, views.load_hotel(s, staff.hotel_id), [b])[0]


# ---------------------------------------------------------------- conversations (BR-42, BR-43)


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(staff: ManagerDep, engine: EngineDep) -> list[ConversationSummary]:
    with tenant_session(staff.hotel_id, engine) as s:
        rows = s.scalars(
            select(Conversation)
            .where(Conversation.hotel_id == staff.hotel_id)
            .order_by(Conversation.last_message_at.desc())
            .limit(200)
        ).all()
        return [views.conversation_summary(c) for c in rows]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID, staff: ManagerDep, engine: EngineDep
) -> ConversationDetail:
    with tenant_session(staff.hotel_id, engine) as s:
        c = _get(s, Conversation, staff.hotel_id, conversation_id)
        calls = s.scalars(
            select(ToolCall)
            .where(ToolCall.hotel_id == staff.hotel_id, ToolCall.conversation_id == c.id)
            .order_by(ToolCall.created_at)
        ).all()
        msgs = s.scalars(
            select(Message)
            .where(
                Message.hotel_id == staff.hotel_id,
                Message.conversation_id == c.id,
                Message.role.in_(("user", "assistant")),
            )
            .order_by(Message.created_at)
        ).all()
        return ConversationDetail(
            **views.conversation_summary(c).model_dump(),
            actions=[views.tool_call_view(t) for t in calls],
            transcript=[
                TranscriptMessage(role=m.role, content=m.content, created_at=m.created_at)  # type: ignore[arg-type]
                for m in msgs
            ],
        )


# ---------------------------------------------------------------- alerts (BR-41, AC-06)

ALERT_MOVES = {"open": {"taken", "resolved"}, "taken": {"resolved", "open"}, "resolved": set()}


@router.get("/alerts", response_model=list[AlertOut])
def list_alerts(staff: ManagerDep, engine: EngineDep) -> list[AlertOut]:
    with tenant_session(staff.hotel_id, engine) as s:
        rows = s.scalars(
            select(Alert)
            .where(Alert.hotel_id == staff.hotel_id)
            .order_by(Alert.created_at.desc())
            .limit(200)
        ).all()
        return views.alerts_out(s, staff.hotel_id, rows)


@router.patch("/alerts/{alert_id}", response_model=AlertOut)
def update_alert(
    alert_id: uuid.UUID, body: AlertUpdate, staff: ManagerDep, engine: EngineDep
) -> AlertOut:
    with tenant_session(staff.hotel_id, engine) as s:
        a = _get(s, Alert, staff.hotel_id, alert_id)
        if body.status != a.status:
            if body.status not in ALERT_MOVES[a.status]:
                raise ApiError(409, "invalid_status", f"This alert is already {a.status}.")
            audit(s, staff, "update_alert", "alert", a.id, {"from": a.status, "to": body.status})
            a.status = body.status
            s.flush()
        return views.alerts_out(s, staff.hotel_id, [a])[0]


# ---------------------------------------------------------------- dashboard (§11.1)


@router.get("/dashboard", response_model=DashboardData)
def dashboard(staff: ManagerDep, engine: EngineDep) -> DashboardData:
    hid = staff.hotel_id
    with tenant_session(hid, engine) as s:
        hotel = views.load_hotel(s, hid)
        hr = views.hotel_rules(hotel)
        today = views.hotel_today(hotel)
        start, end = views.day_bounds(today, hr)
        active = Booking.status.in_(("confirmed", "checked_in"))
        arrivals = s.scalars(
            select(Booking).where(
                Booking.hotel_id == hid, active, Booking.start_at >= start, Booking.start_at < end
            )
        ).all()
        departures = s.scalars(
            select(Booking).where(
                Booking.hotel_id == hid, active, Booking.end_at >= start, Booking.end_at < end
            )
        ).all()
        grid = views.room_grid(s, hotel, today)
        open_alerts = s.scalars(
            select(Alert)
            .where(Alert.hotel_id == hid, Alert.status == "open")
            .order_by(Alert.created_at.desc())
        ).all()

        def count(*where: Any) -> int:
            return int(s.scalar(select(func.count()).where(*where)) or 0)

        today_numbers = TodayNumbers(
            chat_bookings=count(
                Booking.hotel_id == hid,
                Booking.channel == "chat",
                Booking.created_at >= start,
                Booking.created_at < end,
            ),
            cancellations=count(
                AuditLog.hotel_id == hid,
                AuditLog.entity == "booking",
                AuditLog.action == "booking.cancel",  # agent and manager cancels
                AuditLog.created_at >= start,
                AuditLog.created_at < end,
            ),
            handoffs=count(
                Alert.hotel_id == hid, Alert.created_at >= start, Alert.created_at < end
            ),
        )
        recent = s.scalars(
            select(Conversation)
            .where(Conversation.hotel_id == hid, Conversation.summary.is_not(None))
            .order_by(Conversation.last_message_at.desc())
            .limit(5)
        ).all()
        missing = count(CoverageCheck.hotel_id == hid, CoverageCheck.status == "missing")
        return DashboardData(
            date=today,
            arrivals=views.bookings_out(s, hotel, arrivals),
            departures=views.bookings_out(s, hotel, departures),
            occupancy=Occupancy(
                booked=sum(t.state == "booked" for t in grid),
                available=sum(t.state == "free" for t in grid),
                out_of_service=sum(t.state == "out_of_service" for t in grid),
            ),
            open_alerts=views.alerts_out(s, hid, open_alerts),
            today=today_numbers,
            recent_conversations=[views.conversation_summary(c) for c in recent],
            missing_info_count=missing,
        )


# ---------------------------------------------------------------- manager agent (§5.10)


@router.post("/manager/chat", response_model=ManagerChatResponse)
def manager_chat(
    body: ManagerChatRequest, staff: ManagerDep, engine: EngineDep
) -> ManagerChatResponse:
    """The read-only manager agent (agents thread, ``agents/manager.py``). The hotel goes in as
    code from the JWT (SEC-01); the agent's tools are read-only (SEC-05)."""
    try:
        from hotelflow.agents.manager import run_manager_turn
    except ImportError as exc:
        raise ApiError(503, "not_available", "The manager assistant isn't available yet.") from exc
    reply = run_manager_turn(
        staff.hotel_id,
        body.message,
        history=[t.model_dump() for t in body.history],
        engine=engine,
    )
    return ManagerChatResponse(reply=str(reply))
