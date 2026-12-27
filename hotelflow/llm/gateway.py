"""The one LLM gateway (SPEC §9.1, CLAUDE.md §5.5). No other module calls a provider SDK.

* OpenAI-compatible clients for an ordered provider list (``LLM_PROVIDERS``, e.g.
  ``groq:openai/gpt-oss-120b,nim:<model>``; or one ``LLM_PROVIDER`` + ``LLM_MODEL``). Providers:
  groq, nim (NVIDIA NIM), ollama, azure.
* Provider fallback: a rate-limit or quota error (429 / :class:`QuotaExhausted`) on one provider
  moves the call to the next one in the list, and that provider rests for a while. A wrong answer
  never switches provider. ``LLM_FALLBACK=false`` (and :func:`eval_gateway`, used by every eval)
  keeps exactly one provider + model.
* With a fallback left, a call never waits more than :data:`MAX_SLOT_WAIT_S` for a provider's
  throttle or token window: the next provider answers it.
* A per-provider request throttle (``LLM_RPM_<PROVIDER>``: Groq 10/min, NIM 38/min). Groq's
  ``x-ratelimit-*`` headers are read after every call: no requests left today rests Groq until
  the reset, few tokens left this minute waits for the token reset.
* Retries with exponential backoff + jitter on rate limits, timeouts, connection errors and 5xx,
  honouring ``Retry-After``. Other errors (bad request, auth) are raised at once.
* A per-day limit (Groq TPD/RPD) is not retried: it raises :class:`QuotaExhausted` at once, since
  no short wait can help. Per-minute limits (TPM/RPM) keep the short backoff above.
* Every failed call is also kept in a small process-wide list (:func:`take_failures`), so evals
  can tell that an agent answered with its fallback reply and refuse to score it.
* A per-conversation call budget (:class:`CallBudget`): each logical call uses one unit (retries
  of the same call don't). Over budget raises :class:`BudgetExceededError`, which the graph turns
  into a hand-off instead of looping forever.
* Every call is a Langfuse ``generation`` with model, provider, prompt name + version, token usage
  and latency; ``hotel_id``/``conversation_id`` come from the current trace scope. The provider
  that answered is in the generation's metadata and a ``provider:<name>`` trace tag.
* No answer caching (docs/decisions.md, 15 Dec): every call goes to a model.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

import openai
from pydantic import BaseModel, ValidationError

from hotelflow.llm import tracing
from hotelflow.llm.prompts import Prompt

log = logging.getLogger(__name__)

Provider = Literal["groq", "nim", "ollama", "azure"]
PROVIDERS: tuple[str, ...] = ("groq", "nim", "ollama", "azure")
T = TypeVar("T", bound=BaseModel)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODELS: dict[str, str] = {
    "groq": "openai/gpt-oss-120b",
    # NIM retired gpt-oss-120b on 3 Sep 2026 (410 Gone). Owner, 15 Dec: Nemotron 3.5 Super
    # (Ultra 550B answers in up to 16 s; a guest turn is 3-5 calls).
    "nim": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "ollama": "llama3.1:8b",
}
# Requests per minute per provider (``LLM_RPM_<PROVIDER>`` overrides; 0 = no throttle).
# Groq: 10/min (owner, 15 Dec; free tier is 100 requests/day). NIM: "under 40".
DEFAULT_RPM: dict[str, int] = {"groq": 10, "nim": 38}
# Lower reasoning per provider, for short structured calls (owner, 15 Dec: cut Nemotron's
# latency on classify/extract). NIM docs: enable_thinking=false answers directly;
# reasoning_effort "low" is a shorter reasoning mode. Groq is left as it is (the demo model).
REASONING_OPTIONS: dict[str, dict[str, dict[str, Any]]] = {
    "nim": {
        "off": {"chat_template_kwargs": {"enable_thinking": False}},
        "low": {"reasoning_effort": "low"},
    },
}


def fast_reasoning() -> str | None:
    """``LLM_FAST_REASONING`` for classify/extract calls: off | low | full (= unchanged)."""
    value = os.environ.get("LLM_FAST_REASONING", "off").strip().lower()
    return None if value in ("", "full", "default") else value


# Groq: wait for the token window to reset when fewer tokens than this are left this minute.
MIN_TOKENS_LEFT = 1500
# A live reply never waits longer than this for one provider's free slot (requests or tokens per
# minute) while another provider is left to ask: the call goes there instead (23 Dec: guests
# waited 17-60 s for Groq's next slot while NIM was idle).
MAX_SLOT_WAIT_S = 2.0
# How long a provider rests after a 429 when the response gives no reset time.
REST_AFTER_DAILY_LIMIT_S = 600.0
REST_AFTER_RATE_LIMIT_S = 60.0
RETRYABLE: tuple[type[Exception], ...] = (
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
)


class LLMError(RuntimeError):
    """The model could not produce a usable answer (after retries)."""


class BudgetExceededError(LLMError):
    """The conversation used up its LLM-call budget (SPEC §9.1)."""


class ModelOutputRejected(LLMError):
    """The provider rejected the model's own output (an invalid tool call) twice in a row.

    A wrong answer, not an infrastructure failure: not added to :func:`take_failures`.
    """


class QuotaExhausted(LLMError):  # noqa: N818 - name asked for by the owner
    """The provider's per-day limit is used up (Groq TPD/RPD). Retrying today will not help."""


