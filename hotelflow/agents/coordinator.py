"""Coordinator and ``execute_plan`` (SPEC §5.2, §5.3, AC-14): decompose and delegate.

::

    coordinator (LLM, structured) ─ valid plan ─► execute_plan ─┬► concierge   ─┐
                 └ invalid twice ─► handoff                      ├► reservation ─┤ (back to
                                                                 ├► handoff    ─┤  execute_plan)
                                                                 ├  smalltalk: no node
                                                                 └► responder (all tasks done)

* :func:`coordinator` turns the guest's message into a :class:`Plan` of 1-3 tasks. It never
  calls a tool. The plan is checked by Pydantic and by :func:`plan_problems` (code); an invalid
  plan gets **one retry** (the problems are sent back to the model), then the turn hands off
  (``agent_error``).
* :func:`execute_plan` (code) runs the tasks **in order**, one at a time. It is the loop head of
  the turn: every specialist goes back to it, and it moves on to the next task. A task with a
  ``condition`` runs only if the condition holds for its ``depends_on`` task's result, checked
  by a small structured LLM call (:func:`condition_holds`); a failed or skipped earlier task
  means the condition does not hold. After a hand-off the remaining tasks are skipped.
* Results go to ``task_results`` (merged by task id): ``pending`` → ``running`` (dispatched) →
  the specialist's own status (``answered``, ``asked``, ``proposed``, ``done``, ``handoff``...)
  or ``skipped`` / ``smalltalk``. The responder (``agents/responder.py``) reads them.

``hotel_id`` and the role never enter the prompt or the plan: they stay in the runtime context
(SEC-02). The guest's text is data inside delimiters in the prompt.
"""

from __future__ import annotations

from typing import Any, Literal

from langgraph.runtime import Runtime
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from hotelflow.agents import reservation
from hotelflow.agents.handoff import request_handoff
from hotelflow.agents.state import GuestDeps, GuestState
from hotelflow.llm import tracing
from hotelflow.llm.gateway import LLMError, fast_reasoning
from hotelflow.llm.prompts import get_prompt
from hotelflow.tools import readback

MAX_TASKS = 3  # SPEC §5.3
Agent = Literal["concierge", "reservation", "handoff", "smalltalk"]
HandoffReason = Literal["asked_for_human", "frustrated", "unsupported_request"]
# Statuses that mean "this task did not produce a usable result" for a condition (SPEC §5.3).
NOT_USABLE = frozenset({"skipped", "handoff", "failed", "deferred"})


class PlanTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(description="t1, t2 or t3, in the order the tasks run")
    agent: Agent
    goal: str = Field(description="The task in one self-contained sentence")
    depends_on: str | None = Field(default=None, description="id of an earlier task, or null")
    condition: str | None = Field(
        default=None, description="Run only if this holds for the depends_on task's result"
    )
    handoff_reason: HandoffReason | None = Field(
        default=None, description="Only for agent=handoff: why the guest needs the manager"
    )
    refers_to_earlier: bool | None = Field(
        default=None,
        description="true if the guest accepts or repeats a request from earlier in the chat "
        "(e.g. 'yes, book it anyway'), so the goal carries the details",
    )


class Plan(BaseModel):
    """The coordinator's structured output (SPEC §5.3)."""

    model_config = ConfigDict(extra="forbid")
    tasks: list[PlanTask]
    language: str = Field(description="ISO 639-1 code of the guest's language")


class ConditionCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Literal["yes", "no", "unknown"] = Field(
        description="yes: the result shows the condition is true; no: it shows it is false; "
        "unknown: the result does not say"
    )


# Draft statuses where the workflow waits for the guest's details (SPEC §5.4).
_OPEN_DRAFT = ("asked", "unavailable", "not_verified")


def waiting_for_yes(state: GuestState) -> bool:
    """A read-back is waiting at the confirm gate."""
    draft = state.get("draft") or {}
    return bool(state.get("pending_action")) and draft.get("status") == "proposed"


def plan_problems(plan: Plan) -> list[str]:
    """Code rules a plan must meet (SPEC §5.3). Empty list = valid."""
    problems: list[str] = []
    if not 1 <= len(plan.tasks) <= MAX_TASKS:
        problems.append(f"a plan has 1 to {MAX_TASKS} tasks, not {len(plan.tasks)}")
    seen: list[str] = []
    for task in plan.tasks:
        if task.id in seen:
            problems.append(f"task id {task.id} is used twice")
        if task.depends_on is not None and task.depends_on not in seen:
            problems.append(f"{task.id} depends on {task.depends_on}, which is not an earlier task")
        if task.condition and task.depends_on is None:
            problems.append(f"{task.id} has a condition but no depends_on")
        if not task.goal.strip():
            problems.append(f"{task.id} has an empty goal")
        seen.append(task.id)
    return problems


