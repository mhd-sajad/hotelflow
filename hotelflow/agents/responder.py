"""Responder (SPEC §5.2, AC-14): one combined reply from all of the turn's task results.

* **One task with a reply, nothing else** (the usual case): its reply is used as it is, with
  no LLM call. Reservation texts are already phrased and fact-checked by the workflow, and the
  BR-22 sentence and the BR-41 apology must stay exact.
* **Several results, or a smalltalk task:** the LLM (``responder`` prompt, no tools) writes one
  reply from the results, in the guest's language. The reply is kept only if it keeps every
  amount, reference and exact date of every result and adds none (:func:`readback.fact_tokens`),
  keeps the fixed sentences (BR-22, BR-41) and passes the output guard; otherwise the results
  are joined by code (:func:`code_reply`).
* **Skipped tasks** (condition not met or not checkable, after a hand-off) and a **deferred**
  second booking request carry a code-built reply (``agents/coordinator.py``), so the guest hears
  why, and is offered to book anyway when the condition could not be checked.
* **Read-backs** (``proposed``) and the confirm re-ask are never reworded: they go last, word for
  word, after the rest of the reply, so the guest answers exactly what was quoted (BR-20).
* **Waiting for "yes":** if a read-back from an earlier turn is still waiting (the guest asked
  something else meanwhile), the reply ends with :data:`PENDING_REMINDER` (code text), and the
  turn goes back to the confirm gate.

The final reply is stored as ``task_results["responder"]``; ``output_guard`` checks it and adds
it to ``messages``.
"""

from __future__ import annotations

import json
from typing import Any

from langgraph.runtime import Runtime
from pydantic import BaseModel, ConfigDict

from hotelflow.agents import reservation
from hotelflow.agents.citations import source_line, split_sources
from hotelflow.agents.handoff import APOLOGY, ASK_PHONE
from hotelflow.agents.state import GuestDeps, GuestState
from hotelflow.guards.output import check_output
from hotelflow.llm import tracing
from hotelflow.llm.gateway import LLMError, fast_reasoning
from hotelflow.llm.prompts import get_prompt
from hotelflow.tools import readback
from hotelflow.tools.booking import NOT_VERIFIED_MESSAGE

RESULT_KEY = "responder"
GATE_STATUSES = frozenset({"proposed", "reask"})
GREETING = (
    "Hello! I can help you book a stay, change, extend or cancel a booking, or answer "
    "questions about the hotel. What can I do for you?"
)
# A bare "yes" / "ok" / "thanks" later in a conversation (e.g. after a finished booking) is
# acknowledged, never answered with the opening greeting (owner QA, 16 Dec).
ACKNOWLEDGEMENT = "You're all set. Is there anything else I can help you with?"
PENDING_REMINDER = (
    "Your booking details above are still waiting for your answer: reply yes to go ahead, or "
    "no to drop them."
)
EXACT_SENTENCES = (NOT_VERIFIED_MESSAGE, APOLOGY, ASK_PHONE)


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str


def turn_results(state: GuestState) -> list[dict[str, Any]]:
    """This turn's task results, in plan order (stale ids from earlier turns are ignored)."""
    results = state.get("task_results") or {}
    out = []
    for task in state.get("plan") or []:
        r = results.get(str(task["id"])) or {}
        if r.get("status") in (None, "pending", "running", "replanned"):
            continue
        out.append({"id": task["id"], "agent": task.get("agent"), **r})
    return out


def waiting_for_yes(state: GuestState) -> bool:
    """A read-back is waiting at the confirm gate."""
    return (
        bool(state.get("pending_action")) and (state.get("draft") or {}).get("status") == "proposed"
    )


def code_reply(results: list[dict[str, Any]], empty: str = GREETING) -> str:
    """The safe combination: every reply as written, in plan order; ``empty`` when no task has
    a text (smalltalk only)."""
    parts = [str(r["reply"]).strip() for r in results if r.get("reply")]
    if not parts:
        return empty
    return "\n\n".join(parts)


def empty_reply(state: GuestState) -> str:
    """Smalltalk with nothing to say by code: the greeting at the start of a conversation,
    a short acknowledgement once the assistant has already replied."""
    said = any(m.get("role") == "assistant" for m in (state.get("messages") or []))
    return ACKNOWLEDGEMENT if said else GREETING