class _RateLimited(Exception):  # noqa: N818 - internal signal, never leaves the gateway
    """A 429 on a provider that has a fallback after it: switch providers, don't wait."""

    def __init__(self, cause: Exception, rest_s: float) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.rest_s = rest_s


# Exit code of eval scripts and `pytest -m llm` on QuotaExhausted (EX_TEMPFAIL): CI reads it as
# "Groq daily quota exhausted, evals not run" instead of a failure.
QUOTA_EXIT_CODE = 75

# Groq 429 messages name the limit, e.g. "... on tokens per day (TPD): Limit 200000, Used ...".
_PER_DAY = re.compile(r"per day|\((?:TPD|RPD)\)", re.IGNORECASE)
# A per-minute limit never asks for more than a minute; a longer Retry-After is a daily limit.
MAX_PER_MINUTE_WAIT_S = 60.0

_failures: deque[Exception] = deque(maxlen=100)


def take_failures() -> list[Exception]:
    """Failed gateway calls since the last call (oldest first), then forget them. For evals."""
    out = list(_failures)
    _failures.clear()
    return out


def _headers(exc: Exception) -> Any:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    return headers if hasattr(headers, "get") else {}


def is_daily_limit(exc: Exception) -> bool:
    """True when a 429 is a per-day limit, not a per-minute one.

    Groq sends ``x-ratelimit-remaining-requests`` for requests per day, and its 429 message
    names the limit ("tokens per day (TPD)"). A ``Retry-After`` above a minute also means a
    per-minute wait cannot clear it.
    """
    if not isinstance(exc, openai.RateLimitError):
        return False
    if _PER_DAY.search(str(exc)) or _PER_DAY.search(json.dumps(getattr(exc, "body", None))):
        return True
    if str(_headers(exc).get("x-ratelimit-remaining-requests", "")).strip() == "0":
        return True
    wait = _retry_after(exc)
    return wait is not None and wait > MAX_PER_MINUTE_WAIT_S


@dataclass
class CallBudget:
    """LLM calls allowed for one conversation. ``used`` is persisted by the graph state."""

    limit: int = field(default_factory=lambda: int(os.environ.get("LLM_CALL_BUDGET", "40")))
    used: int = 0

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)

    def consume(self) -> None:
        if self.used >= self.limit:
            raise BudgetExceededError(f"LLM call budget of {self.limit} used up")
        self.used += 1


@dataclass(frozen=True)
class ChatResult:
    message: Any  # openai ChatCompletionMessage (content, tool_calls)
    model: str
    usage: dict[str, int]
    provider: str = ""  # the provider that answered (after any fallback)

    @property
    def content(self) -> str:
        return self.message.content or ""

    @property
    def tool_calls(self) -> list[Any]:
        return list(self.message.tool_calls or [])


def _provider(name: str) -> Provider:
    name = name.strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"provider must be one of {', '.join(PROVIDERS)}, not {name!r}")
    return name  # type: ignore[return-value]


def _model_for(provider: Provider, model: str | None) -> str:
    model = (model or "").strip() or DEFAULT_MODELS.get(provider, "")
    if not model:
        raise ValueError(f"no model set for {provider} (for azure: the deployment name)")
    return model


