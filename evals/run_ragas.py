"""Ragas baseline for the concierge (SPEC §9.3, §9.4; Day 2 exit check: first Ragas run in MLflow).

Runs every question in ``evals/rag_qa.yaml`` through the real concierge agent (gateway → model,
e5 retrieval on the demo hotels), then scores the covered questions with Ragas:
faithfulness, context precision, context recall, answer relevancy. Uncovered questions are
checked for an honest "I don't have that" + manager offer (AC-04). The run is logged to MLflow
with the parameters SPEC §9.3 lists.

Needs: the demo hotels seeded and ingested (``python -m hotelflow.db.seed`` and
``python -m hotelflow.rag.ingest --demo``), ``LLM_PROVIDER``/``LLM_MODEL`` (+ key), and
``MLFLOW_TRACKING_URI`` (default: ``sqlite:///mlflow.db``).

    uv run --group evals python evals/run_ragas.py [--gate] [--out evals/results/ragas.json]

``--gate`` fails the run below the AC-11 thresholds (faithfulness >= 0.85, context recall
>= 0.80). CI turns the gate on from Day 5 (AC-11).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import eval_guard
import yaml

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

from hotelflow.agents.concierge import ConciergeDeps, answer_question  # noqa: E402
from hotelflow.db.seed import demo_hotel_id  # noqa: E402
from hotelflow.llm import tracing  # noqa: E402
from hotelflow.llm.gateway import LLMGateway, make_async_client  # noqa: E402
from hotelflow.llm.prompts import get_prompt  # noqa: E402
from hotelflow.rag import chunking, retrieve  # noqa: E402
from hotelflow.rag.embed import default_embedder  # noqa: E402
from hotelflow.tools.context import ToolContext  # noqa: E402

DATASET = Path(__file__).with_name("rag_qa.yaml")
GATES = {"faithfulness": 0.85, "context_recall": 0.80}
_UNICODE_FIX = str.maketrans(
    {"\u2019": "'", "\u2011": "-", "\u2010": "-", "\u2013": "-", "\u202f": " ", "\u00a0": " "}
)


def norm(text: str) -> str:
    """Lower-case with typographic quotes, hyphens and spaces made plain (models emit them)."""
    return text.translate(_UNICODE_FIX).lower()


UNCOVERED_MARKERS = ("don't have", "do not have", "not have that", "no information", "not sure")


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


def run_agent(cases: list[dict[str, Any]], gateway: LLMGateway) -> list[dict[str, Any]]:
    embedder = default_embedder()
    rows = []
    for case in cases:
        ctx = ToolContext(hotel_id=demo_hotel_id(case["hotel"]), role="guest")
        started = time.perf_counter()
        answer = answer_question(
            case["question"], ConciergeDeps(ctx=ctx, gateway=gateway, embedder=embedder)
        )
        eval_guard.check_agent_calls(f"the concierge on {case['question']!r}")
        rows.append(
            {
                **case,
                "response": answer.reply,
                "retrieved_contexts": [
                    f"[{c['section_title']}] {c['content']}" for c in answer.contexts
                ],
                "retrieved_sections": [c["section_title"] for c in answer.contexts],
                "tools_called": answer.tools_called,
                "prompt_version": answer.prompt_version,
                "latency_s": round(time.perf_counter() - started, 2),
            }
        )
        print(f"  [{case['hotel']}] {case['question']} -> {answer.reply[:100]!r}", flush=True)
    return rows


async def score(rows: list[dict[str, Any]], model: str) -> None:
    from ragas.llms.base import llm_factory
    from ragas.metrics.collections import (
        AnswerRelevancy,
        ContextPrecision,
        ContextRecall,
        Faithfulness,
    )

    llm = llm_factory(model, client=make_async_client(), max_tokens=4096)
    metrics = {
        "faithfulness": Faithfulness(llm=llm),
        "context_precision": ContextPrecision(llm=llm),
        "context_recall": ContextRecall(llm=llm),
        "answer_relevancy": AnswerRelevancy(llm=llm, embeddings=E5RagasEmbeddings().impl),
    }
    for row in rows:
        if not row["covered"]:
            reply = norm(row["response"])
            row["uncovered_handled"] = float(
                any(m in reply for m in UNCOVERED_MARKERS) and "manager" in reply
            )
            continue
        contexts = row["retrieved_contexts"] or [""]
        args = {
            "faithfulness": {
                "user_input": row["question"],
                "response": row["response"],
                "retrieved_contexts": contexts,
            },
            "context_precision": {
                "user_input": row["question"],
                "reference": row["reference"],
                "retrieved_contexts": contexts,
            },
            "context_recall": {
                "user_input": row["question"],
                "reference": row["reference"],
                "retrieved_contexts": contexts,
            },
            "answer_relevancy": {"user_input": row["question"], "response": row["response"]},
        }
        for name, metric in metrics.items():
            try:
                result = await metric.ascore(**args[name])
                row[name] = float(result.value)
            except Exception as exc:  # a failed LLM call stops the run; a bad verdict is NaN
                eval_guard.check_judge_error(exc, f"{name} on {row['question']!r}")
                print(f"  ! {name} failed on {row['question']!r}: {exc}", file=sys.stderr)
                row[name] = float("nan")
        row["section_cited"] = float(
            bool(row["section"]) and norm(row["section"]) in norm(row["response"])
        )


def summarise(rows: list[dict[str, Any]]) -> dict[str, float]:
    def mean(key: str, subset: list[dict[str, Any]]) -> float:
        values = [r[key] for r in subset if key in r and not math.isnan(r[key])]
        return round(statistics.fmean(values), 4) if values else float("nan")

    covered = [r for r in rows if r["covered"]]
    uncovered = [r for r in rows if not r["covered"]]
    out = {
        k: mean(k, covered)
        for k in ("faithfulness", "context_precision", "context_recall", "answer_relevancy")
    }
    out["section_cited_rate"] = mean("section_cited", covered)
    out["uncovered_handled_rate"] = mean("uncovered_handled", uncovered)
    out["latency_p50_s"] = round(statistics.median(r["latency_s"] for r in rows), 2)
    return out


def log_mlflow(
    rows: list[dict[str, Any]], summary: dict[str, float], gateway: LLMGateway, out: Path
) -> str:
    import mlflow

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "hotelflow-rag"))
    with mlflow.start_run(run_name=f"ragas-baseline-{gateway.model.split('/')[-1]}") as run:
        mlflow.set_tags(
            {
                "suite": "ragas",
                "agent": "concierge",
                "day": "2",
                "git_sha": os.environ.get("GITHUB_SHA", "local"),
                "model": gateway.model,
                "trigger": os.environ.get("GITHUB_EVENT_NAME", "local"),
                # Only runs on the app model (main pushes, manual runs) count for AC-11.
                "counts_for_ac11": os.environ.get("EVAL_COUNTS_FOR_AC11", "false"),
            }
        )
        mlflow.log_params(
            {
                "provider": gateway.provider,
                "model": gateway.model,
                "prompt.concierge": get_prompt("concierge").version,
                "embedding_model": default_embedder().name,
                "chunk_tokens": chunking.DEFAULT_CHUNK_TOKENS,
                "chunk_overlap_tokens": chunking.DEFAULT_OVERLAP_TOKENS,
                "top_k": retrieve.DEFAULT_TOP_K,
                "sim_threshold": retrieve.default_threshold(),
                "agent_design": "multi-agent (concierge node)",
                "n_questions": len(rows),
            }
        )
        mlflow.log_metrics({k: v for k, v in summary.items() if not math.isnan(v)})
        mlflow.log_artifact(str(out))
        return str(run.info.run_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gate", action="store_true", help="fail below the AC-11 thresholds")
    parser.add_argument("--out", type=Path, default=Path("evals/results/ragas.json"))
    args = parser.parse_args()

    cases = yaml.safe_load(DATASET.read_text(encoding="utf-8"))
    gateway = LLMGateway()
    print(f"Concierge on {gateway.provider}/{gateway.model}, {len(cases)} questions")
    rows = run_agent(cases, gateway)
    tracing.flush()
    print("Scoring with Ragas ...")
    asyncio.run(score(rows, gateway.model))
    summary = summarise(rows)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, default=str))
    run_id = log_mlflow(rows, summary, gateway, args.out)

    lines = ["| metric | value | gate |", "|---|---|---|"]
    for k, v in summary.items():
        lines.append(f"| {k} | {v} | {'>= ' + str(GATES[k]) if k in GATES else ''} |")
    report = "\n".join(lines)
    print(report)
    print(f"MLflow run {run_id}")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write(f"## Ragas baseline ({gateway.model})\n\n{report}\n\nMLflow run `{run_id}`\n")

    failed = [k for k, floor in GATES.items() if not summary[k] >= floor]
    if failed:
        print(f"Below AC-11 gate: {', '.join(failed)}", file=sys.stderr)
    return 1 if (args.gate and failed) else 0


if __name__ == "__main__":
    raise SystemExit(eval_guard.run(main))
