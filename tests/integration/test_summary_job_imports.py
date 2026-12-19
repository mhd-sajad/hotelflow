"""The scheduled summary job stays light (owner, 19 Dec; docs/deployment.md §4).

On Azure, ``python -m hotelflow.jobs --once`` runs every 15 minutes as a Container Apps Job,
billed for its whole run, so it must never load torch, transformers or the two models (they
are only for the API's retrieval and injection guard). The job runs here in a fresh Python
process on a real idle conversation, so the summary path is exercised end to end; the LLM is
unreachable, so the code-only fallback summary is written (BR-42) without any network call.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine

from hotelflow.db.models import Conversation, Message
from hotelflow.db.session import tenant_session
from tests.conftest import ROOT

HEAVY = ("torch", "transformers", "sentence_transformers", "huggingface_hub", "onnxruntime")

SCRIPT = f"""
import runpy, sys
sys.argv = ["hotelflow.jobs", "--once"]
try:
    runpy.run_module("hotelflow.jobs", run_name="__main__")
except SystemExit as exc:
    assert not exc.code, exc.code
loaded = [m for m in {HEAVY!r} if m in sys.modules]
print("HEAVY=" + ",".join(loaded))
"""


def test_br42_summary_job_runs_once_without_torch_or_models(  # type: ignore[no-untyped-def]
    make_hotel, app_engine: Engine
) -> None:
    hotel = make_hotel()
    idle = datetime.now(UTC) - timedelta(hours=2)
    with tenant_session(hotel.id, app_engine) as s:
        conv = Conversation(hotel_id=hotel.id, channel="chat", last_message_at=idle)
        s.add(conv)
        s.flush()
        conv_id = conv.id
        s.add(Message(hotel_id=hotel.id, conversation_id=conv_id, role="user", content="Hi"))

    env: dict[str, Any] = {
        **os.environ,
        "LLM_PROVIDERS": "ollama:none",
        "OLLAMA_BASE_URL": "http://127.0.0.1:9/v1",  # refused at once: fallback summary
        "LLM_MAX_RETRIES": "0",
        "LANGFUSE_HOST": "",
        "LANGFUSE_PUBLIC_KEY": "",
        "LANGFUSE_SECRET_KEY": "",
    }
    run = subprocess.run(  # noqa: S603 - our own fixed script
        [sys.executable, "-c", SCRIPT],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-3000:]
    assert "HEAVY=\n" in run.stdout, run.stdout  # nothing heavy was imported

    with tenant_session(hotel.id, app_engine) as s:
        done = s.get(Conversation, conv_id)
        assert done is not None and done.status == "ended" and done.summary
