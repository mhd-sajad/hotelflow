"""Provider fallback, per-provider throttle and Groq rate-limit headers (SPEC §9.1, v2.1).

Owner rules (15 Dec): fall back only on rate-limit / quota errors, never on a wrong answer;
evals use exactly one provider + model; Groq 10 requests/min, NIM under 40; read Groq's
``x-ratelimit-*`` headers. No network: scripted clients and an httpx mock transport.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import openai
import pytest

from hotelflow.llm import gateway as gw_mod
from hotelflow.llm import tracing
from hotelflow.llm.gateway import (
    NIM_BASE_URL,
    LLMGateway,
    ModelOutputRejected,
    QuotaExhausted,
    Route,
    Throttle,
    eval_gateway,
    eval_provider,
    judge_provider,
    make_client,
    parse_reset,
    provider_list,
    requests_per_minute,
    reset_provider_state,
    take_failures,
)
from hotelflow.llm.prompts import load_git_prompt
from tests.fakes import ScriptedLLM, completion, tool_call

PROMPT = load_git_prompt("concierge")
MSG = [{"role": "user", "content": "x"}]
GROQ_RPD = (
    "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service tier "
    "`on_demand` on requests per day (RPD): Limit 100, Used 100, Requested 1. "
    "Please try again in 14m24s."
)


@pytest.fixture(autouse=True)
def _clean_state():
    reset_provider_state()
    take_failures()
    yield
    reset_provider_state()


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _err(cls: type[openai.APIStatusError], status: int, msg: str, **headers: str) -> Any:
    request = httpx.Request("POST", "https://example.test/chat")
    return cls(msg, response=httpx.Response(status, headers=headers, request=request), body=None)


def _two(primary: list[Any], fallback: list[Any], clock: FakeClock | None = None) -> LLMGateway:
    clock = clock or FakeClock()
    return LLMGateway(
        routes=[
            Route("groq", "openai/gpt-oss-120b", ScriptedLLM(primary)),
            Route("nim", "nvidia/fallback", ScriptedLLM(fallback)),
        ],
        sleep=clock.sleep,
        clock=clock,
    )


# ------------------------------------------------------------------------- fallback


@pytest.mark.parametrize(
    "limit",
    [
        _err(openai.RateLimitError, 429, "rate limited", **{"retry-after": "6"}),  # per minute
        _err(openai.RateLimitError, 429, GROQ_RPD),  # per day = QuotaExhausted on its own
    ],
    ids=["per-minute-429", "daily-quota"],
)
def test_rate_limit_moves_the_call_to_the_fallback_without_waiting(limit):
    clock = FakeClock()
    gw = _two([limit], [completion("from nim")], clock)
    result = gw.chat(MSG, prompt=PROMPT)
    assert (result.content, result.provider) == ("from nim", "nim")
    assert clock.sleeps == []  # no backoff on the primary
    assert take_failures() == []  # the guest got an answer: not a failed call


def test_rate_limited_primary_rests_so_the_next_call_goes_straight_to_the_fallback():
    clock = FakeClock()
    primary = ScriptedLLM([_err(openai.RateLimitError, 429, GROQ_RPD), completion("groq again")])
    fallback = ScriptedLLM([completion("nim 1"), completion("nim 2")])
    gw = LLMGateway(
        routes=[Route("groq", "g", primary), Route("nim", "n", fallback)],
        sleep=clock.sleep,
        clock=clock,
    )
    assert gw.chat(MSG, prompt=PROMPT).provider == "nim"
    assert gw.chat(MSG, prompt=PROMPT).provider == "nim"
    assert len(primary.calls) == 1  # resting: not asked again
    clock.now += 15 * 60  # Groq's rolling window frees up
    assert gw.chat(MSG, prompt=PROMPT).content == "groq again"


@pytest.mark.parametrize(
    "error",
    [
        _err(openai.BadRequestError, 400, "bad request"),
        _err(openai.AuthenticationError, 401, "bad key"),
    ],
    ids=["400", "401"],
)
def test_other_errors_do_not_switch_provider(error):
    gw = _two([error], [completion("never")])
    with pytest.raises(type(error)):
        gw.chat(MSG, prompt=PROMPT)
    assert gw.routes[1].client.calls == []


def test_a_wrong_answer_never_switches_provider():
    """Invalid tool call (tool_use_failed) and invalid structured output stay on the primary."""
    rejected = _err(openai.BadRequestError, 400, "tool call validation failed: tool_use_failed")
    gw = _two([rejected, rejected], [completion("never")])
    with pytest.raises(ModelOutputRejected):
        gw.chat(MSG, prompt=PROMPT, tools=[{"type": "function", "function": {"name": "t"}}])
    gw2 = _two([completion("{bad json"), completion("{still bad")], [completion("never")])
    from pydantic import BaseModel

    class Out(BaseModel):
        a: int

    with pytest.raises(gw_mod.LLMError):
        gw2.structured(MSG, Out, prompt=PROMPT)
    assert gw.routes[1].client.calls == [] and gw2.routes[1].client.calls == []


def test_tool_calls_still_work_on_the_fallback():
    limit = _err(openai.RateLimitError, 429, GROQ_RPD)
    gw = _two([limit], [completion(None, [tool_call("search_hotel_docs", {"query": "pets"})])])
    result = gw.chat(MSG, prompt=PROMPT, tools=[{"type": "function", "function": {"name": "s"}}])
    assert result.tool_calls[0].function.name == "search_hotel_docs"


def test_when_every_provider_is_out_of_quota_the_last_error_is_quota_exhausted():
    limit = _err(openai.RateLimitError, 429, GROQ_RPD)
    gw = _two([limit], [_err(openai.RateLimitError, 429, "requests per day (RPD)")])
    with pytest.raises(QuotaExhausted, match="nim daily quota exhausted"):
        gw.chat(MSG, prompt=PROMPT)


def test_fallback_off_keeps_one_provider():
    limit = _err(openai.RateLimitError, 429, GROQ_RPD)
    gw = LLMGateway(
        routes=[Route("groq", "g", ScriptedLLM([limit])), Route("nim", "n", ScriptedLLM())],
        fallback=False,
    )
    with pytest.raises(QuotaExhausted):
        gw.chat(MSG, prompt=PROMPT)
    assert gw.routes[1].client.calls == []


# ------------------------------------------------------------------------- settings


def test_provider_list_from_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_PROVIDERS", "groq:openai/gpt-oss-120b, nim:nvidia/some-model")
    assert provider_list() == [("groq", "openai/gpt-oss-120b"), ("nim", "nvidia/some-model")]
    monkeypatch.setenv("LLM_PROVIDERS", "groq,nim")  # defaults per provider
    assert provider_list()[0] == ("groq", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_PROVIDERS", "groq:x,openai:y")
    with pytest.raises(ValueError):
        provider_list()
    monkeypatch.delenv("LLM_PROVIDERS")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", "qwen3:8b")
    assert provider_list() == [("ollama", "qwen3:8b")]


def test_app_gateway_falls_back_by_default_and_not_when_switched_off(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDERS", "groq:a,nim:b")
    assert LLMGateway(client=ScriptedLLM()).fallback is True
    monkeypatch.setenv("LLM_FALLBACK", "false")
    assert LLMGateway(client=ScriptedLLM()).fallback is False


def test_eval_and_judge_use_exactly_one_provider_from_settings(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDERS", "groq:openai/gpt-oss-120b,nim:nvidia/x")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    monkeypatch.delenv("EVAL_PROVIDER", raising=False)
    monkeypatch.delenv("EVAL_MODEL", raising=False)
    monkeypatch.delenv("JUDGE_PROVIDER", raising=False)
    monkeypatch.delenv("JUDGE_MODEL", raising=False)
    assert eval_provider() == judge_provider() == ("groq", "openai/gpt-oss-120b")
    monkeypatch.setenv("EVAL_PROVIDER", "nim")
    monkeypatch.setenv("EVAL_MODEL", "nvidia/eval-model")
    monkeypatch.setenv("JUDGE_PROVIDER", "groq")
    monkeypatch.setenv("JUDGE_MODEL", "openai/gpt-oss-20b")
    assert eval_provider() == ("nim", "nvidia/eval-model")
    assert judge_provider() == ("groq", "openai/gpt-oss-20b")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    gw = eval_gateway()
    assert [(r.provider, r.model) for r in gw.routes] == [("nim", "nvidia/eval-model")]
    assert gw.fallback is False and gw.throttle is True


def test_eval_gateway_fails_when_its_provider_has_no_key(monkeypatch):
    monkeypatch.setenv("EVAL_PROVIDER", "nim")
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    with pytest.raises(ValueError, match="NVIDIA_API_KEY"):
        eval_gateway().chat(MSG, prompt=PROMPT)


def test_nim_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    client = make_client("nim")
    assert str(client.base_url).rstrip("/") == NIM_BASE_URL and client.max_retries == 0


def test_requests_per_minute_defaults_and_override(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LLM_RPM_GROQ", raising=False)
    monkeypatch.delenv("LLM_RPM_NIM", raising=False)
    assert (requests_per_minute("groq"), requests_per_minute("nim")) == (10, 38)
    assert requests_per_minute("ollama") == 0  # local: no throttle
    monkeypatch.setenv("LLM_RPM_NIM", "20")
    assert requests_per_minute("nim") == 20


# ------------------------------------------------------------------------- throttle


def test_throttle_allows_rpm_requests_per_rolling_minute():
    clock = FakeClock()
    gate = Throttle(rpm=10)
    for _ in range(10):
        assert gate.acquire(clock, clock.sleep) == 0
    waited = gate.acquire(clock, clock.sleep)  # the 11th waits for the first to age out
    assert waited == pytest.approx(60.0)


def test_gateway_throttles_per_provider(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_RPM_GROQ", "2")
    clock = FakeClock()
    gw = LLMGateway(
        routes=[Route("groq", "g", ScriptedLLM([completion("a")] * 3))],
        throttle=True,
        sleep=clock.sleep,
        clock=clock,
    )
    for _ in range(3):
        gw.chat(MSG, prompt=PROMPT)
    assert clock.sleeps == [pytest.approx(60.0)]


def _throttled(clock: FakeClock, groq: Any, nim: Any) -> LLMGateway:
    return LLMGateway(
        routes=[Route("groq", "g", groq), Route("nim", "n", nim)],
        throttle=True,
        sleep=clock.sleep,
        clock=clock,
    )


def test_a_full_minute_on_the_primary_goes_to_the_fallback_instead_of_waiting(monkeypatch):
    """23 Dec: a guest waited up to a minute for Groq's next slot while NIM was idle."""
    monkeypatch.setenv("LLM_RPM_GROQ", "2")
    clock = FakeClock()
    groq = ScriptedLLM([completion("groq")] * 3)
    gw = _throttled(clock, groq, ScriptedLLM([completion("nim")]))
    assert [gw.chat(MSG, prompt=PROMPT).provider for _ in range(3)] == ["groq", "groq", "nim"]
    assert clock.sleeps == []
    clock.now += 60  # the minute has passed: Groq answers again, it never "rested"
    assert gw.chat(MSG, prompt=PROMPT).provider == "groq"