def _settings() -> tuple[Provider, str]:
    """The single provider + model of ``LLM_PROVIDER`` / ``LLM_MODEL``."""
    provider = _provider(os.environ.get("LLM_PROVIDER", "groq"))
    return provider, _model_for(provider, os.environ.get("LLM_MODEL"))


def provider_list() -> list[tuple[Provider, str]]:
    """Ordered ``(provider, model)`` pairs: ``LLM_PROVIDERS`` or the single ``LLM_PROVIDER``.

    ``LLM_PROVIDERS="groq:openai/gpt-oss-120b,nim:nvidia/nemotron-3.5-super-vl-120b-a12b"``;
    a missing model takes the provider's default.
    """
    raw = os.environ.get("LLM_PROVIDERS", "").strip()
    if not raw:
        return [_settings()]
    out: list[tuple[Provider, str]] = []
    for item in raw.split(","):
        if not item.strip():
            continue
        name, _, model = item.strip().partition(":")
        provider = _provider(name)
        out.append((provider, _model_for(provider, model)))
    if not out:
        raise ValueError("LLM_PROVIDERS is empty")
    return out


def fallback_enabled() -> bool:
    return os.environ.get("LLM_FALLBACK", "true").strip().lower() not in {"0", "false", "no", "off"}


def eval_provider() -> tuple[Provider, str]:
    """The one provider + model eval runs use: ``EVAL_PROVIDER``/``EVAL_MODEL``, else the first
    entry of the app's provider list. Evals never fall back (owner, 15 Dec)."""
    if name := os.environ.get("EVAL_PROVIDER", "").strip():
        provider = _provider(name)
        return provider, _model_for(provider, os.environ.get("EVAL_MODEL"))
    provider, model = provider_list()[0]
    return provider, os.environ.get("EVAL_MODEL", "").strip() or model


def judge_provider() -> tuple[Provider, str]:
    """The Ragas judge: ``JUDGE_PROVIDER``/``JUDGE_MODEL``, else the eval provider + model."""
    if name := os.environ.get("JUDGE_PROVIDER", "").strip():
        provider = _provider(name)
        return provider, _model_for(provider, os.environ.get("JUDGE_MODEL"))
    provider, model = eval_provider()
    return provider, os.environ.get("JUDGE_MODEL", "").strip() or model


def requests_per_minute(provider: str) -> int:
    value = os.environ.get(f"LLM_RPM_{provider.upper()}", "").strip()
    return int(value) if value else DEFAULT_RPM.get(provider, 0)


def make_client(provider: Provider, timeout: float = 60.0) -> openai.OpenAI:
    """OpenAI-compatible client for the provider. SDK retries are off; the gateway retries."""
    if provider == "groq":
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise ValueError("GROQ_API_KEY is not set")
        return openai.OpenAI(api_key=key, base_url=GROQ_BASE_URL, max_retries=0, timeout=timeout)
    if provider == "nim":
        key = os.environ.get("NVIDIA_API_KEY")
        if not key:
            raise ValueError("NVIDIA_API_KEY is not set")
        return openai.OpenAI(api_key=key, base_url=NIM_BASE_URL, max_retries=0, timeout=timeout)
    if provider == "ollama":
        base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
        return openai.OpenAI(api_key="ollama", base_url=base, max_retries=0, timeout=timeout)
    endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").rstrip("/")
    key = os.environ.get("AZURE_OPENAI_API_KEY")
    if not endpoint or not key:
        raise ValueError("AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY must be set")
    # Azure OpenAI's v1 API is OpenAI-compatible at <endpoint>/openai/v1/.
    return openai.OpenAI(
        api_key=key, base_url=f"{endpoint}/openai/v1/", max_retries=0, timeout=timeout
    )


def make_async_client(
    provider: Provider | None = None, max_retries: int = 6, *, throttle: bool = False
) -> openai.AsyncOpenAI:
    """Async client for eval libraries that call the model themselves (the Ragas judge).

    Defaults to the judge provider (``JUDGE_PROVIDER``); the SDK's own backoff handles rate
    limits here. ``throttle=True`` sends every HTTP request through the provider's
    :class:`Throttle`, the same one the gateway uses, so agent + judge together stay under the
    limit. Their calls are not Langfuse-traced: they score the agent, they are not the agent.
    """
    provider = provider or judge_provider()[0]
    sync = make_client(provider)
    http_client = None
    if throttle:
        gate = throttle_for(provider)

        async def _wait(_request: Any) -> None:
            await gate.acquire_async()

        http_client = openai.DefaultAsyncHttpxClient(event_hooks={"request": [_wait]})
    return openai.AsyncOpenAI(
        api_key=sync.api_key,
        base_url=sync.base_url,
        max_retries=max_retries,
        timeout=120.0,
        http_client=http_client,
    )