def _open_question(state: GuestState) -> str:
    """What the assistant is waiting for, so the coordinator can tell an answer from a new ask."""
    draft = state.get("draft") or {}
    if state.get("pending_action"):
        return (
            "The assistant read back a reservation and is waiting for yes or no; the guest's "
            "message is about something else."
        )
    if draft.get("task") and draft.get("status") in _OPEN_DRAFT:
        return (
            f"The assistant asked the guest for details of a reservation request "
            f"({draft['task']}); details such as dates, room type, guests, name, phone or a "
            "booking reference answer it (agent: reservation)."
        )
    if draft.get("status") == "done":
        # The last reservation request is finished (booked, changed, cancelled or looked up).
        # A bare "yes" / "ok" now only acknowledges it; it must not restart that request.
        return (
            "Nothing. The last reservation request is finished; a bare yes, ok or thanks only "
            "acknowledges it (smalltalk), never a request to do it again."
        )
    return "(none)"


def _answers_draft(state: GuestState) -> bool:
    """The workflow is waiting for details of a request it already holds (SPEC §5.4)."""
    draft = state.get("draft") or {}
    return bool(draft.get("task")) and draft.get("status") in _OPEN_DRAFT


def plan_rows(
    plan: Plan, first: int = 1, *, own_goal: bool = False, answers_draft: bool = False
) -> tuple[list[dict[str, Any]], dict[str, dict]]:
    """Plan → state rows, ids renumbered from ``t<first>`` (a re-plan after "yes, and ...").

    A reservation task reads its own goal (``message``) instead of the guest's whole message when
    it refers to an earlier request ("yes, book it anyway": the goal carries the details) or when
    the message holds two booking requests (each must read only its own details).

    ``answers_draft``: the workflow asked for details (or offered other rooms) and the draft holds
    the request so far; the guest's own words answer it, so ``refers_to_earlier`` gives no goal.
    A restated goal could pick up dates the assistant only offered (NIM run, 15 Dec)."""
    ids = {t.id: f"t{first + n}" for n, t in enumerate(plan.tasks)}
    # Two booking requests in one message: each reads its own goal, never the other's details.
    several = sum(t.agent == "reservation" for t in plan.tasks) > 1
    rows: list[dict[str, Any]] = []
    results: dict[str, dict[str, Any]] = {}
    for task in plan.tasks:
        row = task.model_dump(exclude_none=True)
        row["id"] = ids[task.id]
        if task.depends_on:
            row["depends_on"] = ids.get(task.depends_on, task.depends_on)
        earlier = task.refers_to_earlier and not answers_draft
        if task.agent == "reservation" and (earlier or several or own_goal):
            row["message"] = task.goal
        row.pop("refers_to_earlier", None)
        rows.append(row)
        results[row["id"]] = {"agent": task.agent, "status": "pending", "goal": task.goal}
    return rows, results


def _handoff_plan(state: GuestState, reason: str) -> dict[str, Any]:
    """A one-task plan that runs the ``handoff`` node (used by the guards and plan failures)."""
    return {
        "plan": [{"id": "t1", "agent": "handoff", "goal": reason}],
        "current_task": 0,
        "task_results": {"t1": {"agent": "handoff", "status": "running", "goal": reason}},
    }


