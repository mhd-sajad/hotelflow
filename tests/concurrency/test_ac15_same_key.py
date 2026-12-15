"""AC-15 under concurrency: 20 writers with the same idempotency key create one booking and
all get the same reference (SPEC §5.8)."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from hotelflow.db.models import Booking
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking
from hotelflow.tools.contracts import NewBookingArgs, ToolError
from tests.conftest import NOW, d


def test_ac15_parallel_writes_with_one_key_make_one_booking(app_engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    h = make_hotel()
    key = uuid.uuid4()
    args = NewBookingArgs(
        guest_name="Asha", phone="9876543210", room_type="Deluxe", check_in=d(3), check_out=d(5),
        adults=2,
    )  # fmt: skip

    def write(_: int) -> str:
        res = booking.create_booking(h.ctx(), args, idempotency_key=key, now=NOW, engine=app_engine)
        assert not isinstance(res, ToolError), res
        return res.reference

    with ThreadPoolExecutor(max_workers=20) as pool:
        refs = set(pool.map(write, range(20)))
    assert len(refs) == 1
    with tenant_session(h.id, app_engine) as s:
        assert s.scalar(select(func.count()).select_from(Booking)) == 1
