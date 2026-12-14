"""Eval runs stop on the first failed LLM call and never score a fallback reply (SPEC §9.4).

Covers evals/eval_guard.py (Ragas scripts) and the `-m llm` hook in tests/conftest.py.
No network: the gateway runs on a scripted client.
"""

from __future__ import annotations

import contextlib
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest

from hotelflow.llm.gateway import QUOTA_EXIT_CODE, LLMGateway, QuotaExhausted, take_failures
from hotelflow.llm.prompts import load_git_prompt
from tests import conftest
from tests.fakes import ScriptedLLM, completion
from tests.unit.test_gateway import GROQ_TPD, GROQ_TPM, _rate_limit

ROOT = Path(__file__).resolve().parents[2]
PROMPT = load_git_prompt("concierge")


def _load_eval_guard() -> Any:
    spec = importlib.util.spec_from_file_location("eval_guard", ROOT / "evals" / "eval_guard.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("eval_guard", module)
    spec.loader.exec_module(module)
    return module


eval_guard = _load_eval_guard()


def _failing_call(exc: Exception, retries: int = 0) -> None:
    """One gateway call that fails, then swallowed the way the concierge swallows LLMError."""
    gw = LLMGateway(
        provider="groq",
        model="m",
        client=ScriptedLLM([exc] * (retries + 1)),
        max_retries=retries,
        sleep=lambda _s: None,
    )
    with contextlib.suppress(Exception):  # the agent's fallback path
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)


@pytest.fixture(autouse=True)
def _clean_failures():
    take_failures()
    yield
    take_failures()


# ------------------------------------------------------------------ eval scripts


def test_a_hidden_failed_call_stops_the_run_before_scoring():
    _failing_call(_rate_limit(None, GROQ_TPM), retries=1)  # per-minute limit, retries used up
    with pytest.raises(eval_guard.EvalAborted, match="concierge"):
        eval_guard.check_agent_calls("the concierge on 'q'")


def test_a_daily_limit_stops_the_run_with_quota_exhausted():
    _failing_call(_rate_limit(None, GROQ_TPD))
    with pytest.raises(QuotaExhausted):
        eval_guard.check_agent_calls("the concierge on 'q'")


def test_no_failed_call_lets_the_run_go_on():
    gw = LLMGateway(provider="groq", model="m", client=ScriptedLLM([completion("ok")]))
    gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)
    eval_guard.check_agent_calls("the concierge on 'q'")  # no raise


def test_judge_errors_from_the_provider_stop_the_run_even_when_wrapped():
    class WrappedError(Exception):
        pass

    try:
        try:
            raise _rate_limit(None, GROQ_TPD)
        except openai.RateLimitError as inner:
            raise WrappedError("instructor gave up") from inner
    except WrappedError as exc:
        with pytest.raises(QuotaExhausted):
            eval_guard.check_judge_error(exc, "faithfulness on 'q'")

    request = httpx.Request("POST", "https://example.test/chat")
    server = openai.InternalServerError(
        "boom", response=httpx.Response(500, request=request), body=None
    )
    with pytest.raises(eval_guard.EvalAborted):
        eval_guard.check_judge_error(server, "faithfulness on 'q'")


def test_an_unparsable_verdict_is_not_a_failed_call():
    eval_guard.check_judge_error(ValueError("bad JSON from the judge"), "faithfulness")  # no raise


def test_run_maps_outcomes_to_exit_codes(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    def quota() -> int:
        raise QuotaExhausted("groq daily quota exhausted for m")

    def aborted() -> int:
        raise eval_guard.EvalAborted("LLM call failed")

    assert eval_guard.run(quota) == QUOTA_EXIT_CODE
    assert "Groq daily quota exhausted, evals not run" in summary.read_text()
    assert eval_guard.run(aborted) == 1
    assert eval_guard.run(lambda: 0) == 0


# ------------------------------------------------------------------ `pytest -m llm` hook


def _item(llm: bool) -> Any:
    return SimpleNamespace(get_closest_marker=lambda name: object() if llm else None)


def _drive(llm: bool, *, during: Any = None, raise_exc: BaseException | None = None) -> Any:
    """Run the conftest hook wrapper around a fake test body."""
    hook = conftest.pytest_runtest_call(_item(llm))
    next(hook)
    if during:
        during()
    try:
        if raise_exc is not None:
            hook.throw(raise_exc)
        else:
            hook.send("passed")
    except StopIteration as stop:
        return stop.value
    raise AssertionError("hook did not finish")


def test_llm_test_with_a_hidden_failed_call_fails():
    with pytest.raises(pytest.fail.Exception, match="result not scored"):
        _drive(True, during=lambda: _failing_call(_rate_limit(None, GROQ_TPM)))


def test_llm_test_on_a_daily_limit_stops_the_session_with_the_quota_code():
    with pytest.raises(pytest.exit.Exception) as exit_info:
        # The test itself then fails on the fallback reply; the quota is the reason reported.
        _drive(
            True,
            during=lambda: _failing_call(_rate_limit(None, GROQ_TPD)),
            raise_exc=AssertionError("fallback reply"),
        )
    assert exit_info.value.returncode == QUOTA_EXIT_CODE
    assert "Groq daily quota exhausted, evals not run" in str(exit_info.value)


def test_llm_test_without_failures_and_non_llm_tests_are_untouched():
    assert _drive(True) == "passed"
    assert _drive(False, during=lambda: _failing_call(_rate_limit(None, GROQ_TPD))) == "passed"


# ------------------------------------------------------------------ MLflow record of a quota stop


class _FakeMlflow:
    """Records what eval_guard sends to MLflow (mlflow is only in the `evals` group)."""

    def __init__(self) -> None:
        self.tags: dict[str, str] = {}
        self.metrics: dict[str, float] = {}
        self.run_name = ""

    def set_tracking_uri(self, _uri: str) -> None: ...

    def set_experiment(self, _name: str) -> None: ...

    def set_tags(self, tags: dict[str, str]) -> None:
        self.tags.update(tags)

    def log_metrics(self, metrics: dict[str, float]) -> None:  # must never be called
        self.metrics.update(metrics)

    @contextlib.contextmanager
    def start_run(self, run_name: str) -> Any:
        self.run_name = run_name
        yield SimpleNamespace(info=SimpleNamespace(run_id="run-1"))


def test_quota_stop_is_logged_as_skipped_quota_without_metrics(monkeypatch):
    fake = _FakeMlflow()
    monkeypatch.setitem(sys.modules, "mlflow", fake)
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("EVAL_COUNTS_FOR_AC11", "true")

    assert eval_guard.log_skipped_quota("pytest -m llm") == "run-1"
    assert fake.tags["status"] == "skipped_quota"
    assert fake.tags["stopped_at"] == "pytest -m llm"
    assert fake.tags["counts_for_ac11"] == "true" and fake.tags["model"] == "openai/gpt-oss-120b"
    assert fake.run_name == "skipped_quota-gpt-oss-120b"
    assert fake.metrics == {}  # nothing a gate or dashboard could read as a pass
