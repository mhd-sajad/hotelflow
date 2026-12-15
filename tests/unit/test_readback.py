"""Read-back and result wording (BR-51, BR-72, BR-73, BR-74, AC-16): tools/readback.py."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal

from hotelflow.tools import readback
from hotelflow.tools.contracts import (
    BookingSummary,
    CancelQuote,
    ChangeQuote,
    DroppedExtra,
    ExtraLine,
    PriceQuote,
)

BREAKFAST = ExtraLine(
    key="breakfast",
    name="Breakfast",
    unit="per_guest_per_night",
    count=3,
    nights=2,
    quantity=6,
    unit_price=Decimal("450.00"),
    total_price=Decimal("2700.00"),
)
PICKUP = ExtraLine(
    key="airport_pickup",
    name="Airport pickup",
    unit="per_stay",
    count=1,
    nights=2,
    quantity=1,
    unit_price=Decimal("1200.00"),
    total_price=Decimal("1200.00"),
)


def _quote() -> PriceQuote:
    return PriceQuote(
        room_type="Deluxe",
        check_in_date=date(2027, 1, 8),
        check_out_date=date(2027, 1, 10),
        nights=2,
        adults=2,
        children=1,
        nightly_price=Decimal("3500.00"),
        room_total=Decimal("7000.00"),
        extras=[BREAKFAST, PICKUP],
        extras_total=Decimal("3900.00"),
        price_total=Decimal("10900.00"),
    )


def test_br73_booking_read_back_lists_each_extra_and_the_total() -> None:
    text = readback.booking_read_back(
        _quote(),
        guest_name="Asha",
        phone="+919876543210",
        checkin_time=time(12),
        checkout_time=time(11),
    )
    assert "Fri 8 Jan 2027 to Sun 10 Jan 2027 (2 nights)" in text  # BR-51 exact dates
    assert "Breakfast: 3 guests × 2 night(s) × ₹450.00 = ₹2,700.00" in text
    assert "Airport pickup: 1 × ₹1,200.00 = ₹1,200.00" in text
    assert "Room: 2 night(s) × ₹3,500.00 = ₹7,000.00" in text
    assert "Total: ₹10,900.00" in text
    assert "2 adults, 1 child" in text and "Check-in from 12:00" in text
    assert text.endswith(readback.CONFIRM_QUESTION)


def _change(dropped: list[DroppedExtra] | None = None) -> ChangeQuote:
    return ChangeQuote(
        reference="HF-123456",
        kind="change",
        room_type="Suite",
        room_number="301",
        same_room=False,
        check_in_date=date(2027, 1, 9),
        check_out_date=date(2027, 1, 11),
        nights=2,
        room_total=Decimal("13000.00"),
        extras=[BREAKFAST],
        extras_total=Decimal("2700.00"),
        price_total=Decimal("15700.00"),
        previous_price_total=Decimal("10900.00"),
        dropped_extras=dropped or [],
    )


def test_br72_change_read_back_shows_new_and_old_total() -> None:
    text = readback.change_read_back(_change())
    assert "New total: ₹15,700.00 (was ₹10,900.00)" in text
    assert "Suite (room 301)" in text and "Breakfast" in text
    assert "no longer offered" not in text


def test_br74_change_read_back_names_dropped_extras() -> None:
    text = readback.change_read_back(_change([DroppedExtra(key="spa", name="Spa session")]))
    assert "Spa session is no longer offered by the hotel, so it is not in the new total." in text
    two = readback.extend_read_back(
        _change(
            [
                DroppedExtra(key="spa", name="Spa session"),
                DroppedExtra(key="tour", name="City tour"),
            ]
        ).model_copy(update={"kind": "extend"})
    )
    assert "Spa session, City tour are no longer offered" in two
    assert "booking HF-123456 stays as it is" in two


def test_br32_cancel_read_back_shows_the_deadline_in_hotel_time() -> None:
    q = CancelQuote(
        reference="HF-1",
        check_in_date=date(2027, 1, 8),
        check_out_date=date(2027, 1, 10),
        cancel_deadline=datetime(2027, 1, 7, 6, 30, tzinfo=UTC),
    )
    text = readback.cancel_read_back(q, "Asia/Kolkata")
    assert "Free cancellation until Thu 7 Jan 2027 12:00 (hotel time)" in text


def _summary(**kw: object) -> BookingSummary:
    data: dict[str, object] = dict(
        reference="HF-777777",
        status="confirmed",
        guest_name="Asha",
        room_type="Deluxe",
        room_number="101",
        check_in_date=date(2027, 1, 8),
        check_out_date=date(2027, 1, 10),
        start_at=datetime(2027, 1, 8, 6, 30, tzinfo=UTC),
        end_at=datetime(2027, 1, 10, 5, 30, tzinfo=UTC),
        nights=2,
        adults=2,
        children=1,
        extras=[BREAKFAST],
        extras_total=Decimal("2700.00"),
        price_total=Decimal("9700.00"),
        payment_status="pay_at_hotel",
        cancel_deadline=datetime(2027, 1, 7, 6, 30, tzinfo=UTC),
    )
    data.update(kw)
    return BookingSummary(**data)  # type: ignore[arg-type]


def test_ac16_confirmation_lists_extras_and_stored_total() -> None:
    text = readback.created_text(_summary())
    assert text.startswith("Your booking is confirmed. Reference: HF-777777.")
    assert "Breakfast: 3 guests × 2 night(s) × ₹450.00 = ₹2,700.00" in text
    assert "Total: ₹9,700.00" in text


def test_result_texts() -> None:
    assert "(was ₹5,000.00)" in readback.changed_text(_summary(), Decimal("5000"))
    assert "follows booking HF-1" in readback.extended_text(_summary(extends_reference="HF-1"))
    assert "has been cancelled" in readback.cancelled_text(_summary(status="cancelled"))
    assert "status: confirmed" in readback.lookup_text(_summary(), "Asia/Kolkata")


def test_fact_tokens_cover_amounts_references_and_dates() -> None:
    tokens = readback.fact_tokens(readback.created_text(_summary()))
    assert {"HF-777777", "₹9,700.00", "₹2,700.00", "8 Jan 2027", "10 Jan 2027"} <= tokens
