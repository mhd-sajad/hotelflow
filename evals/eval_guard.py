"""Stop an eval run on the first failed LLM call; never score a fallback reply (SPEC §9.4).

The agents turn a failed LLM call into a polite fallback reply plus a hand-off, which is right
for a guest but wrong for an eval: a fallback that offers the manager even passes the no-answer
check. So eval scripts call :func:`check_agent_calls` after every agent turn and
:func:`check_judge_error` on every Ragas judge error, and wrap ``main`` with :func:`run`:

* any failed call stops the run before scoring, nothing is logged to MLflow, exit code 1;
* a Groq per-day limit (:class:`QuotaExhausted`) stops it with exit code
  :data:`QUOTA_EXIT_CODE`; CI reads that code as "Groq daily quota exhausted, evals not run"
  and ends the job without a failure (docs/decisions.md).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable

import openai

from hotelflow.llm.gateway import QUOTA_EXIT_CODE, QuotaExhausted, is_daily_limit, take_failures

QUOTA_MESSAGE = "Groq daily quota exhausted, evals not run"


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
