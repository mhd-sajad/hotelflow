"""SEC-04, AC-05: the BR-42 job's one cross-hotel read (hotel ids only) and the summaries it
writes stay inside each hotel."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import text

from hotelflow.db.models import Conversation
from hotelflow.db.session import tenant_session
from hotelflow.jobs import conversations as job
from hotelflow.llm.gateway import LLMGateway
from tests.conftest import NOW
from tests.fakes import WorkflowLLM


def _hello(g: Any, text: str = "Hi there!") -> Any:
    """A smalltalk turn: no tool, no write (outcome ``info``)."""
    g.llm.push(
        "Plan", {"tasks": [{"id": "t1", "agent": "smalltalk", "goal": "Greet"}], "language": "en"}
    )
    g.llm.push("Reply", {"message": "Hello! How can I help with your stay?"})
    return g.say(text)


def test_sec04_hotel_id_lookup_is_definer_ids_only_app_only(owner_engine) -> None:  # type: ignore[no-untyped-def]
    with owner_engine.connect() as c:
        r = c.execute(
            text(
                "SELECT p.prosecdef, p.proconfig, pg_get_userbyid(p.proowner) AS owner,"
                " has_function_privilege('hotelflow_app', p.oid, 'EXECUTE') AS app_exec,"
                " pg_get_function_result(p.oid) AS result "
                "FROM pg_proc p WHERE p.proname = 'hotelflow_hotel_ids'"
            )
        ).one()
        public_exec = c.execute(
            text(
                "SELECT bool_or(a.grantee = 0) FROM pg_proc p, aclexplode(p.proacl) a "
                "WHERE p.proname = 'hotelflow_hotel_ids'"
            )
        ).scalar()
    assert r.prosecdef and r.owner == "hotelflow_lookup" and r.app_exec
    assert r.proconfig == ["search_path=pg_catalog, pg_temp"]
    assert r.result == "SETOF uuid"  # ids only: no slug, name or anything else
    assert not public_exec


def test_ac05_job_writes_each_summary_only_from_its_own_hotel(
    guest, app_engine, make_hotel
) -> None:  # type: ignore[no-untyped-def]
    a, b = guest(), guest()
    _hello(a, "Hi there!")
    _hello(b, "Namaste from the other hotel")
    llm = WorkflowLLM()
    llm.push("SummaryText", *[{"wanted": "Said hello.", "open_items": "none"}] * 2)
    gw = LLMGateway(provider="groq", model="fake", client=llm, max_retries=0)
    job.run_once(
        engine=app_engine,
        gateway=gw,
        now=NOW + timedelta(minutes=31),
        hotels=[a.hotel.id, b.hotel.id],
    )
    prompts = llm.requests("SummaryText")
    assert len(prompts) >= 2
    a_prompt = next(p for p in prompts if "Hi there!" in p)
    # Hotel B's transcript never reaches hotel A's summary.
    assert "Namaste from the other hotel" not in a_prompt
    with tenant_session(a.hotel.id, app_engine) as s:
        assert s.get(Conversation, b.conversation_id) is None  # RLS still hides hotel B
        assert s.get(Conversation, a.conversation_id).summary  # type: ignore[union-attr]