def test_few_tokens_left_goes_to_the_fallback_only_when_the_wait_is_long():
    clock = FakeClock()
    long_wait = {"x-ratelimit-remaining-tokens": "300", "x-ratelimit-reset-tokens": "17s"}
    gw = _throttled(clock, _groq_client(long_wait), ScriptedLLM([completion("nim")]))
    assert [gw.chat(MSG, prompt=PROMPT).provider for _ in range(2)] == ["groq", "nim"]
    assert clock.sleeps == []

    reset_provider_state()
    short_wait = {"x-ratelimit-remaining-tokens": "300", "x-ratelimit-reset-tokens": "1s"}
    gw = _throttled(clock, _groq_client(short_wait), ScriptedLLM([completion("nim")]))
    assert [gw.chat(MSG, prompt=PROMPT).provider for _ in range(2)] == ["groq", "groq"]
    assert clock.sleeps == [pytest.approx(1.0)]


def test_the_last_provider_waits_for_its_slot(monkeypatch):
    monkeypatch.setenv("LLM_RPM_GROQ", "1")
    monkeypatch.setenv("LLM_RPM_NIM", "1")
    clock = FakeClock()
    nim = ScriptedLLM([completion("nim")] * 2)
    gw = _throttled(clock, ScriptedLLM([completion("groq")]), nim)
    providers = [gw.chat(MSG, prompt=PROMPT).provider for _ in range(3)]
    assert providers == ["groq", "nim", "nim"]
    assert clock.sleeps == [pytest.approx(60.0)]


