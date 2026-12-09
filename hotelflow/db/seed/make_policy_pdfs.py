"""Generate the two demo hotel policy PDFs (SPEC §15, BR-60, BR-61, AC-12).

Each topic is one numbered heading so the RAG chunker can split by heading.
No prices, room counts or room types (BR-60): those live in the database.
Usage: python make_policy_pdfs.py <out_dir>
"""

import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate

SUNRISE = {
    "file": "sunrise-inn-policies.pdf",
    "title": "Sunrise Inn: Guest Policies and FAQ",
    "intro": (
        "Sunrise Inn is a city hotel close to the business district and the main "
        "railway station. This document explains our house rules and answers the "
        "questions guests ask most often. Room types, rates and availability are "
        "shown when you book and are not part of this document."
    ),
    "sections": [
        (
            "Check-in and Checkout",
            [
                "Check-in and checkout times are shown on your booking confirmation. "
                "Rooms are guaranteed from the check-in time on your arrival date and must "
                "be vacated by the checkout time on your departure date.",
                "Check-in is at the front desk in the lobby, which is staffed 24 hours a day, "
                "so late arrivals are welcome. The minimum age to check in is 18.",
                "At checkout, please return all key cards to the front desk. Luggage can be "
                "stored at the front desk free of charge on the day of departure.",
            ],
        ),
        (
            "ID Required at Check-in",
            [
                "Every adult guest must show a valid government-issued photo ID at check-in. "
                "Indian guests may use an Aadhaar card, passport, driving licence or voter ID. "
                "Foreign nationals must show a passport with a valid Indian visa; we submit "
                "Form C to the authorities as required by law.",
                "PAN cards are not accepted as ID. Check-in cannot be completed without valid "
                "ID, and the room will not be released until it is shown.",
            ],
        ),
        (
            "Cancellation Policy",
            [
                "You can cancel a booking free of charge up to the cancellation cutoff shown "
                "on your booking confirmation. Payment is made at the hotel, so there is "
                "nothing to refund when you cancel within the cutoff.",
                "To change or cancel a booking, you need your booking reference (it starts "
                "with HF-) and the phone number used for the booking.",
                "Cancellations after the cutoff, and guests who do not arrive (no-show), are "
                "handled by the hotel manager, who will contact you.",
            ],
        ),
        (
            "Early Check-in and Late Checkout",
            [
                "Early check-in and late checkout are subject to availability and cannot be "
                "guaranteed in advance. You can request either one while booking or at any "
                "time before your stay, and the front desk team will confirm on the day.",
                "If your room is not ready on arrival, you are welcome to leave your luggage "
                "with us and use the lobby lounge.",
            ],
        ),
        (
            "Pets",
            [
                "Pets are not allowed at Sunrise Inn. Certified service dogs accompanying "
                "guests with disabilities are welcome; please tell us in advance.",
            ],
        ),
        (
            "Parking",
            [
                "Sunrise Inn has a basement car park for hotel guests. Spaces are limited and "
                "allocated on a first-come, first-served basis; they cannot be reserved. "
                "Valet parking is available from 8:00 am to 11:00 pm. Two-wheelers can be "
                "parked in the marked area next to the entrance.",
            ],
        ),
        (
            "Smoking",
            [
                "Sunrise Inn is a non-smoking hotel. Smoking, including e-cigarettes and "
                "vapes, is not allowed in rooms, corridors or any indoor area. A designated "
                "smoking area is located on the ground floor terrace behind the lobby.",
                "If a room needs deep cleaning because of smoking, a cleaning fee is charged "
                "at checkout.",
            ],
        ),
        (
            "Breakfast",
            [
                "Breakfast is served in the ground floor restaurant, Morning Table, from "
                "7:00 am to 10:30 am every day. It is a buffet with South Indian, North Indian "
                "and continental dishes, with vegetarian and Jain options.",
                "A packed breakfast box can be arranged for guests leaving before 7:00 am if "
                "requested by 9:00 pm the night before. Whether breakfast is included is shown "
                "on your booking confirmation.",
            ],
        ),
        (
            "Wi-Fi",
            [
                "Free high-speed Wi-Fi is available in all rooms and public areas. Connect to "
                'the network "SunriseInn-Guest"; the password is printed on your key card '
                "folder. There is no limit on the number of devices.",
            ],
        ),
        (
            "Extra Bed",
            [
                "An extra bed can be added on request, depending on the room and its maximum "
                "occupancy. Please ask while booking or at least one day before arrival. "
                "A baby cot is available free of charge on request.",
            ],
        ),
        (
            "Airport Transfer",
            [
                "Sunrise Inn can arrange a private car to and from the airport at any time of "
                "day. Please share your flight number and arrival time at least 24 hours "
                "before landing. The fare is paid to the driver or added to your bill.",
                "The airport is about 45 minutes away by road, depending on traffic.",
            ],
        ),
        (
            "Quiet Hours",
            [
                "Quiet hours are from 10:00 pm to 7:00 am. During this time we ask guests to "
                "keep noise in rooms and corridors to a minimum. Parties and gatherings in "
                "guest rooms are not allowed at any time.",
            ],
        ),
        (
            "Visitors",
            [
                "Visitors are welcome in the lobby and restaurant. Visitors going to guest "
                "rooms must register at the front desk with ID and leave by 10:00 pm.",
            ],
        ),
        (
            "Contact",
            [
                "For anything not covered here, ask the hotel assistant in the chat or contact "
                "the front desk, which is open 24 hours.",
            ],
        ),
    ],
}

