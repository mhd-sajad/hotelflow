# 7. LLM gateway

[Guide index](00-index.md) · Previous: [6. Tools and prompts](06-tools-and-prompts.md) · Next: [8. RAG](08-rag.md)

**What and why, in three sentences.** Every call to a language model goes through one file. That file picks the provider, waits when a limit is near, retries on failures, counts calls and records a trace. With everything in one place, changing the provider is a setting and not a code change.

Main file: `hotelflow/llm/gateway.py`. Tests: `tests/unit/test_gateway.py` and `tests/unit/test_gateway_providers.py`.

---

## 7.1 Two providers

| | First choice | Fallback |
|---|---|---|
| Service | Groq | NVIDIA NIM |
| Model | `openai/gpt-oss-120b` | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Why | Very fast | Free, with a higher request limit |
| Our limit per minute | 10 requests | 38 requests |
| Weak point | Free tier: 100 requests a day per model and 8,000 tokens a minute | Slower, and it varies a lot |

Both speak the same language: the **OpenAI-compatible API**. So one client library works for both, and also for Ollama (models on your own laptop) and Azure OpenAI. The order comes from one setting:

```bash
LLM_PROVIDERS=groq:openai/gpt-oss-120b,nim:nvidia/nemotron-3.5-super-vl-120b-a12b
```

> **Token**: a piece of a word. Models read and write tokens, and limits are counted in them. **Quota**: how much you may use in a period. **429**: the web status code for "too many requests".

A detail for the exam: `.env.example` uses only NIM, so practice does not use up the Groq quota. `scripts/demo.sh mode groq` switches to Groq first. The Azure deployment uses Groq first.

## 7.2 When does it switch to NIM?

The first rule was: **only on a 429**, meaning that Groq says "limit reached". You may still remember it that way, and some comments (for example in `.env.example`) still say it. Since 27 December there is a second case (`SPEC.md` v2.24, `docs/decisions.md`):

| Case | What happens |
|---|---|
| Groq answers 429 | Go to NIM at once. Groq rests: for the time Groq names, or 60 seconds, or 10 minutes for a daily limit |
| Groq's next free slot is more than **2 seconds** away | Go to NIM without asking Groq. Groq does not rest and is tried again next time |
| Timeout, lost connection, server error (5xx) | Retry the **same** provider with growing pauses |
| The model gives a **wrong** or badly formed answer | **No** switch. One repair try with the same setup |
| A wrong key or a bad request (401, 400) | No switch. This is a bug or a setting and must be visible |

**Why not switch on every error?** Because that would hide problems. If a prompt confuses Groq's model, I want to see it and fix it. Only "this provider has no capacity now" is a reason to go elsewhere.

**Why the 2-second rule?** One chat turn makes about 3 to 5 calls, and Groq allows 10 a minute. After two or three turns the gateway waited politely for the next free slot, and live replies took 51 to 63 seconds, although NIM was free.

This is the core loop:

From `hotelflow/llm/gateway.py`, lines 559 to 575:

<!-- fmt: off -->
```python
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
```
<!-- fmt: on -->

- `_ordered_routes()` returns the providers in order. A resting provider goes to the end.
- `spare` is true if a later provider can answer now.
- `max_wait` is 2 seconds if there is a spare one. Otherwise there is no limit, because waiting is then the best option.
- `_create_on(...)` sends the request.
- On `_RateLimited`, the provider rests, and the loop goes on with the next one.
- A few lines later, `_WouldWait` is the 2-second case: go on, but no rest.

## 7.3 The throttle

A **throttle** slows us down before the provider has to refuse. For each provider the gateway remembers the requests of the last minute. It also reads the headers of Groq's answers, which say how many requests and tokens are left. With fewer than 1,500 tokens left in the current minute, it waits for the next window.

Why not just send and wait for a 429? On Groq's free tier, refused requests are expensive. The decision log notes that each 429 costs one of the 100 daily requests.

## 7.4 Retries

From `hotelflow/llm/gateway.py`, lines 597 to 613:

```python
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
```

- `RETRYABLE` is a fixed list: rate limit, timeout, lost connection and server error.
- If it is a rate limit and there is another provider, switch at once.
- If the daily limit is gone and there is no other provider, raise `QuotaExhausted`. Retrying today would not help.
- `max_retries` is 5.
- `delay` uses the waiting time the provider names. If there is none, it doubles: 1, 2, 4, 8 seconds, at most 30. This is **exponential backoff**.
- `random.uniform(0.5, 1.0)` is **jitter**: a random part, so that many clients do not retry at the same moment.

If everything fails, the guest reads: "Reception is very busy right now. Please try again in a minute."

## 7.5 The call budget

Each conversation may use at most **40** model calls (`LLM_CALL_BUDGET`). This protects the free quota from endless chats. The count is part of the graph state (`llm_calls`), so it also holds after a restart.

## 7.6 Why there is no answer cache

A **cache** stores answers and reuses them. It would save quota. I decided against it for three reasons (`docs/decisions.md`, 15 Dec):

1. **Privacy.** An answer for one hotel could be shown at another hotel.
2. **Old documents.** If the manager uploads a new PDF, a cached answer still has the old rule.
3. **Live data.** Prices and free rooms change. A cached "yes, a Deluxe is free" can be wrong a minute later.

What *is* cached: the prompt texts, for five minutes. They are the same for everybody and hold no guest data.

## 7.7 How long does a reply take?

| Situation | Measured |
|---|---|
| Evaluation on NIM, 40 conversations, 87 turns | Half of the turns under 15.6 s, 95 % under 73.7 s |
| Later evaluation on NIM, 43 conversations | Half under 19.3 s, 95 % under 44.3 s |
| "yes" on the live site when Groq was busy, before the fixed text | 12.6 s |
| "yes" in my local run, with the fixed text | 0.1 to 0.3 s |

The first three rows are from `docs/test-report.md` and `docs/decisions.md`. The number under which half of the values fall is called **p50**. **p95** is the same for 95 %.

What makes replies faster: fewer model calls (a plain "yes" uses none), Groq as first choice, and no waiting for a slot. What would help most: a paid plan with higher limits.

## 7.8 Tests and evaluations

- The normal tests never call a real model. They use scripted answers from `tests/fakes.py`.
- Evaluations use **exactly one** provider and no fallback. Otherwise nobody could say which model earned a score.
- If the daily quota ends during an evaluation, the program stops with exit code 75. CI shows this as a warning and not as a failed test.

## 7.9 The running example

"Is breakfast available? If yes, book me a Deluxe for this weekend" needed 8 model calls in turn 1, 3 in turn 2 and none in turn 3. With Groq's 10 requests a minute, a fast guest reaches the limit in the second turn, and NIM takes over without the guest noticing anything except the speed.

## 7.10 History worth knowing

- NIM no longer offers `gpt-oss-120b`. It has answered "410 Gone" since 3 September 2026. That is why the fallback is a different model.
- A larger NVIDIA model (Nemotron 3 Ultra 550B) also passed the checks but needed up to 16 seconds per call. Too slow for a fallback.
- Two models means two behaviours. All final agent evaluations ran on Nemotron. The Groq model was measured only on the 20 core document questions ([chapter 12](12-testing-and-evaluation.md)).

## Remember this

- Groq first, NIM when Groq says 429 **or** when its next slot is more than 2 seconds away.
- A wrong answer never switches the provider.
- 5 retries, waiting 1 s to 30 s, with jitter. 40 calls per conversation. No answer cache.
