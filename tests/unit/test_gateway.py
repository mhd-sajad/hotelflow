"""LLM gateway (SPEC §9.1) and Langfuse tracing (SPEC §9.2). No network: scripted client."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import openai
import pytest
from pydantic import BaseModel

from hotelflow.llm import tracing
from hotelflow.llm.gateway import (
    GROQ_BASE_URL,
    BudgetExceededError,
    CallBudget,
    LLMError,
    LLMGateway,
    QuotaExhausted,
    is_daily_limit,
    make_client,
    strict_schema,
    take_failures,
)
from hotelflow.llm.prompts import get_prompt, load_git_prompt
from tests.fakes import ScriptedLLM, completion

PROMPT = load_git_prompt("concierge")


def _rate_limit(
    retry_after: str | None = None,
    message: str = "rate limited",
    headers: dict[str, str] | None = None,
) -> openai.RateLimitError:
    headers = {**({"retry-after": retry_after} if retry_after else {}), **(headers or {})}
    request = httpx.Request("POST", "https://example.test/chat")
    response = httpx.Response(429, headers=headers, request=request)
    return openai.RateLimitError(message, response=response, body=None)


# Groq's 429 wording names the limit (TPM/RPM per minute, TPD/RPD per day).
GROQ_TPM = (
    "Rate limit reached for model `openai/gpt-oss-20b` in organization `org_x` service tier "
    "`on_demand` on tokens per minute (TPM): Limit 8000, Used 7900, Requested 900. "
    "Please try again in 6.2s."
)
GROQ_TPD = (
    "Rate limit reached for model `openai/gpt-oss-20b` in organization `org_x` service tier "
    "`on_demand` on tokens per day (TPD): Limit 200000, Used 199800, Requested 900. "
    "Please try again in 7m12.5s."
)


def _bad_request() -> openai.BadRequestError:
    request = httpx.Request("POST", "https://example.test/chat")
    return openai.BadRequestError("bad", response=httpx.Response(400, request=request), body=None)


def _gateway(script: list[Any], sleeps: list[float] | None = None, **kw: Any) -> LLMGateway:
    return LLMGateway(
        provider="groq",
        model="test-model",
        client=ScriptedLLM(script),
        sleep=(sleeps.append if sleeps is not None else (lambda _s: None)),
        **kw,
    )


def test_retries_rate_limits_with_exponential_backoff():
    sleeps: list[float] = []
    gw = _gateway([_rate_limit(), _rate_limit(), completion("hi")], sleeps, max_retries=5)
    assert gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT).content == "hi"
    assert len(sleeps) == 2
    assert 0.5 <= sleeps[0] <= 1.0 and 1.0 <= sleeps[1] <= 2.0  # base 1s, doubling, jitter


def test_honours_retry_after_header():
    sleeps: list[float] = []
    gw = _gateway([_rate_limit("7"), completion("ok")], sleeps)
    gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)
    assert sleeps == [7.0]


def test_gives_up_after_max_retries():
    gw = _gateway([_rate_limit()] * 3, max_retries=2)
    with pytest.raises(LLMError):
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)


def test_does_not_retry_bad_requests():
    client = ScriptedLLM([_bad_request(), completion("never")])
    gw = LLMGateway(provider="groq", model="m", client=client, sleep=lambda _s: None)
    with pytest.raises(openai.BadRequestError):
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)
    assert len(client.calls) == 1


def test_call_budget_counts_logical_calls_not_retries():
    budget = CallBudget(limit=2)
    gw = _gateway([_rate_limit(), completion("a"), completion("b"), completion("c")])
    gw.chat([{"role": "user", "content": "1"}], prompt=PROMPT, budget=budget)
    gw.chat([{"role": "user", "content": "2"}], prompt=PROMPT, budget=budget)
    assert budget.used == 2 and budget.remaining == 0
    with pytest.raises(BudgetExceededError):
        gw.chat([{"role": "user", "content": "3"}], prompt=PROMPT, budget=budget)


def test_budget_limit_comes_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_CALL_BUDGET", "7")
    assert CallBudget().limit == 7


class Verdict(BaseModel):
    status: str
    reason: str


def test_structured_output_sends_json_schema_and_validates():
    client = ScriptedLLM([completion('{"status": "covered", "reason": "r"}')])
    gw = LLMGateway(provider="groq", model="m", client=client)
    out = gw.structured([{"role": "user", "content": "q"}], Verdict, prompt=PROMPT)
    assert out == Verdict(status="covered", reason="r")
    fmt = client.calls[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False


def test_structured_output_repairs_once_then_fails():
    gw = _gateway([completion("not json"), completion('```json\n{"status":"x","reason":"y"}\n```')])
    assert gw.structured([{"role": "user", "content": "q"}], Verdict, prompt=PROMPT).status == "x"
    gw = _gateway([completion("nope"), completion("still nope")])
    with pytest.raises(LLMError):
        gw.structured([{"role": "user", "content": "q"}], Verdict, prompt=PROMPT)


def _schema_rejected() -> openai.BadRequestError:
    request = httpx.Request("POST", "https://example.test/chat")
    body = {"error": {"code": "json_validate_failed", "message": "Failed to validate JSON"}}
    return openai.BadRequestError(
        "json_validate_failed", response=httpx.Response(400, request=request), body=body
    )


def test_structured_output_schema_rejection_is_a_wrong_answer_not_a_failed_call():
    """Groq's 400 json_validate_failed gets the repair try; then LLMError, so agents hand off.

    It is the model's answer being wrong, so evals score it instead of stopping the run.
    """
    take_failures()
    gw = _gateway([_schema_rejected(), completion('{"status": "x", "reason": "y"}')])
    assert gw.structured([{"role": "user", "content": "q"}], Verdict, prompt=PROMPT).status == "x"
    gw = _gateway([_schema_rejected(), _schema_rejected()])
    with pytest.raises(LLMError):
        gw.structured([{"role": "user", "content": "q"}], Verdict, prompt=PROMPT)
    assert take_failures() == []
    gw = _gateway([_bad_request()])  # any other 400 is still a failed call
    with pytest.raises(openai.BadRequestError):
        gw.structured([{"role": "user", "content": "q"}], Verdict, prompt=PROMPT)
    assert len(take_failures()) == 1


def test_strict_schema_closes_nested_objects():
    class Inner(BaseModel):
        a: int

    class Outer(BaseModel):
        inner: Inner
        b: str | None = None

    schema = json.dumps(strict_schema(Outer))
    assert schema.count('"additionalProperties": false') == 2


def test_provider_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    client = make_client("groq")
    assert str(client.base_url).rstrip("/") == GROQ_BASE_URL and client.max_retries == 0
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434/v1")
    assert str(make_client("ollama").base_url).startswith("http://ollama:11434/v1")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://x.openai.azure.com/")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    assert str(make_client("azure").base_url) == "https://x.openai.azure.com/openai/v1/"
    monkeypatch.delenv("GROQ_API_KEY")
    with pytest.raises(ValueError):
        make_client("groq")


def test_provider_and_model_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", "qwen3:8b")
    gw = LLMGateway(client=ScriptedLLM())
    assert (gw.provider, gw.model) == ("ollama", "qwen3:8b")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValueError):
        LLMGateway(client=ScriptedLLM())


# ------------------------------------------------------------------------- tracing


def test_every_llm_call_is_a_generation_with_tenant_model_and_prompt_version(spans):
    hotel, conv = uuid.uuid4(), uuid.uuid4()
    gw = _gateway([completion("hello")])
    with tracing.trace_turn("turn", tracing.TraceScope(hotel, conv)):
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT, name="llm.test")
    tracing.flush()
    gen = next(s for s in spans.get_finished_spans() if s.name == "llm.test")
    attrs = dict(gen.attributes)
    assert attrs["langfuse.observation.type"] == "generation"
    assert attrs["langfuse.observation.model.name"] == "test-model"
    assert json.loads(attrs["langfuse.observation.metadata.hotel_id"]) == str(hotel)
    assert json.loads(attrs["langfuse.observation.metadata.conversation_id"]) == str(conv)
    assert json.loads(attrs["langfuse.observation.metadata.prompt_name"]) == "concierge"
    assert json.loads(attrs["langfuse.observation.metadata.prompt_version"]) == PROMPT.version
    assert json.loads(attrs["langfuse.observation.usage_details"]) == {"input": 11, "output": 7}
    assert attrs["session.id"] == str(conv)


def test_git_fallback_prompt_when_langfuse_is_off(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    p = get_prompt("coverage_judge")
    assert p.source == "git" and p.version.startswith("git-")
    msgs = p.compile(question="Q?", passages="P")
    assert "Q?" in msgs[-1]["content"]
    with pytest.raises(KeyError):
        p.compile(question="only one")


# ------------------------------------------------------------------ per-day vs per-minute limits


def test_per_minute_limit_is_retried_with_a_short_wait():
    sleeps: list[float] = []
    gw = _gateway([_rate_limit("6", GROQ_TPM), completion("ok")], sleeps)
    assert gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT).content == "ok"
    assert sleeps == [6.0]


@pytest.mark.parametrize(
    "exc",
    [
        _rate_limit("432", GROQ_TPD),  # message names tokens per day
        _rate_limit(None, GROQ_TPD.replace("tokens per day (TPD)", "requests per day (RPD)")),
        _rate_limit("5", headers={"x-ratelimit-remaining-requests": "0"}),  # RPD header
        _rate_limit("900"),  # no per-minute limit asks for a 15-minute wait
    ],
    ids=["tpd-message", "rpd-message", "rpd-header", "long-retry-after"],
)
def test_per_day_limit_stops_at_once_with_quota_exhausted(exc):
    sleeps: list[float] = []
    client = ScriptedLLM([exc, completion("never")])
    gw = LLMGateway(provider="groq", model="m", client=client, sleep=sleeps.append)
    with pytest.raises(QuotaExhausted, match="daily quota exhausted"):
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)
    assert sleeps == [] and len(client.calls) == 1  # no retry, no wait


def test_quota_exhausted_is_an_llm_error():
    # The agents already turn LLMError into a hand-off, so a guest still gets a polite reply.
    assert issubclass(QuotaExhausted, LLMError)


def test_classifier_keeps_per_minute_limits_and_other_errors_apart():
    assert not is_daily_limit(_rate_limit("6", GROQ_TPM))
    assert not is_daily_limit(_rate_limit("60", headers={"x-ratelimit-remaining-requests": "12"}))
    assert not is_daily_limit(_bad_request())


def test_failed_calls_are_recorded_for_evals():
    take_failures()
    gw = _gateway([_rate_limit(None, GROQ_TPD)])
    with pytest.raises(QuotaExhausted):
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT)
    failures = take_failures()
    assert len(failures) == 1 and isinstance(failures[0], QuotaExhausted)
    assert take_failures() == []  # taking them clears the list


def _tool_call_rejected(with_code: bool = True) -> openai.BadRequestError:
    request = httpx.Request("POST", "https://example.test/chat")
    msg = "Tool call validation failed: parameters for tool search_hotel_docs did not match schema"
    body = {"error": {"code": "tool_use_failed", "message": msg}} if with_code else None
    return openai.BadRequestError(msg, response=httpx.Response(400, request=request), body=body)


TOOLS = [{"type": "function", "function": {"name": "t", "parameters": {"type": "object"}}}]


@pytest.mark.parametrize("with_code", [True, False])
def test_rejected_tool_call_is_retried_once(with_code: bool) -> None:
    """Groq 400 tool_use_failed (the model's bad tool arguments): one retry, not a failure."""
    take_failures()
    gw = _gateway([_tool_call_rejected(with_code), completion("fine")])
    msgs = [{"role": "user", "content": "x"}]
    assert gw.chat(msgs, prompt=PROMPT, tools=TOOLS).content == "fine"
    assert take_failures() == []


def test_rejected_tool_call_twice_is_an_llm_error_not_a_failed_call() -> None:
    from hotelflow.llm.gateway import ModelOutputRejected

    take_failures()
    gw = _gateway([_tool_call_rejected(), _tool_call_rejected()])
    with pytest.raises(ModelOutputRejected) as err:
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT, tools=TOOLS)
    assert isinstance(err.value, LLMError)  # agents fall back politely
    assert take_failures() == []  # evals score it as the model's wrong answer


def test_other_bad_requests_with_tools_still_fail() -> None:
    take_failures()
    gw = _gateway([_bad_request()])
    with pytest.raises(openai.BadRequestError):
        gw.chat([{"role": "user", "content": "x"}], prompt=PROMPT, tools=TOOLS)
    assert len(take_failures()) == 1