def _retry_after(exc: Exception) -> float | None:
    value = _headers(exc).get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


_DURATION = re.compile(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?$")


def parse_reset(value: Any) -> float | None:
    """Groq's reset times ("2m59.56s", "7.66s", "1h2m", "250ms") in seconds."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("ms"):
        try:
            return float(text[:-2]) / 1000
        except ValueError:
            return None
    try:
        return float(text)
    except ValueError:
        pass
    m = _DURATION.match(text)
    if not m or not any(m.groups()):
        return None
    h, mins, secs = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mins * 60 + secs


def _int_header(headers: Any, name: str) -> int | None:
    try:
        return int(float(headers.get(name)))
    except (TypeError, ValueError):
        return None


class _WouldWait(Exception):  # noqa: N818 - internal signal, never leaves the gateway
    """This provider has no free slot soon and another provider can answer now."""

    def __init__(self, wait_s: float) -> None:
        super().__init__(f"next slot in {wait_s:.0f}s")
        self.wait_s = wait_s


class Throttle:
    """At most ``rpm`` requests per rolling minute, plus an optional "not before" time.

    One per provider per process (:func:`throttle_for`), shared by every gateway and the Ragas
    judge, so the whole eval run stays under the provider's limit.
    """

    def __init__(self, rpm: int) -> None:
        self.rpm = rpm
        self.not_before = 0.0
        self._sent: deque[float] = deque()
        self._lock = threading.Lock()

    def wait_time(self, now: float) -> float:
        """Seconds to wait before the next request may go (0 = now). Doesn't reserve a slot."""
        while self._sent and now - self._sent[0] >= 60.0:
            self._sent.popleft()
        wait = max(self.not_before - now, 0.0)
        if self.rpm > 0 and len(self._sent) >= self.rpm:
            wait = max(wait, self._sent[0] + 60.0 - now)
        return wait

    def acquire(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        max_wait: float | None = None,
    ) -> float:
        """Wait for a slot, take it, and return how long we waited. With ``max_wait``, a longer
        wait raises :class:`_WouldWait` instead (no slot taken), so another provider can answer."""
        waited = 0.0
        while True:
            with self._lock:
                wait = self.wait_time(clock())
                if wait <= 0:
                    self._sent.append(clock())
                    return waited
            if max_wait is not None and waited + wait > max_wait:
                raise _WouldWait(wait)
            sleep(wait)
            waited += wait

    async def acquire_async(self) -> float:
        import asyncio

        waited = 0.0
        while True:
            with self._lock:
                wait = self.wait_time(time.monotonic())
                if wait <= 0:
                    self._sent.append(time.monotonic())
                    return waited
            await asyncio.sleep(wait)
            waited += wait


_throttles: dict[str, Throttle] = {}
_throttles_lock = threading.Lock()


def throttle_for(provider: str) -> Throttle:
    with _throttles_lock:
        if provider not in _throttles:
            _throttles[provider] = Throttle(requests_per_minute(provider))
        return _throttles[provider]


# Providers resting after a 429: (provider, model) -> monotonic time until which to skip them.
_resting: dict[tuple[str, str], float] = {}


def _rest(provider: str, model: str, seconds: float, clock: Callable[[], float]) -> None:
    _resting[(provider, model)] = max(_resting.get((provider, model), 0.0), clock() + seconds)


def _is_resting(provider: str, model: str, clock: Callable[[], float]) -> bool:
    return _resting.get((provider, model), 0.0) > clock()


def reset_provider_state() -> None:
    """Forget throttles and resting providers (tests, or after settings change)."""
    with _throttles_lock:
        _throttles.clear()
    _resting.clear()


@dataclass
class Route:
    """One provider + model the gateway may call, with its client (built on first use)."""

    provider: Provider
    model: str
    client: Any | None = None

    def get_client(self) -> Any:
        if self.client is None:
            self.client = make_client(self.provider)
        return self.client


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for ``response_format``: no extra keys anywhere (structured output)."""

    def close(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object":
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}))
            for value in node.values():
                close(value)
        elif isinstance(node, list):
            for value in node:
                close(value)

    schema = model.model_json_schema()
    close(schema)
    return schema


class LLMGateway:
    """Calls the model. Built from settings (``LLMGateway()``: the provider list, with fallback)
    or for one provider (``provider=``/``model=``/``client=``: no fallback, no throttle when a
    test client is passed)."""

    def __init__(
        self,
        *,
        provider: Provider | None = None,
        model: str | None = None,
        client: Any | None = None,
        routes: Sequence[Route] | None = None,
        fallback: bool | None = None,
        throttle: bool | None = None,
        max_retries: int | None = None,
        backoff_base: float = 1.0,
        backoff_cap: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if routes is not None:
            self.routes = list(routes)
            default_fallback = len(self.routes) > 1
        elif provider is not None or model is not None:
            env_provider, env_model = _settings() if provider is None or model is None else ("", "")
            self.routes = [Route(provider or env_provider, model or env_model, client)]  # type: ignore[arg-type]
            default_fallback = False
        else:
            self.routes = [Route(p, m) for p, m in provider_list()]
            self.routes[0].client = client
            default_fallback = fallback_enabled()
        if not self.routes:
            raise ValueError("the gateway needs at least one provider")
        self.fallback = default_fallback if fallback is None else fallback
        self.throttle = (client is None and routes is None) if throttle is None else throttle
        self.max_retries = (
            int(os.environ.get("LLM_MAX_RETRIES", "5")) if max_retries is None else max_retries
        )
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self._sleep = sleep
        self._clock = clock
        self.last_route: Route | None = None
        self.requests_left_today: int | None = None  # Groq x-ratelimit-remaining-requests

    @property
    def provider(self) -> Provider:
        """The primary provider (the only one when fallback is off)."""
        return self.routes[0].provider

    @property
    def model(self) -> str:
        return self.routes[0].model

    @property
    def client(self) -> Any:
        return self.routes[0].get_client()

    # ------------------------------------------------------------------ core call
    def _ordered_routes(self) -> list[Route]:
        if not self.fallback:
            return self.routes[:1]
        ready = [r for r in self.routes if not _is_resting(r.provider, r.model, self._clock)]
        return ready + [r for r in self.routes if all(r is not x for x in ready)]

    def _create(self, **kwargs: Any) -> tuple[Any, Route]:
        """Send the request to the first provider that answers; returns (response, route)."""
        routes = self._ordered_routes()
        for i, route in enumerate(routes):
            later = routes[i + 1 :]
            # A resting provider would only refuse: then waiting for this one's slot is better.
            spare = any(not _is_resting(r.provider, r.model, self._clock) for r in later)
            max_wait = MAX_SLOT_WAIT_S if spare else None
            try:
                response = self._create_on(
                    route, can_switch=bool(later), max_wait=max_wait, **kwargs
                )
                self.last_route = route
                return response, route
            except _RateLimited as signal:
                _rest(route.provider, route.model, signal.rest_s, self._clock)
                nxt = routes[i + 1]
                log.warning(
                    "%s/%s rate-limited (%s); trying %s/%s",
                    route.provider, route.model, type(signal.cause).__name__,
                    nxt.provider, nxt.model,
                )  # fmt: skip
            except _WouldWait as signal:
                # Our own throttle, not an error: nothing was sent and the provider doesn't rest.
                log.info("%s/%s: %s; trying the next provider", route.provider, route.model, signal)
        raise AssertionError("unreachable")

    def _create_on(
        self, route: Route, *, can_switch: bool, max_wait: float | None, **kwargs: Any
    ) -> Any:
        attempt = 0
        while True:
            if self.throttle:
                throttle_for(route.provider).acquire(self._clock, self._sleep, max_wait)
            try:
                response, headers = self._send(route, **kwargs)
                self._read_rate_headers(route, headers)
                return response
            except RETRYABLE as exc:
                daily = is_daily_limit(exc)
                if can_switch and isinstance(exc, openai.RateLimitError):
                    raise _RateLimited(exc, self._rest_time(exc, daily)) from exc
                if daily:
                    raise QuotaExhausted(
                        f"{route.provider} daily quota exhausted for {route.model}: {exc}"
                    ) from exc
                if attempt >= self.max_retries:
                    raise LLMError(f"{route.provider} failed after {attempt + 1} tries") from exc
                delay = _retry_after(exc)
                if delay is None:
                    delay = min(self.backoff_cap, self.backoff_base * 2**attempt)
                    delay *= random.uniform(0.5, 1.0)  # noqa: S311 - jitter, not crypto
                log.warning("LLM %s, retry %d in %.1fs", type(exc).__name__, attempt + 1, delay)
                self._sleep(min(delay, self.backoff_cap))
                attempt += 1

    @staticmethod
    def _send(route: Route, **kwargs: Any) -> tuple[Any, Any]:
        """One request. Real OpenAI clients go through ``with_raw_response`` for the headers."""
        client = route.get_client()
        reasoning = kwargs.pop("_reasoning", None)
        extra = REASONING_OPTIONS.get(route.provider, {}).get(reasoning or "")
        if extra:
            kwargs["extra_body"] = {**kwargs.get("extra_body", {}), **extra}
        if isinstance(client, openai.OpenAI):
            raw = client.chat.completions.with_raw_response.create(model=route.model, **kwargs)
            return raw.parse(), raw.headers
        return client.chat.completions.create(model=route.model, **kwargs), {}

    def _read_rate_headers(self, route: Route, headers: Any) -> None:
        """Groq's ``x-ratelimit-*``: requests left today and tokens left this minute."""
        left = _int_header(headers, "x-ratelimit-remaining-requests")
        if left is not None:
            self.requests_left_today = left
            if left <= 0:
                reset = parse_reset(headers.get("x-ratelimit-reset-requests"))
                _rest(route.provider, route.model, reset or REST_AFTER_DAILY_LIMIT_S, self._clock)
        tokens = _int_header(headers, "x-ratelimit-remaining-tokens")
        if self.throttle and tokens is not None and tokens < MIN_TOKENS_LEFT:
            reset = parse_reset(headers.get("x-ratelimit-reset-tokens"))
            if reset:
                gate = throttle_for(route.provider)
                gate.not_before = max(gate.not_before, self._clock() + reset)

    @staticmethod
    def _rest_time(exc: Exception, daily: bool) -> float:
        wait = _retry_after(exc)
        if wait is None:
            wait = parse_reset(_headers(exc).get("x-ratelimit-reset-requests" if daily else ""))
        if wait is None:
            wait = REST_AFTER_DAILY_LIMIT_S if daily else REST_AFTER_RATE_LIMIT_S
        return wait

    def _create_checked(self, **kwargs: Any) -> tuple[Any, Route]:
        """``_create``, plus one retry when the provider rejects the model's own tool call.

        Groq answers 400 ``tool_use_failed`` when the model calls a tool with arguments that
        don't fit its schema (e.g. a ``topic`` outside the enum). That is the model's mistake,
        not a failed call: try once more, then raise :class:`ModelOutputRejected` (an
        ``LLMError``) so the agent falls back politely and an eval scores it as a wrong answer.
        A rejected tool call never switches provider (only rate limits do).
        """
        for attempt in range(2):
            try:
                return self._create(**kwargs)
            except openai.BadRequestError as exc:
                if not (kwargs.get("tools") and _error_code(exc) == "tool_use_failed"):
                    raise
                log.warning("model tool call rejected by the provider (try %d)", attempt + 1)
                if attempt == 1:
                    raise ModelOutputRejected(f"invalid tool call: {exc}") from exc
        raise AssertionError("unreachable")

    def chat(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        prompt: Prompt,
        budget: CallBudget | None = None,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
        name: str | None = None,
        reasoning: str | None = None,
    ) -> ChatResult:
        """One logical LLM call, traced as a Langfuse generation.

        ``reasoning`` ("off" | "low") lowers a reasoning model's thinking where the provider
        supports it (NIM Nemotron; see :data:`REASONING_OPTIONS`); other providers ignore it.
        """
        if budget is not None:
            budget.consume()
        kwargs: dict[str, Any] = {"messages": list(messages)}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if response_format is not None:
            kwargs["response_format"] = response_format
        temp = temperature if temperature is not None else prompt.config.get("temperature")
        if temp is not None:
            kwargs["temperature"] = temp

        meta = {
            "provider": self.provider,
            "prompt_name": prompt.name,
            "prompt_version": prompt.version,
            "prompt_source": prompt.source,
        }
        if budget is not None:
            meta["budget_used"] = str(budget.used)
        if reasoning:
            meta["reasoning"] = reasoning
            kwargs["_reasoning"] = reasoning
        with tracing.observe(
            name or f"llm.{prompt.name}",
            "generation",
            input=list(messages),
            metadata=meta,
            model=self.model,
            model_parameters={k: v for k, v in kwargs.items() if k == "temperature"},
            prompt=prompt.langfuse_prompt,
        ) as gen:
            try:
                response, route = self._create_checked(**kwargs)
            except Exception as exc:
                gen.update(level="ERROR", status_message=str(exc))
                if not isinstance(exc, ModelOutputRejected):
                    _failures.append(exc)
                raise
            choice = response.choices[0]
            usage = getattr(response, "usage", None)
            usage_details = {
                "input": int(getattr(usage, "prompt_tokens", 0) or 0),
                "output": int(getattr(usage, "completion_tokens", 0) or 0),
            }
            out: Any = choice.message.content
            if choice.message.tool_calls:
                out = {
                    "content": choice.message.content,
                    "tool_calls": [
                        {"name": tc.function.name, "arguments": tc.function.arguments}
                        for tc in choice.message.tool_calls
                    ],
                }
            gen.update(
                output=out,
                usage_details=usage_details,
                model=route.model,
                metadata={
                    **meta,
                    "provider": route.provider,
                    "fallback": route is not self.routes[0],
                },
            )
            tracing.tag_trace(gen, [f"provider:{route.provider}"])
        return ChatResult(
            message=choice.message,
            model=getattr(response, "model", route.model),
            usage=usage_details,
            provider=route.provider,
        )

    def structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[T],
        *,
        prompt: Prompt,
        budget: CallBudget | None = None,
        name: str | None = None,
        reasoning: str | None = None,
    ) -> T:
        """Structured output: JSON-schema response, validated by Pydantic, one repair try."""
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": strict_schema(schema)},
        }
        convo = list(messages)
        for attempt in range(2):
            try:
                result = self.chat(
                    convo,
                    prompt=prompt,
                    budget=budget,
                    response_format=response_format,
                    name=name,
                    reasoning=reasoning,
                )
            except openai.BadRequestError as exc:
                if not is_schema_rejection(exc):
                    raise
                # The model answered, but not in the schema: a wrong answer, not a failed call.
                _forget_failure(exc)
                if attempt == 1:
                    raise LLMError(f"{schema.__name__}: output did not match the schema") from exc
                convo += [
                    {
                        "role": "user",
                        "content": "Your last reply did not match the JSON schema. "
                        "Reply with one JSON object that matches it exactly.",
                    }
                ]
                continue
            try:
                return schema.model_validate_json(_strip_fences(result.content))
            except (ValidationError, json.JSONDecodeError) as exc:
                if attempt == 1:
                    raise LLMError(f"{schema.__name__}: invalid structured output") from exc
                convo += [
                    {"role": "assistant", "content": result.content},
                    {
                        "role": "user",
                        "content": "That was not valid JSON for the schema. "
                        f"Errors: {exc}. Reply with the JSON object only.",
                    },
                ]
        raise AssertionError("unreachable")


