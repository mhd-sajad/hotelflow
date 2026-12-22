"""Demo data commands that are safe on the hosted copy (owner, 22 Dec; docs/runbook.md).

``python -m hotelflow.db.seed.demo_data clean-demo-activity --confirm "CLEAN DEMO"``
``python -m hotelflow.db.seed.demo_data remove-demo-hotels --confirm "REMOVE DEMO"``

In Azure they run as an execution of the job ``caj-hotelflow-demo-data``, which has the migrate
job's image and secrets: ``.github/workflows/demo-data.yml`` sets ``DEMO_DATA_ACTION`` and
``DEMO_DATA_CONFIRM`` on it, starts it, and removes them again.

* **clean-demo-activity** empties what visitors did in the two demo hotels: bookings (with
  their extras), conversations with their messages and tool calls, alerts, and the LangGraph
  checkpoints of those conversations. Then it generates the seeded bookings again, relative to
  today, so the room grid looks like a fresh seed. Rooms, room types, photos, extras, documents,
  the manager FAQ, staff logins and the audit log stay.
* **remove-demo-hotels** deletes both demo hotels completely (one cascade per hotel, after their
  checkpoints), then the room photos they uploaded (``/media/rooms/...`` in Blob or
  ``MEDIA_DIR``): the current ones and the replaced ones named in their audit log. The migrate
  job seeds on every deploy, so set ``SEED_DEMO_HOTELS=false`` to keep them removed.

Other hotels are never touched: the targets are the two fixed demo ids (``demo_hotel_id``),
a target is skipped unless its row has the demo slug too, every statement runs inside that
hotel's ``tenant_session`` and filters by its ``hotel_id``. Unlike ``seed --reset`` and
``demo.sh reset`` (local only), these run in production; they need the typed confirmation.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, Engine, delete, select, text
from sqlalchemy.orm import Session

from hotelflow.db.models import (
    Alert,
    AuditLog,
    Booking,
    Conversation,
    Extra,
    Hotel,
    RoomType,
    ToolCall,
)
from hotelflow.db.seed import HOTELS, HotelSeed, _owner_engine, demo_hotel_id, seed_bookings
from hotelflow.db.session import tenant_session
from hotelflow.tools import booking_rules as rules

CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
CONFIRM = {"clean-demo-activity": "CLEAN DEMO", "remove-demo-hotels": "REMOVE DEMO"}


@dataclass(frozen=True)
class Target:
    id: uuid.UUID
    slug: str
    spec: HotelSeed  # for the re-seeded bookings


def demo_targets() -> list[Target]:
    """The two demo hotels and nothing else."""
    return [Target(demo_hotel_id(spec.slug), spec.slug, spec) for spec in HOTELS]


def _count(result: Any) -> int:
    return int(cast(CursorResult[Any], result).rowcount)


def _drop_checkpoints(s: Session, hotel_id: uuid.UUID) -> int:
    gone = 0
    for table in CHECKPOINT_TABLES:
        gone += _count(
            s.execute(
                text(
                    f"DELETE FROM {table} WHERE thread_id IN "  # noqa: S608 - fixed table names
                    "(SELECT id::text FROM conversations WHERE hotel_id = :h)"
                ),
                {"h": hotel_id},
            )
        )
    return gone


def _load(s: Session, target: Target) -> Hotel | None:
    hotel = s.get(Hotel, target.id)
    if hotel is None:
        print(f"{target.slug}: not found, nothing to do")
        return None
    if hotel.slug != target.slug:  # never act on a hotel that only shares the id
        print(f"{target.slug}: id {target.id} has slug {hotel.slug!r}, skipped")
        return None
    return hotel


def clean_demo_activity(
    engine: Engine | None = None,
    targets: Sequence[Target] | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, dict[str, int]]:
    """Delete visitor activity in the demo hotels and re-seed their bookings. One transaction
    per hotel. Returns {slug: {what: rows deleted (or seeded)}}."""
    engine = engine or _owner_engine()
    now = now or datetime.now(UTC)
    report: dict[str, dict[str, int]] = {}
    for target in targets if targets is not None else demo_targets():
        h = target.id
        with tenant_session(h, engine, allow_owner=True) as s:
            hotel = _load(s, target)
            if hotel is None:
                continue
            counts = {"checkpoint rows": _drop_checkpoints(s, h)}
            # booking_extras go with their bookings (ON DELETE CASCADE).
            counts["bookings"] = _count(s.execute(delete(Booking).where(Booking.hotel_id == h)))
            counts["alerts"] = _count(s.execute(delete(Alert).where(Alert.hotel_id == h)))
            counts["tool calls"] = _count(s.execute(delete(ToolCall).where(ToolCall.hotel_id == h)))
            # messages go with their conversations (ON DELETE CASCADE).
            counts["conversations"] = _count(
                s.execute(delete(Conversation).where(Conversation.hotel_id == h))
            )
            extras = {x.key: x for x in s.scalars(select(Extra).where(Extra.hotel_id == h))}
            today = rules.hotel_today(
                now,
                rules.HotelRules(
                    timezone=hotel.timezone,
                    checkin_time=hotel.checkin_time,
                    checkout_time=hotel.checkout_time,
                    max_advance_days=hotel.max_advance_days,
                    cancel_cutoff_h=hotel.cancel_cutoff_h,
                ),
            )
            seed_bookings(s, h, target.spec, today, extras)
            counts["seeded bookings"] = len(
                s.scalars(select(Booking.id).where(Booking.hotel_id == h)).all()
            )
        report[target.slug] = counts
        print(f"{target.slug}: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    return report


def _photo_urls(s: Session, hotel_id: uuid.UUID) -> set[str]:
    """Current room-type photos plus the ones replaced earlier (audit log, SEC-09)."""
    urls = set(
        s.scalars(
            select(RoomType.image_url).where(
                RoomType.hotel_id == hotel_id, RoomType.image_url.is_not(None)
            )
        ).all()
    )
    urls |= set(
        s.scalars(
            select(AuditLog.detail_json["image_url"].astext).where(
                AuditLog.hotel_id == hotel_id, AuditLog.action == "set_room_type_image"
            )
        ).all()
    )
    return {u for u in urls if u}


def remove_demo_hotels(
    engine: Engine | None = None, targets: Sequence[Target] | None = None
) -> dict[str, int]:
    """Delete the demo hotels and their uploaded photos. Returns {slug: photos deleted}."""
    from hotelflow.api.media import delete_room_photo  # PIL only when this command runs

    engine = engine or _owner_engine()
    report: dict[str, int] = {}
    for target in targets if targets is not None else demo_targets():
        with tenant_session(target.id, engine, allow_owner=True) as s:
            if _load(s, target) is None:
                continue
            urls = _photo_urls(s, target.id)
            _drop_checkpoints(s, target.id)
            # Booking -> room FKs are checked at statement end, so one cascade clears it all.
            s.execute(delete(Hotel).where(Hotel.id == target.id))
        # Photos after the commit: a failed delete leaves an orphan blob, never a broken hotel.
        report[target.slug] = sum(delete_room_photo(u) for u in sorted(urls))
        print(f"{target.slug}: hotel deleted, {report[target.slug]} uploaded photos deleted")
    if report:
        print("Set SEED_DEMO_HOTELS=false, or the next deploy's migrate job seeds them again.")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    """With no arguments, the action and phrase come from ``DEMO_DATA_ACTION`` and
    ``DEMO_DATA_CONFIRM`` (how ``demo-data.yml`` sets them on the job)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv and os.environ.get("DEMO_DATA_ACTION"):
        argv = [
            os.environ["DEMO_DATA_ACTION"],
            "--confirm",
            os.environ.get("DEMO_DATA_CONFIRM", ""),
        ]
    parser = argparse.ArgumentParser(description="Demo data commands (see the module docstring).")
    parser.add_argument("command", choices=sorted(CONFIRM))
    parser.add_argument("--confirm", default="", help="the exact phrase, e.g. 'CLEAN DEMO'")
    args = parser.parse_args(argv)
    if args.confirm != CONFIRM[args.command]:
        print(f'refusing: {args.command} needs --confirm "{CONFIRM[args.command]}"')
        return 2
    if args.command == "clean-demo-activity":
        clean_demo_activity()
    else:
        remove_demo_hotels()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