# Deliberately missing (BR-61, AC-12): pets, airport transfer, quiet hours.
# Do not mention animals, airports, transfers, noise or night-time quiet anywhere.
LAKEVIEW = {
    "file": "lakeview-retreat-policies.pdf",
    "title": "Lakeview Retreat: Guest Policies and FAQ",
    "intro": (
        "Lakeview Retreat is a resort on the shore of the lake, surrounded by gardens "
        "and walking trails. This document explains our resort rules and answers common "
        "questions. Room types, rates and availability are shown when you book and are "
        "not part of this document."
    ),
    "sections": [
        (
            "Check-in and Checkout",
            [
                "Check-in and checkout times are shown on your booking confirmation. Your "
                "accommodation is ready from the check-in time on your arrival date and must "
                "be vacated by the checkout time on your departure date.",
                "Reception is in the main lodge and is open from 7:00 am to 11:00 pm. If you "
                "expect to arrive after 11:00 pm, please tell us in advance so a team member "
                "can meet you. The minimum age to check in is 18.",
                "Golf carts take guests and luggage between the main lodge and the "
                "accommodation on request.",
            ],
        ),
        (
            "ID Required at Check-in",
            [
                "All adult guests must present a valid government-issued photo ID at check-in: "
                "Aadhaar card, passport, driving licence or voter ID. International guests must "
                "present a passport and a valid Indian visa.",
                "Guests who cannot show valid ID will not be checked in.",
            ],
        ),
        (
            "Cancellation Policy",
            [
                "Bookings can be cancelled without charge up to the cancellation cutoff shown "
                "on your booking confirmation. Payment is made at the resort, so nothing is "
                "collected or refunded when you cancel within the cutoff.",
                "To change or cancel, please have your booking reference (starting with HF-) "
                "and the phone number used for the booking.",
                "Requests to cancel after the cutoff, and no-shows, are reviewed by the resort "
                "manager, who will contact you.",
            ],
        ),
        (
            "Early Check-in and Late Checkout",
            [
                "Early check-in and late checkout depend on availability on the day and cannot "
                "be promised in advance. Send your request before arrival and reception will "
                "confirm on the day.",
                "Guests arriving early or leaving late can use the lounge, the gardens and the "
                "changing rooms by the swimming pool.",
            ],
        ),
        (
            "Parking",
            [
                "Free open-air parking is available next to the main lodge for all resort "
                "guests. Electric vehicle charging points are available; ask reception for "
                "access. Vehicles are not allowed beyond the lodge car park; guests move "
                "around the resort on foot, by bicycle or by golf cart.",
            ],
        ),
        (
            "Smoking",
            [
                "Smoking, including e-cigarettes, is not allowed inside any accommodation, the "
                "main lodge, the restaurant or the spa. Smoking is allowed only at the "
                "marked outdoor points near the car park and the boathouse.",
                "A deep-cleaning fee is charged if there is evidence of smoking in the "
                "accommodation.",
            ],
        ),
        (
            "Breakfast",
            [
                "Breakfast is served at the Lakeside Restaurant from 7:30 am to 10:30 am. It "
                "includes Kerala and North Indian dishes, a live egg station, fresh fruit and "
                "continental options. Breakfast can be served in your accommodation on request "
                "if ordered the evening before.",
                "Whether breakfast is included is shown on your booking confirmation.",
            ],
        ),
        (
            "Wi-Fi",
            [
                "Complimentary Wi-Fi is available in the main lodge, the restaurant and all "
                'accommodation. Network name: "Lakeview-Guest". The password is given at '
                "check-in. The signal can be weaker on the walking trails and at the boathouse.",
            ],
        ),
        (
            "Extra Bed",
            [
                "An extra bed or mattress can be provided on request, within the maximum "
                "occupancy of the accommodation. Please request it while booking. Baby cots "
                "are free of charge.",
            ],
        ),
        (
            "Swimming Pool",
            [
                "The outdoor swimming pool is open from 7:00 am to 7:00 pm. Children under 12 "
                "must be accompanied by an adult. Proper swimwear is required, and towels are "
                "provided at the pool.",
            ],
        ),
        (
            "Lake Activities",
            [
                "Kayaking and pedal boats are available from the boathouse between 8:00 am and "
                "5:30 pm, weather permitting. Life jackets are mandatory and provided. Swimming "
                "in the lake is not allowed.",
            ],
        ),
        (
            "Spa",
            [
                "The spa offers Ayurvedic massages and wellness treatments from 9:00 am to "
                "8:00 pm. Bookings are recommended at least a few hours in advance and can be "
                "made at reception.",
            ],
        ),
        (
            "Contact",
            [
                "For anything not covered here, ask the resort assistant in the chat or "
                "contact reception at the main lodge.",
            ],
        ),
    ],
}