def coordinator(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """LLM, structured: the plan of 1-3 tasks for this message (SPEC §5.3). No tools."""
    deps = runtime.context
    reservation._sync_budget(state, deps)
    prompt = get_prompt("coordinator")
    old_plan = list(state.get("plan") or [])
    i = int(state.get("current_task") or 0)
    replanning = i < len(old_plan) and old_plan[i].get("agent") == "replan"
    message = reservation._last_user_text(state)
    open_question = _open_question(state)
    if replanning:  # "yes, and ...": plan only the other request, after the finished tasks
        message = str(old_plan[i].get("message") or old_plan[i].get("goal") or "")
        open_question = "(none: the guest's answer to the read-back was already handled)"
    messages = prompt.compile(
        hotel_name=reservation._hotel_name(deps),
        local_now=str(state.get("local_now") or ""),
        open_question=open_question,
        history=reservation._history(state),
        message=message,
    )
    plan: Plan | None = None
    problems: list[str] = []
    with tracing.observe("node.coordinator", "span") as obs:
        for _attempt in range(2):  # one retry on an invalid plan (SPEC §5.3)
            ask = messages
            if problems:
                note = "Your last plan was invalid: " + "; ".join(problems) + ". Fix it."
                ask = [*messages, {"role": "user", "content": note}]
            try:
                plan = deps.gateway.structured(
                    ask,
                    Plan,
                    prompt=prompt,
                    budget=deps.budget,
                    name="llm.coordinator",
                    reasoning=fast_reasoning(),
                )
            except (LLMError, ValidationError) as exc:
                plan, problems = None, [f"no valid plan ({type(exc).__name__})"]
                continue
            problems = plan_problems(plan)
            if not problems:
                break
            plan = None
        obs.update(
            output={
                "plan": plan.model_dump() if plan else None,
                "problems": problems,
            }
        )
    update = reservation._llm_update(state, deps, prompt.name, prompt.version)
    if plan is None:
        update["tool_log"] = [
            {"tool": "coordinator", "ok": False, "code": "invalid_plan", "turn": _turn(state)}
        ]
        if replanning:  # the confirmed booking stands; hand off the other request only
            tid = str(old_plan[i]["id"])
            old_plan[i] = {**old_plan[i], "agent": "handoff"}
            return {
                **update,
                "plan": old_plan,
                "task_results": {tid: {"agent": "handoff", "status": "running"}},
                **request_handoff("agent_error"),
            }
        return {**update, **_handoff_plan(state, "agent_error"), **request_handoff("agent_error")}
    if replanning:
        # ids after the re-plan task's; a booking task reads its goal, not "yes, and ..."
        rows, results = plan_rows(plan, first=i + 2, own_goal=True)
        tid = str(old_plan[i]["id"])
        results[tid] = {"agent": "replan", "status": "replanned", "goal": old_plan[i]["goal"]}
        return {**update, "plan": old_plan[: i + 1] + rows, "current_task": i + 1,
                "task_results": results}  # fmt: skip
    rows, results = plan_rows(plan, answers_draft=_answers_draft(state))
    deferred = (state.get("task_results") or {}).get("deferred") or {}
    if deferred.get("status") == "waiting" and not waiting_for_yes(state):
        results["deferred"] = {"status": "dropped"}  # its read-back is gone (hand-off, guard)
    return {
        **update,
        "plan": rows,
        "current_task": 0,
        "task_results": results,
        "language": (plan.language or "en")[:5].lower(),
    }


def _turn(state: GuestState) -> int:
    return reservation.turn_number(state)


def condition_answer(state: GuestState, deps: GuestDeps, task: dict[str, Any]) -> tuple[str, dict]:
    """Does ``task['condition']`` hold for the earlier task's result? (SPEC §5.3)

    ``yes`` / ``no`` / ``unknown``. Code first: an earlier task that was skipped, failed or
    handed off means ``no``; one with no reply means ``unknown``. Otherwise a small structured
    LLM call reads the earlier result; an LLM error is ``unknown``. Only ``yes`` runs the task
    (never act on a guess, owner 15 Dec). Returns (answer, LLMOps state update).
    """
    dep = (state.get("task_results") or {}).get(str(task.get("depends_on"))) or {}
    if dep.get("status") in NOT_USABLE:
        return "no", {}
    if not dep.get("reply"):
        return "unknown", {}
    reservation._sync_budget(state, deps)
    prompt = get_prompt("plan_condition")
    try:
        out = deps.gateway.structured(
            prompt.compile(
                goal=str(dep.get("goal") or ""),
                result=str(dep.get("reply")),
                condition=str(task.get("condition")),
            ),
            ConditionCheck,
            prompt=prompt,
            budget=deps.budget,
            name="llm.plan_condition",
            reasoning=fast_reasoning(),
        )
    except LLMError:
        return "unknown", {"llm_calls": deps.budget.used}
    return out.answer, reservation._llm_update(state, deps, prompt.name, prompt.version)


def skipped_reply(task: dict[str, Any], answer: str) -> str:
    """Code-built text for a task that did not run because of its condition."""
    goal = readback.hide_phones(str(task.get("goal") or "")).rstrip(".")
    condition = str(task.get("condition") or "").rstrip(".")
    if answer == "unknown":
        offer = (
            " Would you like me to book it anyway? I'll show you the details to confirm first."
            if task.get("agent") == "reservation"
            else " Would you like me to go ahead anyway?"
        )
        return (
            f"I haven't done this yet: {goal}, because I couldn't confirm that {condition}.{offer}"
        )
    return f"I haven't done this: {goal}, because the condition you gave ({condition}) isn't met."


DEFERRED_REPLY = (
    "You also asked: {goal}. One booking request at a time, so I'll start on that right after "
    "you confirm this one."
)
RESERVATION_BUSY = frozenset({"proposed", "asked", "unavailable", "not_verified", "reask"})


def _reservation_busy(state: GuestState, plan: list[dict], results: dict[str, dict]) -> bool:
    """A reservation request of this turn is still open (waiting for yes or for details)."""
    if waiting_for_yes(state):
        return True
    return any(
        t.get("agent") == "reservation"
        and (results.get(str(t["id"])) or {}).get("status") in RESERVATION_BUSY
        for t in plan
    )


def execute_plan(state: GuestState, runtime: Runtime[GuestDeps]) -> dict[str, Any]:
    """Code: run the plan's tasks in order (SPEC §5.3). The loop head of every turn.

    Moves past finished tasks, checks the next task's condition, marks smalltalk tasks (the
    responder answers them, no tools) and dispatches the next real task by setting it to
    ``running``; :func:`route_plan` then sends the graph to its specialist. When no task is left
    the graph goes to the responder.
    """
    deps = runtime.context
    plan = state.get("plan") or []
    results = {k: dict(v) for k, v in (state.get("task_results") or {}).items()}
    changed: dict[str, dict[str, Any]] = {}
    extra: dict[str, Any] = {}
    i = int(state.get("current_task") or 0)
    with tracing.observe("node.execute_plan", "span") as obs:
        while i < len(plan):
            task = plan[i]
            tid = str(task["id"])
            r = results.get(tid) or {"status": "pending"}
            status = r.get("status")
            if status == "running":
                # The specialist came back without a result of its own: nothing to say.
                r = {**r, "status": "done"}
                results[tid] = changed[tid] = r
                status = "done"
            if status != "pending":
                i += 1
                continue
            r = {"agent": task["agent"], "goal": task.get("goal", ""), **r}
            if _handed_off(plan[:i], results):
                r.update(status="skipped", reason="handed off to the manager")
            elif task.get("depends_on") and task.get("condition"):
                answer, llm = condition_answer({**state, "task_results": results}, deps, task)
                extra.update(llm)
                if answer != "yes":
                    why = (
                        "condition not met" if answer == "no" else "condition could not be checked"
                    )
                    r.update(
                        status="skipped",
                        reason=f"{why}: {task['condition']}",
                        reply=skipped_reply(task, answer),
                    )
            elif task.get("depends_on"):
                dep = results.get(str(task["depends_on"])) or {}
                if dep.get("status") in NOT_USABLE:
                    r.update(status="skipped", reason="the earlier task did not finish")
            if (
                r.get("status") == "pending"
                and task["agent"] == "reservation"
                and _reservation_busy(state, plan[:i], results)
            ):
                # One booking request at a time (owner, 15 Dec): it starts after the confirm.
                goal = str(task.get("message") or task.get("goal") or "")
                shown = readback.hide_phones(goal).rstrip(".")  # the goal keeps the real phone
                r.update(status="deferred", reply=DEFERRED_REPLY.format(goal=shown))
                changed["deferred"] = {"status": "waiting", "goal": goal}
            if r.get("status") == "pending":
                if task["agent"] == "smalltalk":
                    r["status"] = "smalltalk"  # SPEC §5.2: no node, the responder answers
                else:
                    r["status"] = "running"
                    results[tid] = changed[tid] = r
                    if task.get("message") and task["agent"] == "reservation":
                        # A deferred request starting now (it is no longer waiting).
                        deferred = results.get("deferred") or {}
                        if (
                            deferred.get("status") == "waiting"
                            and deferred.get("goal") == task["message"]
                        ):
                            changed["deferred"] = {"status": "started"}
                    if task["agent"] == "handoff":
                        extra.update(
                            request_handoff(task.get("handoff_reason") or "asked_for_human")
                        )
                    break
            results[tid] = changed[tid] = r
            i += 1
        obs.update(output={"current_task": i, "results": changed})
    return {**extra, "current_task": i, "task_results": changed}


def _handed_off(done: list[dict[str, Any]], results: dict[str, dict[str, Any]]) -> bool:
    return any((results.get(str(t["id"])) or {}).get("status") == "handoff" for t in done)


def route_plan(state: GuestState) -> str:
    """Code: where ``execute_plan`` sends the graph next."""
    plan = state.get("plan") or []
    i = int(state.get("current_task") or 0)
    if i >= len(plan):
        return "responder"
    task = plan[i]
    agent = task["agent"]
    if agent == "concierge":
        return "concierge"
    if agent == "handoff":
        return "handoff"
    if agent == "replan":
        return "coordinator"
    return reservation.route_start(state)


def route_after_coordinator(state: GuestState) -> str:
    return "handoff" if (state.get("handoff") or {}).get("pending") else "execute_plan"
