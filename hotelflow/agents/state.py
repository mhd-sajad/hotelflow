"""The guest graph's typed state (SPEC §5.6) and its runtime context (SEC-02).

:class:`GuestState` has exactly the fields of the §5.6 table. Every value is plain JSON (str,
int, bool, list, dict) so the Postgres checkpointer can store it without custom types; dates
are ISO strings and money is a decimal string.

Reducers (how a node's partial update is combined with the saved state):

* ``messages``, ``retrieved``, ``tool_log``: **append** (``operator.add``);
* ``task_results``: **merge by task id** (:func:`merge_by_task_id`);
* every other field: last write wins.

What is **not** in state: ``hotel_id``, the role and the database engine. They travel in
:class:`GuestDeps`, LangGraph's runtime context, which is passed in by code on every invoke, is
never saved in a checkpoint and is never shown to the model (SEC-02). A test checks that no
state field name contains ``hotel`` or ``role``.

Shapes of the dict-valued fields (documented here, checked by tests):

``draft``
    ``{task, check_in, check_out, room_type, adults, children, extras: [{extra, count}],
    guest_name, phone, email, reference, new_check_in, new_check_out, new_room_type,
    booking: {reference, check_in, check_out, room_type, extras}}`` — collected details; ``task``
    is the classified reservation task.
``pending_action``
    ``PendingAction.model_dump(mode="json")`` (``tools/contracts.py``): ``action``, ``args``,
    ``quote``, ``idempotency_key``, ``expires_at``, ``read_back``.
``handoff``
    ``{active, reason, alert_id, awaiting_phone}``.
``tool_log`` entries
    ``{tool, ok, code?, result?, at}``; phones masked (SEC-08).
"""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, TypedDict

from sqlalchemy import Engine

from hotelflow.llm.gateway import CallBudget, LLMGateway, default_gateway
from hotelflow.rag.embed import Embedder
from hotelflow.tools.context import ToolContext


def merge_by_task_id(
    old: dict[str, Any] | None, new: dict[str, Any] | None
) -> dict[str, dict[str, Any]]:
    """``task_results`` reducer: a later result for the same task id replaces the earlier one."""
    return {**(old or {}), **(new or {})}


class GuestState(TypedDict, total=False):
    # Conversation
    messages: Annotated[list[dict[str, Any]], operator.add]
    conversation_id: str
    language: str
    local_now: str  # hotel-local ISO date-time for this turn (BR-51)
    # Coordinator (agents/coordinator.py, SPEC §5.3)
    plan: list[dict[str, Any]]
    current_task: int
    task_results: Annotated[dict[str, dict[str, Any]], merge_by_task_id]
    # Reservation
    draft: dict[str, Any]
    missing_fields: list[str]
    verified_reference: str | None
    pending_action: dict[str, Any] | None
    # Concierge
    retrieved: Annotated[list[dict[str, Any]], operator.add]
    # Safety
    clarifications_in_a_row: int
    failed_identity_checks: int
    handoff: dict[str, Any]
    # Audit
    tool_log: Annotated[list[dict[str, Any]], operator.add]
    # LLMOps
    prompt_versions: dict[str, str]
    llm_calls: int


STATE_FIELDS: frozenset[str] = frozenset(GuestState.__annotations__)


@dataclass
class GuestDeps:
    """Runtime context for one turn, built by code (API, session, tests). Never in state.

    ``now`` pins the clock (tests, evals); ``None`` means the real time. ``budget.used`` is
    loaded from ``state["llm_calls"]`` at the start of every turn so the budget spans the
    whole conversation (SPEC §9.1).
    """

    ctx: ToolContext
    gateway: LLMGateway = field(default_factory=default_gateway)
    engine: Engine | None = None
    now: datetime | None = None
    budget: CallBudget = field(default_factory=CallBudget)
    embedder: Embedder | None = None  # concierge search; None = the default e5 model
