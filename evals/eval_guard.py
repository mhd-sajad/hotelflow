"""Stop an eval run on the first failed LLM call; never score a fallback reply (SPEC §9.4).

The agents turn a failed LLM call into a polite fallback reply plus a hand-off, which is right
for a guest but wrong for an eval: a fallback that offers the manager even passes the no-answer
check. So eval scripts call :func:`check_agent_calls` after every agent turn and
:func:`check_judge_error` on every Ragas judge error, and wrap ``main`` with :func:`run`:

* any failed call stops the run before scoring, nothing is logged to MLflow, exit code 1;
* a Groq per-day limit (:class:`QuotaExhausted`) stops it with exit code
  :data:`QUOTA_EXIT_CODE`. CI reads that code as "Groq daily quota exhausted, evals not run",
  records the run in MLflow with status ``skipped_quota`` (``python evals/eval_guard.py
  skipped-quota --stopped-at <step>``), and then passes the job with a warning on PR runs but
  fails it on runs that count for AC-11 (docs/decisions.md).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable

import openai

from hotelflow.llm.gateway import (
    QUOTA_EXIT_CODE,
    QuotaExhausted,
    eval_provider,
    is_daily_limit,
    take_failures,
)

QUOTA_MESSAGE = "Groq daily quota exhausted, evals not run"
SKIPPED_QUOTA = "skipped_quota"


class EvalAborted(RuntimeError):
    """An LLM call failed during an eval run, so the run is not scored."""


def _stop_on(failure: BaseException, where: str) -> None:
    if isinstance(failure, QuotaExhausted):
        raise failure
    raise EvalAborted(f"LLM call failed during {where}: {failure!r}") from failure


def check_agent_calls(where: str) -> None:
    """Raise if any gateway call failed since the last check (the agent fell back)."""
    failures = take_failures()
    if failures:
        quota = next((f for f in failures if isinstance(f, QuotaExhausted)), None)
        _stop_on(quota or failures[0], where)


def _api_error(exc: BaseException | None) -> openai.APIError | None:
    """The provider error behind ``exc``; Ragas/instructor may wrap it in their own exception."""
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, openai.APIError):
            return exc
        exc, seen = exc.__cause__ or exc.__context__, seen + 1
    return None


def check_judge_error(exc: BaseException, where: str) -> None:
    """Raise if a Ragas judge error is a failed LLM call (not just an unparsable verdict)."""
    api = _api_error(exc)
    if api is None:
        return
    if is_daily_limit(api):
        raise QuotaExhausted(f"judge daily quota exhausted: {api}") from exc
    _stop_on(api, where)


def _summary(text: str) -> None:
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def run(main: Callable[[], int]) -> int:
    """Run an eval ``main``; turn an aborted run into a clear message and exit code."""
    take_failures()  # start clean
    try:
        return main()
    except QuotaExhausted as exc:
        print(f"{QUOTA_MESSAGE}: {exc}", file=sys.stderr)
        _summary(f"## {QUOTA_MESSAGE}\n\n`{exc}`\n\nNo scores were computed or logged.")
        return QUOTA_EXIT_CODE
    except EvalAborted as exc:
        print(f"Eval run stopped, not scored: {exc}", file=sys.stderr)
        _summary(f"## Eval run stopped, not scored\n\n`{exc}`")
        return 1


def log_skipped_quota(stopped_at: str) -> str:
    """Record a quota-stopped eval run in MLflow: status ``skipped_quota``, no metrics at all.

    Tagged like a real run (model, trigger, git sha, counts_for_ac11) so it shows up next to
    them, but with no metric a dashboard or gate could read as a pass.
    """
    import mlflow

    try:
        provider, model = eval_provider()
    except ValueError:
        provider, model = "unknown", "unknown"
    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "hotelflow-rag"))
    with mlflow.start_run(run_name=f"{SKIPPED_QUOTA}-{model.split('/')[-1]}") as run:
        mlflow.set_tags(
            {
                "status": SKIPPED_QUOTA,
                "stopped_at": stopped_at,
                "git_sha": os.environ.get("GITHUB_SHA", "local"),
                "model": model,
                "provider": provider,
                "trigger": os.environ.get("GITHUB_EVENT_NAME", "local"),
                "counts_for_ac11": os.environ.get("EVAL_COUNTS_FOR_AC11", "false"),
                "mlflow.note.content": f"{QUOTA_MESSAGE} (stopped at: {stopped_at}).",
            }
        )
        return str(run.info.run_id)


def main() -> int:
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    parser = argparse.ArgumentParser(description="Eval-run helpers for CI.")
    sub = parser.add_subparsers(dest="command", required=True)
    skipped = sub.add_parser("skipped-quota", help="log a quota-stopped run to MLflow")
    skipped.add_argument("--stopped-at", required=True, help="the eval step that hit the quota")
    args = parser.parse_args()
    run_id = log_skipped_quota(args.stopped_at)
    print(f"MLflow run {run_id} logged as {SKIPPED_QUOTA} (stopped at {args.stopped_at})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
