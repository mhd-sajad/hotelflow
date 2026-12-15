"""The BR-42 conversation job (SPEC §5.7, BR-42, BR-43; AC-07).

Every run (once a minute by default, ``SUMMARY_JOB_INTERVAL_SECONDS``):

1. takes a Postgres advisory lock, so two API processes or a CLI run never work at once (a
   second run just skips);
2. lists the hotels with ``hotelflow_hotel_ids()``, the id-only ``SECURITY DEFINER`` lookup of
   migration 0006 (owner decision, 15 Dec): the job runs as the app role, which sees one hotel
   at a time;
3. per hotel, in that hotel's tenant session: ends conversations idle for 30 minutes
   (``agents.session.end_idle_conversations``) and writes the summary of every ended
   conversation that has none yet (``agents.summary.summarize_conversation``), oldest first,
   at most ``limit`` per run. That covers chats the guest closed (``POST …/end``) and chats a
   new message found idle (``session._open_conversation``) too.

A failure on one conversation is logged and the run goes on; the conversation stays without a
summary and is tried again next run.
"""

from __future__ import annotations

import argparse
import logging
import os
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select, text

from hotelflow.agents.session import end_idle_conversations
from hotelflow.agents.summary import summarize_conversation
from hotelflow.db.models import Conversation
from hotelflow.db.session import app_engine, tenant_session
from hotelflow.llm.gateway import LLMGateway, default_gateway

log = logging.getLogger(__name__)

LOCK_NAME = "hotelflow.jobs.conversations"
DEFAULT_INTERVAL_SECONDS = 60
MAX_SUMMARIES_PER_RUN = 50


@dataclass
class JobReport:
    ended: list[uuid.UUID] = field(default_factory=list)
    summarised: list[uuid.UUID] = field(default_factory=list)
    failed: list[uuid.UUID] = field(default_factory=list)
    skipped: bool = False  # another run held the lock


@contextmanager
def run_lock(engine: Engine) -> Iterator[bool]:
    """A session-level advisory lock on its own connection; yields whether it was taken."""
    with engine.connect() as conn:
        got = bool(
            conn.execute(
                text("SELECT pg_try_advisory_lock(hashtextextended(:n, 0))"), {"n": LOCK_NAME}
            ).scalar()
        )
        conn.commit()
        try:
            yield got
        finally:
            if got:
                conn.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:n, 0))"), {"n": LOCK_NAME}
                )
                conn.commit()


def hotel_ids(engine: Engine) -> list[uuid.UUID]:
    """Every hotel's id, through the id-only lookup (SEC-04, migration 0006)."""
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT public.hotelflow_hotel_ids()")).scalars())


def unsummarised(hotel_id: uuid.UUID, engine: Engine, limit: int) -> list[uuid.UUID]:
    with tenant_session(hotel_id, engine) as s:
        return list(
            s.scalars(
                select(Conversation.id)
                .where(
                    Conversation.hotel_id == hotel_id,
                    Conversation.status == "ended",
                    Conversation.summary.is_(None),
                )
                .order_by(Conversation.ended_at)
                .limit(limit)
            )
        )


def run_once(
    *,
    engine: Engine | None = None,
    gateway: LLMGateway | None = None,
    now: datetime | None = None,
    limit: int = MAX_SUMMARIES_PER_RUN,
    hotels: Iterable[uuid.UUID] | None = None,
) -> JobReport:
    """One run of the job. ``hotels`` limits it to those ids (tests); default: every hotel."""
    engine = engine or app_engine()
    gateway = gateway or default_gateway()
    now = now or datetime.now(UTC)
    report = JobReport()
    with run_lock(engine) as got:
        if not got:
            report.skipped = True
            return report
        for hotel_id in hotel_ids(engine) if hotels is None else list(hotels):
            report.ended += end_idle_conversations(hotel_id, now=now, engine=engine)
            left = limit - len(report.summarised) - len(report.failed)
            if left <= 0:
                break
            for conv_id in unsummarised(hotel_id, engine, left):
                try:
                    if summarize_conversation(hotel_id, conv_id, engine=engine, gateway=gateway):
                        report.summarised.append(conv_id)
                except Exception:  # one bad conversation must not stop the others
                    log.exception("summary failed for conversation %s", conv_id)
                    report.failed.append(conv_id)
    if report.ended or report.summarised or report.failed:
        log.info(
            "conversation job: %d ended, %d summarised, %d failed",
            len(report.ended),
            len(report.summarised),
            len(report.failed),
        )
    return report


def interval_seconds() -> int:
    return int(os.environ.get("SUMMARY_JOB_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS))


def start(*, engine: Engine | None = None, gateway: LLMGateway | None = None) -> Any:
    """Start the job in a background thread (for the API's lifespan). Returns the scheduler;
    call ``.shutdown()`` on exit."""
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        run_once,
        "interval",
        seconds=interval_seconds(),
        kwargs={"engine": engine, "gateway": gateway},
        id="conversations",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    return scheduler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="End idle conversations and write summaries.")
    parser.add_argument("--once", action="store_true", help="run once and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.once:
        r = run_once()
        print(f"ended {len(r.ended)}, summarised {len(r.summarised)}, failed {len(r.failed)}")
        return 0
    from apscheduler.schedulers.blocking import BlockingScheduler

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        run_once, "interval", seconds=interval_seconds(), max_instances=1, coalesce=True
    )
    print(f"conversation job every {interval_seconds()} s (Ctrl+C to stop)")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        pass
    return 0