def test_a_resting_provider_is_not_an_alternative_to_waiting(monkeypatch):
    """Groq's daily quota is used up: NIM waits for its slot instead of going back to Groq."""
    monkeypatch.setenv("LLM_RPM_NIM", "1")
    clock = FakeClock()
    groq = ScriptedLLM([_err(openai.RateLimitError, 429, GROQ_RPD)])
    gw = _throttled(clock, groq, ScriptedLLM([completion("nim")] * 2))
    assert [gw.chat(MSG, prompt=PROMPT).provider for _ in range(2)] == ["nim", "nim"]
    assert clock.sleeps == [pytest.approx(60.0)]


# ------------------------------------------------------------------- Groq headers


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("7.66s", 7.66), ("2m59.56s", 179.56), ("1h2m", 3720.0), ("250ms", 0.25), ("12", 12.0)],
)
def test_parse_reset(text, seconds):
    assert parse_reset(text) == pytest.approx(seconds)


def _groq_client(headers: dict[str, str]) -> openai.OpenAI:
    body = {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": "openai/gpt-oss-120b",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
    }

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body, headers=headers)

    return openai.OpenAI(
        api_key="k",
        base_url="https://groq.test/v1",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_reads_groq_headers_and_rests_groq_when_no_requests_are_left_today():
    clock = FakeClock()
    client = _groq_client(
        {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "14m24s"}
    )
    nim = ScriptedLLM([completion("from nim")])
    gw = LLMGateway(
        routes=[Route("groq", "openai/gpt-oss-120b", client), Route("nim", "n", nim)],
        sleep=clock.sleep,
        clock=clock,
    )
    assert gw.chat(MSG, prompt=PROMPT).content == "hi"  # the last request of the day
    assert gw.requests_left_today == 0
    assert gw.chat(MSG, prompt=PROMPT).provider == "nim"  # no wasted 429 on Groq


def test_few_tokens_left_this_minute_waits_for_the_token_reset():
    clock = FakeClock()
    client = _groq_client(
        {"x-ratelimit-remaining-tokens": "300", "x-ratelimit-reset-tokens": "7.5s"}
    )
    gw = LLMGateway(
        routes=[Route("groq", "openai/gpt-oss-120b", client)],
        throttle=True,
        sleep=clock.sleep,
        clock=clock,
    )
    gw.chat(MSG, prompt=PROMPT)
    gw.chat(MSG, prompt=PROMPT)
    assert clock.sleeps == [pytest.approx(7.5)]


# ------------------------------------------------------------------------- tracing


def test_the_provider_that_answered_is_on_the_generation_and_the_trace(spans):
    gw = _two([_err(openai.RateLimitError, 429, GROQ_RPD)], [completion("ok")])
    with tracing.trace_turn("turn", tracing.TraceScope(uuid.uuid4(), uuid.uuid4())):
        gw.chat(MSG, prompt=PROMPT, name="llm.fallback")
    tracing.flush()
    gen = next(s for s in spans.get_finished_spans() if s.name == "llm.fallback")
    attrs = dict(gen.attributes)
    assert json.loads(attrs["langfuse.observation.metadata.provider"]) == "nim"
    assert json.loads(attrs["langfuse.observation.metadata.fallback"]) is True
    assert attrs["langfuse.observation.model.name"] == "nvidia/fallback"
    assert "provider:nim" in attrs["langfuse.trace.tags"]


# ------------------------------------------------------------------- reasoning level


def test_reasoning_off_reaches_nim_only(monkeypatch: pytest.MonkeyPatch):
    from pydantic import BaseModel

    class Out(BaseModel):
        a: int

    nim = ScriptedLLM([completion('{"a": 1}')])
    gw = LLMGateway(routes=[Route("nim", "n", nim)])
    gw.structured(MSG, Out, prompt=PROMPT, reasoning="off")
    assert nim.calls[0]["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert "_reasoning" not in nim.calls[0]
    groq = ScriptedLLM([completion('{"a": 1}')])
    LLMGateway(routes=[Route("groq", "g", groq)]).structured(
        MSG, Out, prompt=PROMPT, reasoning="off"
    )
    assert "extra_body" not in groq.calls[0] and "_reasoning" not in groq.calls[0]


def test_fast_reasoning_setting(monkeypatch: pytest.MonkeyPatch):
    from hotelflow.llm.gateway import fast_reasoning

    monkeypatch.delenv("LLM_FAST_REASONING", raising=False)
    assert fast_reasoning() == "off"
    monkeypatch.setenv("LLM_FAST_REASONING", "full")
    assert fast_reasoning() is None