def build(hotel: dict, out_dir: Path) -> Path:
    styles = getSampleStyleSheet()
    title = ParagraphStyle("T", parent=styles["Title"], fontSize=20, spaceAfter=6 * mm)
    h = ParagraphStyle(
        "H", parent=styles["Heading2"], fontSize=14, spaceBefore=5 * mm, spaceAfter=2 * mm
    )
    body = ParagraphStyle(
        "B", parent=styles["BodyText"], fontSize=10.5, leading=15, spaceAfter=2.5 * mm
    )

    path = out_dir / hotel["file"]
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        title=hotel["title"],
        author="HotelFlow AI demo data",
        subject="Guest policies",
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )

    story = [Paragraph(hotel["title"], title), Paragraph(hotel["intro"], body)]
    for i, (heading, paras) in enumerate(hotel["sections"], start=1):
        story.append(Paragraph(f'<a name="s{i}"/>{i}. {heading}', h))
        story.extend(Paragraph(p, body) for p in paras)

    def after_flowable(flowable):
        # PDF bookmarks per section, so headings survive in the outline too.
        if isinstance(flowable, Paragraph) and flowable.style.name == "H":
            text = flowable.getPlainText()
            key = f"b{abs(hash(text))}"
            doc.canv.bookmarkPage(key)
            doc.canv.addOutlineEntry(text, key, level=0)

    doc.afterFlowable = after_flowable
    doc.build(story)
    return path


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for hotel in (SUNRISE, LAKEVIEW):
        print(build(hotel, out))
