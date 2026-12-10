"""Pure booking rules (BR-10, BR-13..BR-15, BR-18, BR-21, BR-32, BR-51). No database."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from hotelflow.tools import booking_rules as r
from hotelflow.tools.booking_rules import BookingRuleError, HotelRules

IST = HotelRules(
    timezone="Asia/Kolkata",
    checkin_time=time(12, 0),
    checkout_time=time(11, 0),
    max_advance_days=90,
    cancel_cutoff_h=24,
)


def test_br10_stay_range_is_checkin_to_checkout_in_hotel_time() -> None:
    start, end = r.stay_range(date(2027, 1, 8), date(2027, 1, 10), IST)
    # 12:00 IST = 06:30 UTC, 11:00 IST = 05:30 UTC
    assert start == datetime(2027, 1, 8, 6, 30, tzinfo=UTC)
    assert end == datetime(2027, 1, 10, 5, 30, tzinfo=UTC)
    assert r.local_dates(start, end, IST) == (date(2027, 1, 8), date(2027, 1, 10))


def test_br10_back_to_back_stays_do_not_overlap() -> None:
    _, end_first = r.stay_range(date(2027, 1, 8), date(2027, 1, 10), IST)
    start_next, _ = r.stay_range(date(2027, 1, 10), date(2027, 1, 11), IST)
    assert end_first < start_next  # the cleaning window (BR-02)


def test_br13_nights_and_minimum_stay() -> None:
    assert r.nights(date(2027, 1, 8), date(2027, 1, 11)) == 3
    for check_out in (date(2027, 1, 8), date(2027, 1, 7)):
        with pytest.raises(BookingRuleError) as e:
            r.nights(date(2027, 1, 8), check_out)
        assert e.value.code == "min_stay"


def test_br13_price_is_nights_times_nightly_price_in_decimal() -> None:
    assert r.price_total(Decimal("3500.00"), 3) == Decimal("10500.00")
    assert r.price_total(Decimal("1999.99"), 7) == Decimal("13999.93")
    with pytest.raises(TypeError):
        r.price_total(3500.0, 1)  # type: ignore[arg-type]
    with pytest.raises(BookingRuleError):
        r.price_total(Decimal("3500.00"), 0)


def test_br15_advance_window_boundaries() -> None:
    today = date(2027, 1, 4)
    assert r.validate_stay_dates(today, today + timedelta(days=1), today, IST) == 1
    last = today + timedelta(days=90)
    assert r.validate_stay_dates(last, last + timedelta(days=2), today, IST) == 2
    with pytest.raises(BookingRuleError) as e:
        r.validate_stay_dates(last + timedelta(days=1), last + timedelta(days=2), today, IST)
    assert e.value.code == "too_far_ahead"
    with pytest.raises(BookingRuleError) as e:
        r.validate_stay_dates(today - timedelta(days=1), today + timedelta(days=1), today, IST)
    assert e.value.code == "past_date"


def test_br51_hotel_today_uses_hotel_timezone() -> None:
    # 20:00 UTC on 4 Jan is 01:30 on 5 Jan in India.
    assert r.hotel_today(datetime(2027, 1, 4, 20, 0, tzinfo=UTC), IST) == date(2027, 1, 5)
    with pytest.raises(ValueError):
        r.hotel_today(datetime(2027, 1, 4, 20, 0), IST)  # noqa: DTZ001 - naive on purpose


def test_br14_party_fits_room_type() -> None:
    assert r.fits_party(2, 1, 2, 1)
    assert not r.fits_party(2, 1, 3, 0)
    assert not r.fits_party(2, 1, 2, 2)


def test_br32_cancel_allowed_up_to_cutoff_inclusive() -> None:
    start, _ = r.stay_range(date(2027, 1, 8), date(2027, 1, 9), IST)
    deadline = r.cancel_deadline(start, IST)
    assert deadline == start - timedelta(hours=24)
    assert r.can_cancel(deadline - timedelta(minutes=1), start, IST)
    assert r.can_cancel(deadline, start, IST)
    assert not r.can_cancel(deadline + timedelta(seconds=1), start, IST)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("98765 43210", "+919876543210"),
        ("+91 98765-43210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("0091 98765 43210", "+919876543210"),
        ("+44 20 7946 0958", "+442079460958"),
    ],
)
def test_br21_phone_normalisation(raw: str, expected: str) -> None:
    assert r.normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", ["", "12ab", "123", "+1234567890123456"])
def test_br21_invalid_phone(raw: str) -> None:
    with pytest.raises(BookingRuleError) as e:
        r.normalize_phone(raw)
    assert e.value.code == "invalid_phone"


def test_sec08_mask_phone_keeps_last_four() -> None:
    masked = r.mask_phone("+919876543210")
    assert masked.endswith("3210")
    assert "98765" not in masked


def test_br18_reference_format() -> None:
    refs = {r.new_reference() for _ in range(200)}
    assert all(r.REFERENCE_RE.match(ref) for ref in refs)
    assert r.normalize_reference(" hf-123456 ") == "HF-123456"
    assert r.normalize_reference("hf123456") == "HF-123456"