def _error_code(exc: BaseException) -> str | None:
    """The provider's error code (``error.code`` in the body), or a known code in the text."""
    body = getattr(exc, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else None
    code = err.get("code") if isinstance(err, dict) else None
    if code:
        return str(code)
    text = str(exc).lower()
    for known in ("json_validate_failed", "tool_use_failed"):
        if known in text:
            return known
    if "tool call validation failed" in text:
        return "tool_use_failed"
    return None


def is_schema_rejection(exc: BaseException) -> bool:
    """Groq's 400 ``json_validate_failed``: the model's output did not fit the JSON schema."""
    return _error_code(exc) == "json_validate_failed"


def _forget_failure(exc: BaseException) -> None:
    try:
        _failures.remove(exc)  # type: ignore[arg-type]
    except ValueError:
        pass


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


_default: LLMGateway | None = None


def eval_gateway(**kwargs: Any) -> LLMGateway:
    """The gateway every eval uses: exactly one provider + model (:func:`eval_provider`), no
    fallback, throttled. A missing key fails here; an unavailable provider fails the run."""
    provider, model = eval_provider()
    return LLMGateway(provider=provider, model=model, fallback=False, throttle=True, **kwargs)


def default_gateway() -> LLMGateway:
    global _default
    if _default is None:
        _default = LLMGateway()
    return _default
