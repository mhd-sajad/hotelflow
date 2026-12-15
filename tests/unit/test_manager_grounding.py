"""Manager agent helpers (SPEC §5.10): what the model sees, and the grounding check (BR-71)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from hotelflow.agents.manager import code_reply, display, facts, reply_grounded
from hotelflow.tools.contracts import RevenueReport


def test_display_formats_money_and_percentages() -> None:
    rep = RevenueReport(
        start_date=date(2027, 1, 4),
        end_date=date(2027, 1, 5),
        bookings=2,
        room_revenue=Decimal("13500.00"),
        extras_revenue=Decimal("0.00"),
        total_revenue=Decimal("13500.00"),
    )
    shown = display(rep)
    assert shown["total_revenue"] == "₹13,500.00" and shown["start_date"] == "2027-01-04"
    assert display({"occupancy_pct": Decimal("66.7")}) == {"occupancy_pct": "66.7%"}


def test_facts_normalise_amounts_and_find_references() -> None:
    assert facts("Total ₹13,500 and ₹ 450.5 for HF-123456") == {
        "13500.00",
        "450.50",
        "ref:HF-123456",
    }
    assert facts("Occupancy was 66.7% on 3 nights") == set()  # plain numbers are not checked


def test_reply_grounded_only_with_amounts_from_tools() -> None:
    tools = ['{"total_revenue": "₹13,500.00", "reference": "HF-100001"}']
    assert reply_grounded("Revenue was ₹13,500 (HF-100001).", tools)
    assert not reply_grounded("Revenue was ₹13,600.", tools)
    assert not reply_grounded("See HF-100002.", tools)
    assert reply_grounded("No figures in this answer.", [])
    # An amount the manager wrote in the question may be repeated back (no needless retry).
    assert reply_grounded("I can't set Deluxe to ₹5,000 here.", [], "Set Deluxe to ₹5000")


def test_code_reply_lists_results_or_falls_back() -> None:
    assert code_reply(['{"count": 0}'], ["open_alerts"]).endswith('- open_alerts: {"count": 0}')
    assert "can't answer" in code_reply([], [])
