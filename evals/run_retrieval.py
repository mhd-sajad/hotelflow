"""Level 1 retrieval eval (SPEC §9.4, AC-11 RAG part, AC-17): no LLM, real e5 embeddings.

Runs every question of ``evals/rag_qa.yaml`` through :func:`hotelflow.rag.retrieve.retrieve`
on the two demo hotels and scores it against the expected sections: hit rate @5, MRR, section
precision @5, and how often nothing passes the threshold for ``not_covered`` questions
(``hotelflow.rag.metrics``; informational: the gated no-answer accuracy also counts the agent
saying it doesn't know, so ``run_ragas.py`` scores it). It runs twice, with the §7.2
topic filter on and off (the MLflow experiment of SPEC §7.2 / §9.3); the gate applies to the
app setting (filter on). Context recall needs an LLM judge and is scored by ``run_ragas.py``.

Needs the demo hotels seeded and ingested (``python -m hotelflow.db.seed`` and
``python -m hotelflow.rag.ingest --demo``) and ``MLFLOW_TRACKING_URI`` (default
``sqlite:///mlflow.db``). Free to run: no Groq tokens.

    uv run --group evals python evals/run_retrieval.py [--gate] [--threshold 0.78] [--top-k 5]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

from hotelflow.db.seed import demo_hotel_id  # noqa: E402
from hotelflow.rag import chunking, retrieve  # noqa: E402
from hotelflow.rag.embed import Embedder, default_embedder  # noqa: E402
from hotelflow.rag.metrics import (  # noqa: E402
    LEVEL1_RETRIEVAL_TARGETS,
    QACase,
    RetrievalRow,
    failed_targets,
    load_cases,
    summarise_retrieval,
)
from hotelflow.tools.context import ToolContext  # noqa: E402


def run(
    cases: list[QACase],
    *,
    topic_filter: bool,
    k: int,
    threshold: float,
    embedder: Embedder,
) -> list[RetrievalRow]:
    rows = []
    for case in cases:
        ctx = ToolContext(hotel_id=demo_hotel_id(case.hotel), role="guest")
        hits = retrieve.retrieve(
            ctx,
            case.question,
            k=k,
            threshold=threshold,
            use_topic_filter=topic_filter,
            embedder=embedder,
        )
        rows.append(
            RetrievalRow(case, [h.section_title for h in hits], [h.similarity for h in hits])
        )
    return rows


def log_mlflow(name: str, summary: dict[str, float], params: dict[str, Any], out: Path) -> str:
    import mlflow

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "hotelflow-rag"))
    with mlflow.start_run(run_name=name) as run:
        mlflow.set_tags(
            {
                "suite": "retrieval",
                "level": "1",
                "day": "3",
                "git_sha": os.environ.get("GITHUB_SHA", "local"),
                "trigger": os.environ.get("GITHUB_EVENT_NAME", "local"),
                # No LLM involved, so every run counts (the model doesn't matter here).
                "counts_for_ac11": "true",
            }
        )
        mlflow.log_params(params)
        mlflow.log_metrics({k: v for k, v in summary.items() if not math.isnan(v)})
        mlflow.log_artifact(str(out))
        return str(run.info.run_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gate", action="store_true", help="fail below the Level 1 targets")
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--top-k", type=int, default=retrieve.DEFAULT_TOP_K)
    parser.add_argument("--out-dir", type=Path, default=Path("evals/results"))
    parser.add_argument("--no-mlflow", action="store_true")
    args = parser.parse_args()

    threshold = retrieve.default_threshold() if args.threshold is None else args.threshold
    cases = load_cases()
    embedder = default_embedder()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Retrieval eval: {len(cases)} questions, top-{args.top_k}, threshold {threshold}")

    results: dict[str, dict[str, float]] = {}
    report = [
        "| setting | hit@5 | MRR | section precision@5 | no-answer |",
        "|---|---|---|---|---|",
    ]
    for topic_filter in (True, False):
        setting = "topic-filter-on" if topic_filter else "topic-filter-off"
        rows = run(
            cases, topic_filter=topic_filter, k=args.top_k, threshold=threshold, embedder=embedder
        )
        summary = summarise_retrieval(rows, k=args.top_k)
        results[setting] = summary
        out = args.out_dir / f"retrieval-{setting}.json"
        out.write_text(
            json.dumps(
                {"summary": summary, "rows": [r.as_dict(args.top_k) for r in rows]}, indent=2
            )
        )
        misses = [r for r in rows if r.scores(args.top_k).get("hit", 1.0) == 0.0]
        for r in misses:
            print(f"  [{setting}] miss: {r.case.hotel}: {r.case.question!r} -> {r.sections}")
        if not args.no_mlflow:
            run_id = log_mlflow(
                f"retrieval-{setting}",
                summary,
                {
                    "embedding_model": embedder.name,
                    "top_k": args.top_k,
                    "sim_threshold": threshold,
                    "topic_filter": topic_filter,
                    "chunk_tokens": chunking.DEFAULT_CHUNK_TOKENS,
                    "chunk_overlap_tokens": chunking.DEFAULT_OVERLAP_TOKENS,
                    "n_questions": len(cases),
                },
                out,
            )
            print(f"  MLflow run {run_id} ({setting})")
        report.append(
            f"| {setting} | {summary['hit_rate_at_5']} | {summary['mrr']} | "
            f"{summary['section_precision_at_5']} | {summary['no_answer_retrieval_rate']} |"
        )

    text = "\n".join(report)
    targets = ", ".join(f"{k} >= {v}" for k, v in LEVEL1_RETRIEVAL_TARGETS.items())
    print(text)
    print(f"Targets (topic filter on): {targets}")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write(f"## Level 1 retrieval ({len(cases)} questions)\n\n{text}\n\n{targets}\n\n")

    failed = failed_targets(results["topic-filter-on"], LEVEL1_RETRIEVAL_TARGETS)
    if failed:
        print(f"Below the Level 1 targets: {', '.join(failed)}", file=sys.stderr)
    return 1 if (args.gate and failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