def _facts(results: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for r in results:
        out |= readback.fact_tokens(str(r.get("reply") or ""))
    return out


def reply_keeps_facts(text: str, results: list[dict[str, Any]]) -> bool:
    """Same amounts, references and dates as the results, no more and no fewer; fixed
    sentences kept word for word."""
    if readback.fact_tokens(text) != _facts(results):
        return False
    joined = "\n".join(str(r.get("reply") or "") for r in results)
    return all(s in text for s in EXACT_SENTENCES if s in joined)


def _for_prompt(results: list[dict[str, Any]]) -> str:
    rows = []
    for r in results:
        # The goal repeats the guest's words: never hand their full phone to the LLM to repeat.
        row = {
            "task": readback.hide_phones(str(r.get("goal") or r.get("agent"))),
            "agent": r.get("agent"),
        }
        row["status"] = r.get("status")
        if r.get("reply"):
            row["result"] = r["reply"]
        if r.get("reason"):
            row["reason"] = r["reason"]
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False, indent=1)


def responder(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """One reply for the whole turn (SPEC §5.2)."""
    deps = runtime.context
    # Tasks with something to say (a task skipped without a text, e.g. after a hand-off, has
    # nothing for the guest: the hand-off apology covers it).
    every = [r for r in turn_results(state) if r.get("reply") or r.get("status") == "smalltalk"]
    # A read-back (or its re-ask) is never reworded here: it goes last, word for word, so the
    # guest says "yes" to exactly what the workflow quoted (BR-20).
    gate = [r for r in every if r.get("status") in GATE_STATUSES]
    results = [r for r in every if r.get("status") not in GATE_STATUSES]
    with_reply = [r for r in every if r.get("reply")]
    needs_llm = len(results) > 1 or any(r.get("status") == "smalltalk" for r in results)
    update: dict[str, Any] = {}
    used = "single"
    if not results:
        text = ""
    elif not needs_llm:
        text = code_reply(results, empty_reply(state))
    else:
        text, used, update = _llm_reply(state, deps, results)
    parts = [text] if text else []
    parts += [str(r["reply"]).strip() for r in gate]
    if waiting_for_yes(state) and not gate:
        parts.append(PENDING_REMINDER)
    text = "\n\n".join(parts) or empty_reply(state)
    with tracing.observe("node.responder", "span") as obs:
        obs.update(output={"used": used, "tasks": len(results), "with_reply": len(with_reply)})
    return {
        **update,
        "task_results": {RESULT_KEY: {"agent": "responder", "status": used, "reply": text}},
    }


def _llm_reply(
    state: GuestState, deps: GuestDeps, results: list[dict[str, Any]]
) -> tuple[str, str, dict[str, Any]]:
    reservation._sync_budget(state, deps)
    # Source lines are code (agents/citations.py): taken out before the LLM combines the
    # results and put back after it, so a citation never depends on the model (owner, 16 Dec).
    titles: list[str] = []
    plain_results = []
    for r in results:
        body, named = split_sources(str(r.get("reply") or ""))
        titles += [t for t in named if t not in titles]
        plain_results.append({**r, "reply": body} if r.get("reply") else r)
    prompt = get_prompt("responder")
    try:
        out = deps.gateway.structured(
            prompt.compile(
                hotel_name=reservation._hotel_name(deps),
                language=state.get("language") or "en",
                history=reservation._history(state),
                message=reservation._last_user_text(state),
                results=_for_prompt(plain_results),
            ),
            Reply,
            prompt=prompt,
            budget=deps.budget,
            name="llm.responder",
            reasoning=fast_reasoning(),
        )
    except LLMError:
        return code_reply(results, empty_reply(state)), "code", {"llm_calls": deps.budget.used}
    update = reservation._llm_update(state, deps, prompt.name, prompt.version)
    text = out.message.strip()
    if not text or not reply_keeps_facts(text, plain_results):
        return code_reply(results, empty_reply(state)), "code", update
    check = check_output(
        text, reservation.this_turn_log(state), own_phones=reservation._own_phones(state)
    )
    if not check.ok:
        return code_reply(results, empty_reply(state)), "code", update
    if titles:
        text = f"{text}\n\n{source_line(titles)}"
    return text, "llm", update
