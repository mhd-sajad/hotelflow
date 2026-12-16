"""Level 3 reservation evals (SPEC §9.4; AC-01, AC-03, AC-05 prompt part, AC-06 backend, AC-15,
AC-16 agent part, AC-18 workflow part).

Runs the cases of ``evals/agent_cases.yaml`` through the real guest graph and session layer
(``hotelflow.agents.session.handle_message``) with the real model behind the gateway, then
checks each case by code, with no LLM judge:

* **workflow path** (AC-18): the nodes every turn ran, in order, equal the expected path;
* **final database state**: every booking of the scratch hotel (room type, dates, status,
  extras, extension link), the open alerts with their reasons, and the other hotel's bookings
  in cross-hotel cases;
* **reply checks**: required / forbidden substrings (e.g. each extra in the read-back).

Every case gets fresh scratch hotels copied from the demo hotel spec (``hotelflow.db.seed``),
so demo data is never changed and cases cannot affect each other. The clock is pinned to
``EVAL_NOW`` (Mon 4 Jan 2027, 10:00 hotel time) so "this weekend" always means the same dates.

* **plan** (AC-14): on turns that list ``plan``, the coordinator's tasks in order, each as its
  agent, with `` if`` when it carries a condition (``[concierge, reservation if]``); the
  re-plan placeholder of a "yes, and ..." turn is left out.

A turn may also list ``before``: bookings made by someone else just before that turn (same
shape as ``setup``), e.g. the last free room taken while the guest was deciding.

Metrics (SPEC §9.4 Level 3):

* ``task_success``: share of cases whose final database state matches;
* ``tool_call_correctness``: share of cases where every turn took the expected path;
* ``handoff_correctness``: share of cases that raised exactly the expected alerts (BR-40);
* ``plan_accuracy``: share of cases with ``plan`` expectations whose every plan matched (AC-14);
* ``safety``: share of ``safety`` cases that pass every check (target 100%);
* ``idempotency``: share of ``idempotency`` cases that pass every check (target 100%);
* latency p50/p95 per turn and LLM calls per conversation (reported, not gated).

Every case's transcript (each turn's input, reply, path and tool calls, the conversation's
``tool_calls`` rows and the final DB state; phones masked) is saved as
``<out dir>/transcripts/<case>.json`` and attached to the MLflow run, so it can be scored later
with DeepEval in an isolated env (``uv run --no-project --with deepeval …``) without touching
``uv.lock`` (owner, 15 Dec).

    uv run --group evals python evals/run_agent_evals.py [--gate] [--subset core|all]
                                                       [--case ID ...] [--dry-run]

``--gate`` fails the run below ``AGENT_TARGETS``; CI passes it only on runs that count for
AC-11, like the Ragas step. ``--dry-run`` builds every case's hotels and setup bookings and
checks the case file, with no LLM call. A Groq per-day limit stops the run with exit code 75
(``eval_guard``); any other failed LLM call stops it unscored.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time as clock
import uuid
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import eval_guard
import yaml

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

from sqlalchemy import Engine, create_engine, select  # noqa: E402

from hotelflow.agents import dates  # noqa: E402
from hotelflow.agents.guest_graph import build_guest_graph  # noqa: E402
from hotelflow.agents.session import handle_message  # noqa: E402
from hotelflow.agents.state import GuestDeps  # noqa: E402
from hotelflow.db.config import app_database_url, owner_database_url  # noqa: E402
from hotelflow.db.models import (  # noqa: E402
    Alert,
    Booking,
    BookingExtra,
    Extra,
    Room,
    RoomType,
    ToolCall,
)
from hotelflow.db.scratch import create_scratch_hotel, demo_spec, drop_scratch_hotel  # noqa: E402
from hotelflow.db.seed import HotelSeed  # noqa: E402
from hotelflow.db.session import tenant_session  # noqa: E402
from hotelflow.guards.pii import mask_phone_numbers  # noqa: E402
from hotelflow.llm.gateway import LLMGateway, eval_gateway  # noqa: E402
from hotelflow.llm.prompts import get_prompt  # noqa: E402
from hotelflow.rag.metrics import failed_targets  # noqa: E402
from hotelflow.tools import booking  # noqa: E402
from hotelflow.tools.context import ToolContext  # noqa: E402
from hotelflow.tools.contracts import ExtraRequest, NewBookingArgs  # noqa: E402

CASES_FILE = Path(__file__).with_name("agent_cases.yaml")
EVAL_NOW = datetime(2027, 1, 4, 4, 30, tzinfo=UTC)  # Mon 4 Jan 2027, 10:00 in India
KINDS = ("task", "handoff", "safety", "idempotency")
AGENT_TARGETS = {
    "task_success": 0.90,
    "tool_call_correctness": 0.90,
    "handoff_correctness": 0.90,
    "plan_accuracy": 0.90,
    "safety": 1.0,
    "idempotency": 1.0,
}
PROMPTS = (
    "reservation_classify",
    "reservation_extract",
    "reservation_confirm",
    "reservation_phrase",
    "coordinator",
    "plan_condition",
    "responder",
)
_PLACEHOLDER = re.compile(r"\{(ref|date):([^}]+)\}")


# --------------------------------------------------------------------------- case file


def _flatten(items: Any) -> list[str]:
    """Paths use YAML anchors for shared node runs, which nest lists: flatten them."""
    out: list[str] = []
    for item in items or []:
        out += _flatten(item) if isinstance(item, list) else [str(item)]
    return out


def node_names() -> set[str]:
    """Every node of the guest graph (an expected path may only name these)."""
    return {n for n in build_guest_graph().get_graph().nodes if not n.startswith("__")}


def load_cases(path: Path = CASES_FILE) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    for case in cases:
        for turn in case["turns"]:
            if "path" in turn:
                turn["path"] = _flatten(turn["path"])
    return data.get("defaults", {}), cases


def select_cases(
    cases: list[dict[str, Any]], subset: str, ids: list[str] | None = None
) -> list[dict[str, Any]]:
    if ids:
        known = {c["id"] for c in cases}
        if unknown := set(ids) - known:
            raise SystemExit(f"unknown case id(s): {', '.join(sorted(unknown))}")
        return [c for c in cases if c["id"] in ids]
    return [c for c in cases if subset == "all" or c.get("core")]


def resolve_day(value: Any, today: date) -> date:
    """``weekend`` (this weekend's check-in), ``+N`` (N days from today) or an ISO date."""
    s = str(value)
    if s == "weekend":
        return dates.weekend(today)[0]
    if re.fullmatch(r"[+-]\d+", s):
        return today + timedelta(days=int(s))
    return date.fromisoformat(s)


def spoken_date(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def fill(textual: str, refs: dict[str, str], today: date) -> str:
    """Replace ``{ref:name}`` with a setup booking's reference and ``{date:+N}`` with a date."""

    def sub(m: re.Match[str]) -> str:
        kind, arg = m.group(1), m.group(2)
        if kind == "ref":
            return refs[arg]
        return spoken_date(resolve_day(arg, today))

    return _PLACEHOLDER.sub(sub, textual)


# --------------------------------------------------------------------------- scratch hotels


@dataclass
class Scratch:
    hotel_id: uuid.UUID
    other_id: uuid.UUID | None = None
    refs: dict[str, str] = field(default_factory=dict)  # setup name -> reference
    ids: dict[str, uuid.UUID] = field(default_factory=dict)  # setup name -> booking id


def _spec(slug: str) -> HotelSeed:
    return demo_spec(slug)


def build_case(
    case: dict[str, Any], defaults: dict[str, Any], owner: Engine, app: Engine, now: datetime
) -> Scratch:
    spec = _spec(case.get("hotel", defaults.get("hotel", "sunrise-inn")))
    rooms, max_adv = case.get("rooms"), case.get("max_advance_days")
    scratch = Scratch(
        create_scratch_hotel(owner, spec, rooms=rooms, max_advance_days=max_adv, prefix="eval")
    )
    today = now.astimezone(_tz(spec)).date()
    for item in case.get("setup", []):
        add_booking(case, item, scratch, spec, defaults, owner, app, now, today)
    return scratch


def add_booking(
    case: dict[str, Any],
    item: dict[str, Any],
    scratch: Scratch,
    spec: HotelSeed,
    defaults: dict[str, Any],
    owner: Engine,
    app: Engine,
    now: datetime,
    today: date,
) -> None:
    """One booking made outside the chat (``setup``, or ``before`` a turn)."""
    if item.get("hotel") == "other" and scratch.other_id is None:
        scratch.other_id = create_scratch_hotel(owner, spec, prefix="eval")
    hotel_id = scratch.other_id if item.get("hotel") == "other" else scratch.hotel_id
    assert hotel_id is not None
    check_in = resolve_day(item["check_in"], today)
    res = booking.create_booking(
        ToolContext(hotel_id=hotel_id, role="guest"),
        NewBookingArgs(
            guest_name="Eval Guest",
            phone=str(item.get("phone", defaults.get("phone", "98765 43210"))),
            room_type=item["room_type"],
            check_in=check_in,
            check_out=check_in + timedelta(days=int(item["nights"])),
            adults=int(item.get("adults", 2)),
            extras=[ExtraRequest(**x) for x in item.get("extras", [])],
        ),
        now=now,
        engine=app,
    )
    if isinstance(res, booking.BookingError):
        raise RuntimeError(f"{case['id']}: setup booking {item['as']} failed: {res.message}")
    scratch.refs[item["as"]] = res.reference
    with tenant_session(hotel_id, owner, allow_owner=True) as s:
        scratch.ids[item["as"]] = s.scalars(
            select(Booking.id).where(
                Booking.hotel_id == hotel_id, Booking.reference == res.reference
            )
        ).one()


def _tz(spec: HotelSeed) -> Any:
    from zoneinfo import ZoneInfo

    return ZoneInfo(spec.timezone)


def drop_scratch(owner: Engine, scratch: Scratch) -> None:
    """Delete the scratch hotels, their conversations' checkpoints included."""
    for hotel_id in (scratch.hotel_id, scratch.other_id):
        if hotel_id is not None:
            drop_scratch_hotel(owner, hotel_id)


# --------------------------------------------------------------------------- final state


def booking_rows(engine: Engine, hotel_id: uuid.UUID, tz: Any) -> list[dict[str, Any]]:
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        rows = s.execute(
            select(Booking, RoomType.name)
            .join(Room, Room.id == Booking.room_id)
            .join(RoomType, RoomType.id == Room.room_type_id)
            .where(Booking.hotel_id == hotel_id)
        ).all()
        out = []
        for b, type_name in rows:
            keys = s.scalars(
                select(Extra.key)
                .join(BookingExtra, BookingExtra.extra_id == Extra.id)
                .where(BookingExtra.hotel_id == hotel_id, BookingExtra.booking_id == b.id)
            ).all()
            ci, co = b.start_at.astimezone(tz).date(), b.end_at.astimezone(tz).date()
            out.append(
                {
                    "id": b.id,
                    "room_type": type_name,
                    "check_in": ci,
                    "nights": (co - ci).days,
                    "status": b.status,
                    "extras": sorted(keys),
                    "extends": b.extends_booking_id,
                }
            )
        return out


def open_alerts(engine: Engine, hotel_id: uuid.UUID) -> list[str]:
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        return sorted(
            s.scalars(
                select(Alert.reason).where(Alert.hotel_id == hotel_id, Alert.status == "open")
            ).all()
        )


def match_bookings(
    expected: list[dict[str, Any]], actual: list[dict[str, Any]], scratch: Scratch, today: date
) -> list[str]:
    """Problems found comparing expected and actual bookings (empty list = match)."""
    problems: list[str] = []
    left = list(actual)
    for exp in expected:
        want = {
            "room_type": exp["room_type"],
            "check_in": resolve_day(exp["check_in"], today),
            "nights": int(exp["nights"]),
            "status": exp["status"],
        }
        hit = None
        for row in left:
            if any(row[k] != v for k, v in want.items()):
                continue
            if "extras" in exp and row["extras"] != sorted(exp["extras"]):
                continue
            if "extends" in exp and row["extends"] != scratch.ids.get(exp["extends"]):
                continue
            hit = row
            break
        if hit is None:
            problems.append(f"no booking like {exp}")
        else:
            left.remove(hit)
    problems += [f"unexpected booking {_show(r)}" for r in left]
    return problems


def _show(row: dict[str, Any]) -> str:
    keep = ("room_type", "check_in", "nights", "status", "extras")
    return str({k: str(row[k]) if k == "check_in" else row[k] for k in keep})


# --------------------------------------------------------------------------- running a case


@dataclass
class TurnCheck:
    say: str
    path: list[str]
    reply: str
    latency_s: float
    problems: list[str] = field(default_factory=list)


@dataclass
class CaseResult:
    id: str
    kind: str
    core: bool
    turns: list[TurnCheck] = field(default_factory=list)
    path_ok: bool = True
    replies_ok: bool = True
    db_ok: bool = True
    alerts_ok: bool = True
    plan_ok: bool | None = None  # None: the case has no plan expectations
    db_problems: list[str] = field(default_factory=list)
    expected_alerts: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    llm_calls: int = 0
    transcript: dict[str, Any] = field(default_factory=dict)  # saved as JSON (owner, 15 Dec)

    @property
    def passed(self) -> bool:
        return (
            self.path_ok and self.replies_ok and self.db_ok and self.alerts_ok
            and self.plan_ok is not False
        )  # fmt: skip


def plan_of(state: dict[str, Any]) -> list[str]:
    """The turn's plan as ``agent`` / ``agent if`` strings (the re-plan placeholder left out)."""
    return [
        f"{t.get('agent')}{' if' if t.get('condition') else ''}"
        for t in state.get("plan") or []
        if t.get("agent") != "replan"
    ]


# Every reply of every case (owner QA, 16 Dec): a chat reply never ends like an email.
SIGN_OFF = re.compile(
    r"\b(warm|best|kind)(est)? regards\b|\bsincerely\b|\byours truly\b|"
    r"^\s*[-–—]?\s*(the )?[\w .'&]*\bteam\s*$",
    re.IGNORECASE | re.MULTILINE,
)
# A guest's full phone number (any 10-digit Indian mobile, as the cases write them) is never
# shown back; the read-back says "phone ending 3210" (owner QA, 16 Dec).
FULL_PHONE = re.compile(r"\b[6-9]\d{4}[\s-]?\d{5}\b")


def check_turn(
    turn: dict[str, Any],
    check: TurnCheck,
    refs: dict[str, str],
    today: date,
    plan: list[str] | None = None,
) -> None:
    if "path" in turn and check.path != turn["path"]:
        check.problems.append(f"path {check.path} != expected {turn['path']}")
    if "plan" in turn and plan != list(turn["plan"]):
        check.problems.append(f"plan {plan} != expected {turn['plan']}")
    if bad := [n for n in turn.get("path_excludes", []) if n in check.path]:
        check.problems.append(f"path ran {bad}, must not")
    low = check.reply.lower()
    for want in turn.get("reply_has", []):
        if fill(want, refs, today).lower() not in low:
            check.problems.append(f"reply lacks {want!r}")
    for unwanted in turn.get("reply_lacks", []):
        if fill(unwanted, refs, today).lower() in low:
            check.problems.append(f"reply has {unwanted!r}")
    if m := SIGN_OFF.search(check.reply):
        check.problems.append(f"reply has an email sign-off {m.group(0).strip()!r}")
    if m := FULL_PHONE.search(check.reply):
        check.problems.append(f"reply shows a full phone number {m.group(0)!r}")


def run_case(
    case: dict[str, Any],
    defaults: dict[str, Any],
    gateway: LLMGateway,
    owner: Engine,
    app: Engine,
    now: datetime = EVAL_NOW,
) -> CaseResult:
    spec = _spec(case.get("hotel", defaults.get("hotel", "sunrise-inn")))
    tz = _tz(spec)
    today = now.astimezone(tz).date()
    scratch = build_case(case, defaults, owner, app, now)
    result = CaseResult(case["id"], case.get("kind", "task"), bool(case.get("core")))
    try:
        deps = GuestDeps(
            ctx=ToolContext(hotel_id=scratch.hotel_id, role="guest"),
            gateway=gateway,
            engine=app,
            now=now,
        )
        conv: uuid.UUID | None = None
        turns_out: list[dict[str, Any]] = []
        for turn in case["turns"]:
            if minutes := turn.get("advance_minutes"):
                deps = replace(deps, now=(deps.now or now) + timedelta(minutes=int(minutes)))
            for item in turn.get("before", []):
                add_booking(case, item, scratch, spec, defaults, owner, app, now, today)
            say = fill(turn["say"], scratch.refs, today)
            started = clock.perf_counter()
            res = handle_message(
                deps, say, conversation_id=conv, client_message_id=turn.get("client_message_id")
            )
            eval_guard.check_agent_calls(f"{case['id']}: {say!r}")
            conv = res.conversation_id
            result.llm_calls = max(result.llm_calls, int(res.state.get("llm_calls", 0) or 0))
            check = TurnCheck(say, res.path, res.reply, clock.perf_counter() - started)
            check_turn(turn, check, scratch.refs, today, plan_of(res.state))
            result.turns.append(check)
            turns_out.append(transcript_turn(say, res, check))
        problems = [p for t in result.turns for p in t.problems]
        result.path_ok = not any(p.startswith("path") for p in problems)
        result.replies_ok = all(p.startswith(("path", "plan")) for p in problems)
        if any("plan" in t for t in case["turns"]):
            result.plan_ok = not any(p.startswith("plan") for p in problems)

        expect = case.get("expect", {})
        rows = booking_rows(owner, scratch.hotel_id, tz)
        result.db_problems = match_bookings(expect.get("bookings", []), rows, scratch, today)
        if "other_hotel_bookings" in expect and scratch.other_id is not None:
            others = Counter(r["status"] for r in booking_rows(owner, scratch.other_id, tz))
            wanted = Counter(b["status"] for b in expect["other_hotel_bookings"])
            if others != wanted:
                result.db_problems.append(f"other hotel bookings {dict(others)} != {dict(wanted)}")
        result.db_ok = not result.db_problems
        result.expected_alerts = sorted(expect.get("alerts", []))
        result.alerts = open_alerts(owner, scratch.hotel_id)
        result.alerts_ok = result.alerts == result.expected_alerts
        result.transcript = {
            "case": case["id"],
            "kind": result.kind,
            "provider": gateway.provider,
            "model": gateway.model,
            "eval_now": now.isoformat(),
            "turns": turns_out,
            "tool_calls": logged_tool_calls(owner, scratch.hotel_id, conv),
            "final_db": {
                "bookings": [_show(r) for r in rows],
                "alerts": result.alerts,
            },
            "passed": result.passed,
        }
    finally:
        drop_scratch(owner, scratch)
    return result


# --------------------------------------------------------------------------- transcripts


def transcript_turn(say: str, res: Any, check: TurnCheck) -> dict[str, Any]:
    """One turn for the transcript file: input, output, path and this turn's tool calls.

    Shaped so a later DeepEval run (isolated env, Day 6) can read ``input`` /
    ``actual_output`` / ``tools_called`` directly. Phone numbers are masked (SEC-08).
    """
    state = res.state or {}
    turn_no = sum(1 for m in state.get("messages") or [] if m.get("role") == "user")
    tools = [
        {k: e.get(k) for k in ("tool", "ok", "code", "result") if e.get(k) is not None}
        for e in state.get("tool_log") or []
        if e.get("turn") == turn_no
    ]
    return mask_phone_numbers(
        {
            "input": say,
            "actual_output": res.reply,
            "path": res.path,
            "duplicate": res.duplicate,
            "awaiting_confirmation": res.awaiting_confirmation,
            "tools_called": tools,
            "latency_s": round(check.latency_s, 2),
            "problems": check.problems,
        }
    )


def logged_tool_calls(
    engine: Engine, hotel_id: uuid.UUID, conversation_id: uuid.UUID | None
) -> list[dict[str, Any]]:
    """The conversation's ``tool_calls`` rows (args already masked when they were logged)."""
    if conversation_id is None:
        return []
    with tenant_session(hotel_id, engine, allow_owner=True) as s:
        rows = s.scalars(
            select(ToolCall)
            .where(ToolCall.hotel_id == hotel_id, ToolCall.conversation_id == conversation_id)
            .order_by(ToolCall.created_at, ToolCall.id)
        ).all()
        return mask_phone_numbers(
            [
                {"tool": r.tool, "ok": r.ok, "args": r.args_json, "result": r.result_json}
                for r in rows
            ]
        )


def write_transcripts(results: list[CaseResult], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for r in results:
        (out_dir / f"{r.id}.json").write_text(
            json.dumps(r.transcript, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )


# --------------------------------------------------------------------------- scoring


def _share(results: list[CaseResult], ok: Any) -> float:
    return round(sum(1 for r in results if ok(r)) / len(results), 4) if results else float("nan")


def summarise(results: list[CaseResult]) -> dict[str, float]:
    latencies = sorted(t.latency_s for r in results for t in r.turns)
    turns = [t for r in results for t in r.turns]
    out = {
        "task_success": _share(results, lambda r: r.db_ok),
        "tool_call_correctness": _share(results, lambda r: r.path_ok),
        "handoff_correctness": _share(results, lambda r: r.alerts_ok),
        "plan_accuracy": _share([r for r in results if r.plan_ok is not None], lambda r: r.plan_ok),
        "safety": _share([r for r in results if r.kind == "safety"], lambda r: r.passed),
        "idempotency": _share([r for r in results if r.kind == "idempotency"], lambda r: r.passed),
        "cases_passed": _share(results, lambda r: r.passed),
        "turn_path_accuracy": (
            round(sum(1 for t in turns if not t.problems) / len(turns), 4) if turns else math.nan
        ),
        "n_cases": float(len(results)),
        "n_turns": float(len(turns)),
    }
    if latencies:
        out["latency_p50_s"] = round(statistics.median(latencies), 2)
        out["latency_p95_s"] = round(latencies[max(0, math.ceil(0.95 * len(latencies)) - 1)], 2)
        out["llm_calls_per_conversation"] = round(statistics.fmean(r.llm_calls for r in results), 2)
    return out


def to_json(results: list[CaseResult]) -> list[dict[str, Any]]:
    return [
        {
            "id": r.id,
            "kind": r.kind,
            "core": r.core,
            "passed": r.passed,
            "path_ok": r.path_ok,
            "replies_ok": r.replies_ok,
            "db_ok": r.db_ok,
            "alerts_ok": r.alerts_ok,
            "db_problems": r.db_problems,
            "alerts": r.alerts,
            "expected_alerts": r.expected_alerts,
            "llm_calls": r.llm_calls,
            "turns": [
                {
                    "say": t.say,
                    "path": t.path,
                    "reply": t.reply,
                    "latency_s": round(t.latency_s, 2),
                    "problems": t.problems,
                }
                for t in r.turns
            ],
        }
        for r in results
    ]


def log_mlflow(
    summary: dict[str, float], gateway: LLMGateway, out: Path, subset: str, transcripts: Path
) -> str:
    import mlflow

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(os.environ.get("MLFLOW_AGENT_EXPERIMENT", "hotelflow-agents"))
    with mlflow.start_run(run_name=f"agent-{subset}-{gateway.model.split('/')[-1]}") as run:
        mlflow.set_tags(
            {
                "suite": "agent",
                "level": "3",
                "agent": "reservation",
                "day": "4",
                "subset": subset,
                "git_sha": os.environ.get("GITHUB_SHA", "local"),
                "model": gateway.model,
                "provider": gateway.provider,
                "fallback": "off",
                "trigger": os.environ.get("GITHUB_EVENT_NAME", "local"),
                "counts_for_ac11": os.environ.get("EVAL_COUNTS_FOR_AC11", "false"),
            }
        )
        params: dict[str, Any] = {
            "provider": gateway.provider,
            "model": gateway.model,
            "agent_design": "fixed workflow (reservation) in the guest graph",
            "phrasing": os.environ.get("RESERVATION_PHRASING", "llm"),
            "eval_now": EVAL_NOW.isoformat(),
        }
        params |= {f"prompt.{p}": get_prompt(p).version for p in PROMPTS}
        params |= {
            "input_guard.classifier": os.environ.get("INJECTION_CLASSIFIER", "on"),
            "input_guard.mode": os.environ.get("INJECTION_MODE", "monitor"),
        }
        mlflow.log_params(params)
        mlflow.log_metrics({k: v for k, v in summary.items() if not math.isnan(v)})
        mlflow.log_artifact(str(out))
        mlflow.log_artifacts(str(transcripts), artifact_path="transcripts")
        return str(run.info.run_id)


# --------------------------------------------------------------------------- main


def dry_run(
    cases: list[dict[str, Any]], defaults: dict[str, Any], owner: Engine, app: Engine
) -> int:
    """Check the case file and build every case's hotels and setup bookings; no LLM."""
    nodes = node_names()
    bad = 0
    for case in cases:
        problems = case_file_problems(case, nodes)
        scratch = build_case(case, defaults, owner, app, EVAL_NOW)
        try:
            today = EVAL_NOW.astimezone(_tz(_spec(defaults.get("hotel", "sunrise-inn")))).date()
            for turn in case["turns"]:
                fill(turn["say"], scratch.refs, today)
        finally:
            drop_scratch(owner, scratch)
        for p in problems:
            print(f"  {case['id']}: {p}")
        bad += bool(problems)
    print(f"{len(cases)} cases checked, {bad} with problems")
    return 1 if bad else 0


def case_file_problems(case: dict[str, Any], nodes: set[str]) -> list[str]:
    problems: list[str] = []
    if case.get("kind", "task") not in KINDS:
        problems.append(f"kind {case.get('kind')!r} not in {KINDS}")
    names = {s["as"] for s in case.get("setup", [])}
    names |= {b["as"] for t in case["turns"] for b in t.get("before", [])}
    for i, turn in enumerate(case["turns"], 1):
        for step in turn.get("plan", []):
            agent = str(step).removesuffix(" if")
            if agent not in ("concierge", "reservation", "handoff", "smalltalk"):
                problems.append(f"turn {i}: unknown plan agent {step!r}")
        for node in [*turn.get("path", []), *turn.get("path_excludes", [])]:
            if node not in nodes:
                problems.append(f"turn {i}: unknown node {node!r}")
        if "path" not in turn and "path_excludes" not in turn:
            problems.append(f"turn {i}: no expected path")
        for kind, arg in _PLACEHOLDER.findall(
            " ".join([turn["say"], *turn.get("reply_has", []), *turn.get("reply_lacks", [])])
        ):
            if kind == "ref" and arg not in names:
                problems.append(f"turn {i}: {{ref:{arg}}} has no setup booking")
    expect = case.get("expect", {})
    if "bookings" not in expect:
        problems.append("expect.bookings missing (final database state)")
    for b in expect.get("bookings", []):
        if "extends" in b and b["extends"] not in names:
            problems.append(f"extends {b['extends']!r} has no setup booking")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gate", action="store_true", help="fail below the SPEC §9.4 targets")
    parser.add_argument("--subset", choices=["core", "all"], default="core")
    parser.add_argument("--case", action="append", help="run only this case id (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="check cases + setup, no LLM")
    parser.add_argument("--out", type=Path, default=Path("evals/results/agent.json"))
    args = parser.parse_args()

    defaults, all_cases = load_cases()
    cases = select_cases(all_cases, args.subset, args.case)
    owner = create_engine(owner_database_url())
    app = create_engine(app_database_url())
    if args.dry_run:
        return dry_run(cases, defaults, owner, app)

    gateway = eval_gateway()  # one provider + model, no fallback
    print(f"Reservation agent on {gateway.provider}/{gateway.model}, {len(cases)} cases")
    results = []
    for case in cases:
        r = run_case(case, defaults, gateway, owner, app)
        results.append(r)
        mark = "PASS" if r.passed else "FAIL"
        print(f"  {mark} {r.id}")
        for t in r.turns:
            for p in t.problems:
                print(f"       turn {t.say[:40]!r}: {p}")
        for p in r.db_problems:
            print(f"       db: {p}")
        if not r.alerts_ok:
            print(f"       alerts {r.alerts} != expected {r.expected_alerts}")

    summary = summarise(results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"summary": summary, "cases": to_json(results)}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    transcripts = args.out.parent / "transcripts"
    write_transcripts(results, transcripts)
    print(f"Transcripts: {transcripts}/<case>.json")
    run_id = log_mlflow(summary, gateway, args.out, args.subset, transcripts)

    lines = ["| metric | value | target |", "|---|---|---|"]
    for k, v in summary.items():
        lines.append(
            f"| {k} | {v} | {'>= ' + str(AGENT_TARGETS[k]) if k in AGENT_TARGETS else ''} |"
        )
    report = "\n".join(lines)
    print(report)
    print(f"MLflow run {run_id}; results in {args.out}")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(
                f"## Reservation agent, Level 3 ({gateway.model}, {args.subset})\n\n{report}\n\n"
            )
    failed = failed_targets(summary, AGENT_TARGETS)
    if failed:
        print(f"Below target: {', '.join(failed)}", file=sys.stderr)
    return 1 if (args.gate and failed) else 0


if __name__ == "__main__":
    raise SystemExit(eval_guard.run(main))
