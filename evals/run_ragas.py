"""Level 1–2 RAG evals with Ragas (SPEC §9.3, §9.4; AC-04, AC-11 RAG part).

Runs questions of ``evals/rag_qa.yaml`` through the real concierge agent (gateway → model, e5
retrieval on the demo hotels), then scores them:

* **Level 1** (covered questions): context recall (Ragas). Hit rate, MRR and section precision
  need no LLM and come from ``run_retrieval.py``.
* **Level 1** (``not_covered`` questions): no-answer accuracy: nothing passed the threshold or
  the reply says it doesn't know and offers the manager (``hotelflow.rag.metrics``).
* **Level 2** (covered questions): faithfulness and answer relevancy (Ragas), answer
  correctness against the reference (Ragas ``AnswerAccuracy``: an LLM judge with a fixed
  0 / 2 / 4 rubric, averaged over two judgements), citation check (the reply names a section
  that was retrieved).

``--subset core`` (CI default) scores the ``core: true`` covered questions plus every
``not_covered`` one, to stay inside the free daily quota; ``--subset all`` scores every
question (the AC-11 run). The run is logged to MLflow with the parameters SPEC §9.3 lists.

**One provider, no fallback** (owner, 15 Dec): the agent runs on ``EVAL_PROVIDER``/``EVAL_MODEL``
and the judge on ``JUDGE_PROVIDER``/``JUDGE_MODEL`` (each defaults to the first entry of
``LLM_PROVIDERS``). Both are throttled per provider (``LLM_RPM_<PROVIDER>``).

**Resumable** (owner, 15 Dec): each question's answer + contexts and each metric score are
written to ``<state dir>/<question id>.json`` as soon as they exist. A re-run with the same
subset, provider, model, judge and concierge prompt version skips finished work, so a run
stopped by a quota (exit 75) or a crash continues where it stopped. ``--fresh`` starts over.

Needs: the demo hotels seeded and ingested (``python -m hotelflow.db.seed`` and
``python -m hotelflow.rag.ingest --demo``), the provider key(s), and ``MLFLOW_TRACKING_URI``
(default: ``sqlite:///mlflow.db``).

    uv run --group evals python evals/run_ragas.py [--gate] [--subset core|all] [--limit N]
                                                  [--state-dir DIR] [--fresh]

``--gate`` fails the run below the SPEC §9.4 targets in ``hotelflow.rag.metrics.LLM_TARGETS``.
CI passes it only on runs that count for AC-11 (the app model; docs/decisions.md).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import eval_guard

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

from hotelflow.agents.concierge import ConciergeDeps, answer_question  # noqa: E402
from hotelflow.db.seed import demo_hotel_id  # noqa: E402
from hotelflow.llm import tracing  # noqa: E402
from hotelflow.llm.gateway import (  # noqa: E402
    LLMGateway,
    eval_gateway,
    eval_provider,
    judge_provider,
    make_async_client,
)
from hotelflow.llm.prompts import get_prompt  # noqa: E402
from hotelflow.rag import chunking, retrieve  # noqa: E402
from hotelflow.rag.embed import default_embedder  # noqa: E402
from hotelflow.rag.metrics import (  # noqa: E402
    DB_CONTEXTS,
    LLM_TARGETS,
    QACase,
    citation_score,
    failed_targets,
    load_cases,
    no_answer_handled,
)
from hotelflow.tools.context import ToolContext  # noqa: E402

DATASET = Path(__file__).with_name("rag_qa.yaml")
RAGAS_METRICS = ("faithfulness", "context_recall", "answer_relevancy", "answer_correctness")


def select_cases(subset: str, limit: int | None) -> list[QACase]:
    """Covered questions of the subset, plus every not-covered one (no Ragas cost)."""
    every = load_cases(DATASET)
    covered = [c for c in every if not c.not_covered and (subset == "all" or c.core)]
    chosen = covered + [c for c in every if c.not_covered]
    return chosen[:limit] if limit else chosen


class E5RagasEmbeddings:
    """Ragas embeddings adapter over our local e5 model (answer relevancy compares questions)."""

    def __init__(self) -> None:
        from ragas.embeddings.base import BaseRagasEmbedding

        emb = default_embedder()

        class _Adapter(BaseRagasEmbedding):
            def embed_text(self, text: str, **_: Any) -> list[float]:
                return emb.embed_query(text)

            async def aembed_text(self, text: str, **_: Any) -> list[float]:
                return emb.embed_query(text)

        self.impl = _Adapter()


def question_id(case: QACase) -> str:
    return hashlib.sha256(f"{case.hotel}\n{case.question}".encode()).hexdigest()[:12]


def run_key(subset: str, gateway: LLMGateway, judge: tuple[str, str], prompt_version: str) -> str:
    """Which finished work a re-run may reuse: same subset, agent, judge and prompt."""
    raw = (
        f"{subset}-{gateway.provider}-{gateway.model}-judge-{judge[0]}-{judge[1]}-{prompt_version}"
    )
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", raw)


class RunState:
    """One JSON file per question; written (atomically) after every answer and every score."""

    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, qid: str) -> Path:
        return self.dir / f"{qid}.json"

    def load(self, qid: str) -> dict[str, Any] | None:
        path = self.path(qid)
        if not path.exists():
            return None
        row = json.loads(path.read_text(encoding="utf-8"))
        # A judge verdict that could not be parsed is stored as null: done, scored as NaN.
        for key in (*RAGAS_METRICS, "context_precision"):
            if key in row and row[key] is None:
                row[key] = float("nan")
        return dict(row)

    def save(self, row: dict[str, Any]) -> None:
        clean = {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in row.items()}
        tmp = self.path(row["id"]).with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, indent=2, default=str), encoding="utf-8")
        tmp.replace(self.path(row["id"]))


def run_agent(cases: list[QACase], gateway: LLMGateway, state: RunState) -> list[dict[str, Any]]:
    embedder = default_embedder()
    rows = []
    for case in cases:
        qid = question_id(case)
        if (done := state.load(qid)) is not None:
            rows.append(done)
            continue
        ctx = ToolContext(hotel_id=demo_hotel_id(case.hotel), role="guest")
        started = time.perf_counter()
        answer = answer_question(
            case.question, ConciergeDeps(ctx=ctx, gateway=gateway, embedder=embedder)
        )
        eval_guard.check_agent_calls(f"the concierge on {case.question!r}")
        row = {
            "id": qid,
            "hotel": case.hotel,
            "question": case.question,
            "sections": list(case.sections),
            "reference": case.reference,
            "not_covered": case.not_covered,
            "response": answer.reply,
            "retrieved_contexts": [
                f"[{c['section_title']}] {c['content']}" for c in answer.contexts
            ],
            "retrieved_sections": [c["section_title"] for c in answer.contexts],
            "tools_called": answer.tools_called,
            "prompt_version": answer.prompt_version,
            "provider": gateway.last_route.provider if gateway.last_route else gateway.provider,
            "latency_s": round(time.perf_counter() - started, 2),
        }
        state.save(row)
        rows.append(row)
        print(f"  [{case.hotel}] {case.question} -> {answer.reply[:100]!r}", flush=True)
    return rows


async def score(
    rows: list[dict[str, Any]],
    judge: tuple[str, str],
    state: RunState,
    *,
    with_precision: bool,
) -> None:
    from ragas.llms.base import llm_factory
    from ragas.metrics.collections import (
        AnswerAccuracy,
        AnswerRelevancy,
        ContextPrecision,
        ContextRecall,
        Faithfulness,
    )

    provider, model = judge
    client = make_async_client(provider, throttle=True)  # type: ignore[arg-type]
    llm = llm_factory(model, client=client, max_tokens=4096)
    metrics: dict[str, Any] = {
        "faithfulness": Faithfulness(llm=llm),
        "context_recall": ContextRecall(llm=llm),
        "answer_relevancy": AnswerRelevancy(llm=llm, embeddings=E5RagasEmbeddings().impl),
        "answer_correctness": AnswerAccuracy(llm=llm),
    }
    if with_precision:  # per-passage LLM calls: the costliest metric, off by default
        metrics["context_precision"] = ContextPrecision(llm=llm)
    for row in rows:
        apply_code_checks(row)
        state.save(row)
        if row["not_covered"]:
            continue
        contexts = row["retrieved_contexts"] or [""]
        q, resp, ref = row["question"], row["response"], row["reference"]
        args = {
            "faithfulness": {"user_input": q, "response": resp, "retrieved_contexts": contexts},
            "context_precision": {
                "user_input": q,
                "reference": ref,
                "retrieved_contexts": contexts,
            },
            "context_recall": {"user_input": q, "reference": ref, "retrieved_contexts": contexts},
            "answer_relevancy": {"user_input": q, "response": resp},
            "answer_correctness": {"user_input": q, "response": resp, "reference": ref},
        }
        for name, metric in metrics.items():
            if name in row:  # scored by an earlier (stopped) run
                continue
            try:
                result = await metric.ascore(**args[name])
                row[name] = float(result.value)
            except Exception as exc:  # a failed LLM call stops the run; a bad verdict is NaN
                eval_guard.check_judge_error(exc, f"{name} on {q!r}")
                print(f"  ! {name} failed on {q!r}: {exc}", file=sys.stderr)
                row[name] = float("nan")
            state.save(row)


def apply_code_checks(row: dict[str, Any]) -> None:
    """The checks that need no LLM: no-answer (not covered) and the citation rule (covered)."""
    doc_sections = [s for s in row["retrieved_sections"] if s not in DB_CONTEXTS]
    if row["not_covered"]:
        row["no_answer"] = float(no_answer_handled(row["response"], doc_sections))
        return
    cited = citation_score(row["response"], row["retrieved_sections"])
    row.pop("cited", None)
    row["db_only"] = cited is None
    if cited is not None:
        row["cited"] = cited


def summarise(rows: list[dict[str, Any]]) -> dict[str, float]:
    def mean(key: str, subset: list[dict[str, Any]]) -> float:
        values = [r[key] for r in subset if key in r and not math.isnan(r[key])]
        return round(statistics.fmean(values), 4) if values else float("nan")

    covered = [r for r in rows if not r["not_covered"]]
    uncovered = [r for r in rows if r["not_covered"]]
    out = {k: mean(k, covered) for k in (*RAGAS_METRICS, "context_precision")}
    out["citation_rate"] = mean("cited", covered)  # DB-only answers are left out
    out["n_db_only"] = float(sum(1 for r in covered if r.get("db_only")))
    out["no_answer_accuracy"] = mean("no_answer", uncovered)
    out["latency_p50_s"] = round(statistics.median(r["latency_s"] for r in rows), 2)
    out["n_covered"] = float(len(covered))
    out["n_not_covered"] = float(len(uncovered))
    return {k: v for k, v in out.items() if not (k == "context_precision" and math.isnan(v))}


def log_mlflow(
    rows: list[dict[str, Any]],
    summary: dict[str, float],
    gateway: LLMGateway,
    judge: tuple[str, str],
    out: Path,
    subset: str,
) -> str:
    import mlflow

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "hotelflow-rag"))
    with mlflow.start_run(run_name=f"ragas-{subset}-{gateway.model.split('/')[-1]}") as run:
        mlflow.set_tags(
            {
                "suite": "ragas",
                "level": "1-2",
                "agent": "concierge",
                "day": "3",
                "subset": subset,
                "git_sha": os.environ.get("GITHUB_SHA", "local"),
                "model": gateway.model,
                "provider": gateway.provider,
                "judge_provider": judge[0],
                "judge_model": judge[1],
                "fallback": "off",
                "trigger": os.environ.get("GITHUB_EVENT_NAME", "local"),
                # Only runs on the app model (main pushes, manual runs) count for AC-11.
                "counts_for_ac11": os.environ.get("EVAL_COUNTS_FOR_AC11", "false"),
            }
        )
        mlflow.log_params(
            {
                "provider": gateway.provider,
                "model": gateway.model,
                "judge_provider": judge[0],
                "judge_model": judge[1],
                "prompt.concierge": get_prompt("concierge").version,
                "embedding_model": default_embedder().name,
                "chunk_tokens": chunking.DEFAULT_CHUNK_TOKENS,
                "chunk_overlap_tokens": chunking.DEFAULT_OVERLAP_TOKENS,
                "top_k": retrieve.DEFAULT_TOP_K,
                "sim_threshold": retrieve.default_threshold(),
                "topic_filter": True,
                "agent_design": "multi-agent (concierge node)",
                "n_questions": len(rows),
            }
        )
        mlflow.log_metrics({k: v for k, v in summary.items() if not math.isnan(v)})
        mlflow.log_artifact(str(out))
        return str(run.info.run_id)


def recompute(path: Path) -> int:
    """Re-apply the no-LLM checks to a saved run (e.g. after the 15 Dec citation rule) and
    rewrite its summary. Judge scores are kept as they were; no model is called."""
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["rows"]
    for row in rows:
        apply_code_checks(row)
    summary = summarise(rows)
    data["summary"] = summary
    data["recomputed"] = "code checks re-applied (citation rule v2.1); judge scores unchanged"
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    for k, v in summary.items():
        print(f"{k}: {v}")
    import mlflow

    provider, model = eval_provider()
    judge = judge_provider()
    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "hotelflow-rag"))
    with mlflow.start_run(run_name=f"ragas-recomputed-{model.split('/')[-1]}") as run:
        mlflow.set_tags(
            {
                "suite": "ragas",
                "recomputed_from": str(path),
                "provider": provider,
                "model": model,
                "judge_provider": judge[0],
                "judge_model": judge[1],
                "fallback": "off",
                "counts_for_ac11": os.environ.get("EVAL_COUNTS_FOR_AC11", "false"),
            }
        )
        mlflow.log_metrics({k: v for k, v in summary.items() if not math.isnan(v)})
        mlflow.log_artifact(str(path))
        print(f"MLflow run {run.info.run_id}")
    failed = failed_targets(summary, LLM_TARGETS)
    if failed:
        print(f"Below the SPEC §9.4 targets: {', '.join(failed)}", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gate", action="store_true", help="fail below the SPEC §9.4 targets")
    parser.add_argument("--subset", choices=["core", "all"], default="core")
    parser.add_argument("--limit", type=int, default=None, help="first N questions (smoke)")
    parser.add_argument("--with-precision", action="store_true", help="add Ragas precision")
    parser.add_argument("--out", type=Path, default=Path("evals/results/ragas.json"))
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path("evals/results/ragas_state"),
        help="where answers and scores are saved as they finish (a re-run resumes)",
    )
    parser.add_argument("--fresh", action="store_true", help="ignore saved work, start over")
    parser.add_argument(
        "--recompute",
        type=Path,
        default=None,
        help="re-apply the code checks (citation rule, no-answer) to a saved results file; no LLM",
    )
    args = parser.parse_args()
    if args.recompute is not None:
        return recompute(args.recompute)

    cases = select_cases(args.subset, args.limit)
    gateway = eval_gateway()  # exactly one provider + model, no fallback
    judge = judge_provider()
    prompt_version = get_prompt("concierge").version
    state_dir = args.state_dir / run_key(args.subset, gateway, judge, prompt_version)
    if args.fresh and state_dir.exists():
        shutil.rmtree(state_dir)
    state = RunState(state_dir)
    print(
        f"Concierge on {gateway.provider}/{gateway.model}, judge {judge[0]}/{judge[1]}, "
        f"{len(cases)} questions ({args.subset}); state in {state_dir}"
    )
    rows = run_agent(cases, gateway, state)
    tracing.flush()
    print("Scoring with Ragas ...")
    asyncio.run(score(rows, judge, state, with_precision=args.with_precision))
    summary = summarise(rows)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, default=str))
    run_id = log_mlflow(rows, summary, gateway, judge, args.out, args.subset)

    lines = ["| metric | value | target |", "|---|---|---|"]
    for k, v in summary.items():
        lines.append(f"| {k} | {v} | {'>= ' + str(LLM_TARGETS[k]) if k in LLM_TARGETS else ''} |")
    report = "\n".join(lines)
    print(report)
    print(f"MLflow run {run_id}")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write(
                f"## Ragas Level 1-2 ({gateway.provider}/{gateway.model}, {args.subset}; "
                f"judge {judge[0]}/{judge[1]})\n\n{report}\n\nMLflow run `{run_id}`\n"
            )

    failed = failed_targets(summary, LLM_TARGETS)
    if failed:
        print(f"Below the SPEC §9.4 targets: {', '.join(failed)}", file=sys.stderr)
    return 1 if (args.gate and failed) else 0


if __name__ == "__main__":
    raise SystemExit(eval_guard.run(main))
