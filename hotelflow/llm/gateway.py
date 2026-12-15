"""The one LLM gateway (SPEC §9.1, CLAUDE.md §5.5). No other module calls a provider SDK.

* One OpenAI-compatible client. ``LLM_PROVIDER`` ∈ {groq, ollama, azure} picks the base URL and
  key; ``LLM_MODEL`` picks the model (or the Azure deployment).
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
  and latency; ``hotel_id``/``conversation_id`` come from the current trace scope.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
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

Provider = Literal["groq", "ollama", "azure"]
T = TypeVar("T", bound=BaseModel)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODELS: dict[str, str] = {"groq": "openai/gpt-oss-120b", "ollama": "llama3.1:8b"}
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

    @property
    def content(self) -> str:
        return self.message.content or ""

    @property
    def tool_calls(self) -> list[Any]:
        return list(self.message.tool_calls or [])


def _settings() -> tuple[Provider, str]:
    provider = os.environ.get("LLM_PROVIDER", "groq").lower()
    if provider not in ("groq", "ollama", "azure"):
        raise ValueError(f"LLM_PROVIDER must be groq, ollama or azure, not {provider!r}")
    model = os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(provider, "")
    if not model:
        raise ValueError("LLM_MODEL must be set (for azure: the deployment name)")
    return provider, model  # type: ignore[return-value]


def make_client(provider: Provider, timeout: float = 60.0) -> openai.OpenAI:
    """OpenAI-compatible client for the provider. SDK retries are off; the gateway retries."""
    if provider == "groq":
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise ValueError("GROQ_API_KEY is not set")
        return openai.OpenAI(api_key=key, base_url=GROQ_BASE_URL, max_retries=0, timeout=timeout)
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


def make_async_client(provider: Provider | None = None, max_retries: int = 6) -> openai.AsyncOpenAI:
    """Async client for eval libraries that call the model themselves (Ragas, DeepEval).

    Same provider settings as the gateway; the SDK's own backoff handles rate limits here.
    Their calls are not Langfuse-traced: they score the agent, they are not the agent.
    """
    provider = provider or _settings()[0]
    sync = make_client(provider)
    return openai.AsyncOpenAI(
        api_key=sync.api_key, base_url=sync.base_url, max_retries=max_retries, timeout=120.0
    )


def _retry_after(exc: Exception) -> float | None:
    value = _headers(exc).get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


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
    def __init__(
        self,
        *,
        provider: Provider | None = None,
        model: str | None = None,
        client: Any | None = None,
        max_retries: int | None = None,
        backoff_base: float = 1.0,
        backoff_cap: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        env_provider, env_model = _settings() if provider is None or model is None else ("", "")
        self.provider: Provider = provider or env_provider  # type: ignore[assignment]
        self.model = model or env_model
        self._client = client
        self.max_retries = (
            int(os.environ.get("LLM_MAX_RETRIES", "5")) if max_retries is None else max_retries
        )
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self._sleep = sleep

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = make_client(self.provider)
        return self._client

    # ------------------------------------------------------------------ core call
    def _create(self, **kwargs: Any) -> Any:
        attempt = 0
        while True:
            try:
                return self.client.chat.completions.create(model=self.model, **kwargs)
            except RETRYABLE as exc:
                if is_daily_limit(exc):
                    raise QuotaExhausted(
                        f"{self.provider} daily quota exhausted for {self.model}: {exc}"
                    ) from exc
                if attempt >= self.max_retries:
                    raise LLMError(f"{self.provider} failed after {attempt + 1} tries") from exc
                delay = _retry_after(exc)
                if delay is None:
                    delay = min(self.backoff_cap, self.backoff_base * 2**attempt)
                    delay *= random.uniform(0.5, 1.0)  # noqa: S311 - jitter, not crypto
                log.warning("LLM %s, retry %d in %.1fs", type(exc).__name__, attempt + 1, delay)
                self._sleep(min(delay, self.backoff_cap))
                attempt += 1

    def _create_checked(self, **kwargs: Any) -> Any:
        """``_create``, plus one retry when the provider rejects the model's own tool call.

        Groq answers 400 ``tool_use_failed`` when the model calls a tool with arguments that
        don't fit its schema (e.g. a ``topic`` outside the enum). That is the model's mistake,
        not a failed call: try once more, then raise :class:`ModelOutputRejected` (an
        ``LLMError``) so the agent falls back politely and an eval scores it as a wrong answer.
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
    ) -> ChatResult:
        """One logical LLM call, traced as a Langfuse generation."""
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
                response = self._create_checked(**kwargs)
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
            gen.update(output=out, usage_details=usage_details)
        return ChatResult(
            message=choice.message,
            model=getattr(response, "model", self.model),
            usage=usage_details,
        )

    def structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[T],
        *,
        prompt: Prompt,
        budget: CallBudget | None = None,
        name: str | None = None,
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
                    convo, prompt=prompt, budget=budget, response_format=response_format, name=name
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


def default_gateway() -> LLMGateway:
    global _default
    if _default is None:
        _default = LLMGateway()
    return _default
