"""SPEC §5.6: the guest state has exactly the spec's fields and reducers; SEC-02: no tenant."""

from __future__ import annotations

import operator
import re
import typing
from pathlib import Path

from hotelflow.agents.state import STATE_FIELDS, GuestDeps, GuestState, merge_by_task_id

SPEC = Path(__file__).resolve().parents[2] / "SPEC.md"


def _spec_fields() -> tuple[set[str], dict[str, str]]:
    text = SPEC.read_text(encoding="utf-8")
    section = text.split("### 5.6 LangGraph state", 1)[1].split("### 5.7", 1)[0]
    fields: set[str] = set()
    reducers: dict[str, str] = {}
    for row in section.splitlines():
        if not row.startswith("|") or "---" in row:
            continue
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) < 3 or cells[1] in ("Field", ""):
            continue
        for name in re.findall(r"`(\w+)`", cells[1]):
            fields.add(name)
            m = re.search(r"reducer: ([\w ]+)", cells[1])
            if m:
                reducers[name] = m.group(1).strip()
    return fields, reducers


def test_state_has_exactly_the_spec_fields() -> None:
    fields, _ = _spec_fields()
    assert {"messages", "pending_action", "tool_log", "llm_calls"} <= fields  # parsed
    assert STATE_FIELDS == fields


def test_state_reducers_match_the_spec() -> None:
    _, reducers = _spec_fields()
    hints = typing.get_type_hints(GuestState, include_extras=True)
    for name, kind in reducers.items():
        meta = hints[name].__metadata__
        if kind == "append":
            assert meta == (operator.add,), name
        else:
            assert kind == "merge by task id" and meta == (merge_by_task_id,), name
    reduced = {n for n, h in hints.items() if hasattr(h, "__metadata__")}
    assert reduced == set(reducers)


def test_merge_by_task_id() -> None:
    old = {"t1": {"status": "asked"}, "t2": {"status": "done"}}
    assert merge_by_task_id(old, {"t1": {"status": "done"}}) == {
        "t1": {"status": "done"},
        "t2": {"status": "done"},
    }
    assert merge_by_task_id(None, None) == {}


def test_sec02_hotel_role_engine_are_runtime_context_not_state() -> None:
    assert not {f for f in STATE_FIELDS if "hotel" in f or "role" in f or "engine" in f}
    assert {"ctx", "engine"} <= set(GuestDeps.__dataclass_fields__)
