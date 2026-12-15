"""AC-18 (contracts part): every tool's contract in ``hotelflow/tools/contracts.py`` matches the
SPEC §5.9 table, and every built tool honours its contract.

The §5.9 table and the closed error-code list are parsed from ``SPEC.md`` itself, so a change to
the spec without the code (or the other way round) fails here. Checks:

* the closed error-code list and the set of tools are identical in spec and code;
* each tool's users, kind, LLM-callability, LLM-visible input fields (``?`` = optional),
  main errors, idempotency and rule IDs match its spec row;
* no input schema exposes ``hotel_id``, role or any other context field (SEC-02), and every input
  model refuses unknown keys;
* each built tool's Python signature takes ``ToolContext`` plus its contract input model and
  returns its contract output or ``ToolError``; tools not built yet are listed explicitly;
* through :func:`contracts.invoke`, every built read tool returns its declared output for valid
  arguments and ``invalid_request`` for bad ones, and unexpected exceptions or undeclared error
  codes never reach the caller (``internal_error``).
"""

from __future__ import annotations

import inspect
import re
import types
import typing
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel
from sqlalchemy import Engine

from hotelflow.tools import contracts as c
from hotelflow.tools.context import ToolContext
from tests.conftest import NOW, TEST_EXTRAS, d

SPEC = Path(__file__).resolve().parents[2] / "SPEC.md"
CONTEXT_FIELDS = {"hotel_id", "hotel", "tenant", "tenant_id", "role", "conversation_id", "channel"}

# Tools whose contract exists but whose code is built later (SPEC §17.2). Shrinks to empty.
NOT_BUILT_YET = {
    "search_hotel_docs": "built in tools/rag.py on its Day 2 args model; moves to the contract "
    "model once Day 3A (topic filter) is merged",
}


# --------------------------------------------------------------------------- spec parsing


@dataclass(frozen=True)
class SpecRow:
    names: tuple[str, ...]
    used_by: frozenset[str]
    llm_callable: bool
    kind: str
    creates_pending_action: bool
    inputs: dict[str, bool] | None  # field -> required; None = not LLM-visible (write tools)
    errors: frozenset[str] | str  # "as check + price" is resolved after parsing
    idempotent: str
    rules: frozenset[str]


def _section_5_9() -> str:
    text = SPEC.read_text(encoding="utf-8")
    start = text.index("### 5.9 Tool contracts")
    return text[start : text.index("### 5.10", start)]


def _spec_error_codes() -> set[str]:
    line = next(ln for ln in _section_5_9().splitlines() if ln.startswith("**Error codes**"))
    return set(re.findall(r"`([a-z_]+)`", line))


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _parse_rows() -> dict[str, SpecRow]:
    rows: dict[str, SpecRow] = {}
    for line in _section_5_9().splitlines():
        if not line.startswith("| `"):
            continue
        tool, used_by, kind, inputs, _output, errors, idempotent, rule_ids = _cells(line)
        names = tuple(re.findall(r"`([a-z_]+)`", tool))
        code_only = "not LLM-callable" in used_by
        users = frozenset(
            re.findall(r"`([a-z_]+)`", used_by)
            if code_only
            else [u.strip() for u in used_by.split(",")]
        )
        if inputs == "—":
            fields: dict[str, bool] | None = {}
        elif "pending action" in inputs:
            fields = None
        else:
            fields = {}
            for raw in inputs.split(","):
                name = raw.strip()
                fields[name.rstrip("?")] = not name.endswith("?")
        if errors == "—":
            errs: frozenset[str] | str = frozenset()
        elif errors.startswith("as "):
            errs = errors
        else:
            errs = frozenset(e.strip() for e in errors.split(","))
        row = SpecRow(
            names=names,
            used_by=users,
            # CLAUDE.md §5.3: write tools are never LLM-callable, whoever uses them.
            llm_callable=not code_only and not kind.startswith("write"),
            kind=kind.split()[0],
            creates_pending_action="pending action" in kind,
            inputs=fields,
            errors=errs,
            idempotent=idempotent.replace("*", ""),
            rules=frozenset(r.strip() for r in rule_ids.split(",")),
        )
        for name in names:
            rows[name] = row
    # "as check + price": the errors of check_availability and get_price_quote together.
    for name, row in rows.items():
        if row.errors == "as check + price":
            both = rows["check_availability"].errors | rows["get_price_quote"].errors  # type: ignore[operator]
            rows[name] = SpecRow(**{**row.__dict__, "errors": both})
    return rows


SPEC_ROWS = _parse_rows()


# --------------------------------------------------------------------------- spec vs contracts


def test_spec_table_was_parsed() -> None:
    assert len(SPEC_ROWS) >= 16, "SPEC §5.9 table layout changed; update the parser"


def test_ac18_error_codes_are_the_spec_closed_list() -> None:
    assert c.ERROR_CODES == _spec_error_codes()


def test_ac18_registry_has_exactly_the_spec_tools() -> None:
    assert set(c.TOOL_CONTRACTS) == set(SPEC_ROWS)
    assert set(c.TOOL_CONTRACTS) == set(typing.get_args(c.ToolName))


@pytest.mark.parametrize("name", sorted(SPEC_ROWS))
def test_ac18_contract_matches_spec_row(name: str) -> None:
    spec, contract = SPEC_ROWS[name], c.TOOL_CONTRACTS[name]
    assert contract.used_by == spec.used_by
    assert contract.kind == spec.kind
    assert contract.llm_callable == spec.llm_callable
    assert contract.creates_pending_action == spec.creates_pending_action
    assert set(contract.rules) == spec.rules
    assert contract.idempotent == spec.idempotent
    assert spec.errors <= contract.errors, f"{name}: spec errors missing from the contract"
    if spec.inputs is not None:
        schema = contract.input.model_json_schema()
        assert set(schema.get("properties", {})) == set(spec.inputs), name
        assert set(schema.get("required", [])) == {f for f, req in spec.inputs.items() if req}


@pytest.mark.parametrize("name", sorted(c.TOOL_CONTRACTS))
def test_ac18_errors_come_from_the_closed_list(name: str) -> None:
    assert c.TOOL_CONTRACTS[name].all_errors <= c.ERROR_CODES


def test_ac18_error_model_shape() -> None:
    schema = c.ToolError.model_json_schema()
    assert set(schema["properties"]) == {"ok", "code", "message", "alternatives"}
    assert set(schema["required"]) == {"code", "message"}
    assert set(schema["properties"]["code"]["enum"]) == c.ERROR_CODES
    assert c.ToolError(code="internal_error", message="x").ok is False


def _output_models(contract: c.ToolContract) -> list[type[BaseModel]]:
    out = contract.output
    return list(typing.get_args(out)) if typing.get_origin(out) is list else [out]


@pytest.mark.parametrize("name", sorted(c.TOOL_CONTRACTS))
def test_ac18_outputs_are_typed_models(name: str) -> None:
    contract = c.TOOL_CONTRACTS[name]
    for model in _output_models(contract):
        assert issubclass(model, BaseModel)
        if typing.get_origin(contract.output) is not list:
            assert model.model_fields["ok"].default is True, f"{name}: success needs ok=True"


def test_br20_write_tools_are_never_llm_callable() -> None:
    writes = {n for n, t in c.TOOL_CONTRACTS.items() if t.kind == "write"}
    assert writes == {
        "create_booking",
        "change_booking",
        "extend_booking",
        "cancel_booking",
        "create_alert",
    }
    assert not any(c.TOOL_CONTRACTS[n].llm_callable for n in writes)


# --------------------------------------------------------------------------- SEC-02


def _all_properties(schema: dict[str, Any]) -> set[str]:
    props = set(schema.get("properties", {}))
    for sub in schema.get("$defs", {}).values():
        props |= set(sub.get("properties", {}))
    return props


@pytest.mark.parametrize("name", sorted(c.TOOL_CONTRACTS))
def test_sec02_no_context_field_in_any_input_schema(name: str) -> None:
    schema = c.llm_visible_schema(name)
    assert not CONTEXT_FIELDS & _all_properties(schema)
    assert c.TOOL_CONTRACTS[name].input.model_config.get("extra") == "forbid"


@pytest.mark.parametrize("name", sorted(c.TOOL_CONTRACTS))
def test_sec02_invoke_refuses_hotel_id_from_the_model(name: str) -> None:
    ctx = ToolContext(hotel_id=uuid.uuid4(), role="guest")
    if c.TOOL_CONTRACTS[name].impl is None:
        assert c.invoke(name, ctx, {}).code == "invalid_request"  # not callable until built
        return
    res = c.invoke(name, ctx, {"hotel_id": str(uuid.uuid4()), "role": "manager"})
    assert isinstance(res, c.ToolError) and res.code == "invalid_request"


def test_sec02_concierge_schemas_are_contract_subsets() -> None:
    from hotelflow.tools.rag import CONCIERGE_TOOLS

    for tool in CONCIERGE_TOOLS:
        fn = tool["function"]
        contract = c.TOOL_CONTRACTS[fn["name"]]
        assert contract.llm_callable and "concierge" in contract.used_by
        visible = set(fn["parameters"].get("properties", {}))
        assert visible <= set(c.llm_visible_schema(fn["name"]).get("properties", {}))


# --------------------------------------------------------------------------- built tools


def test_ac18_not_built_yet_is_explicit() -> None:
    assert {n for n, t in c.TOOL_CONTRACTS.items() if t.impl is None} == set(NOT_BUILT_YET)


def _hint_types(hint: Any) -> set[Any]:
    if isinstance(hint, types.UnionType) or typing.get_origin(hint) is typing.Union:
        return set(typing.get_args(hint))
    return {hint}


BUILT = sorted(n for n, t in c.TOOL_CONTRACTS.items() if t.impl is not None)


@pytest.mark.parametrize("name", BUILT)
def test_ac18_signature_matches_contract(name: str) -> None:
    contract = c.TOOL_CONTRACTS[name]
    fn = contract.function()
    hints = typing.get_type_hints(fn)
    params = list(inspect.signature(fn).parameters.values())
    assert params[0].name == "ctx" and hints["ctx"] is ToolContext
    positional = [p for p in params if p.kind is p.POSITIONAL_OR_KEYWORD]
    if contract.input is c.NoArgs:
        assert len(positional) == 1, f"{name} takes no model arguments"
    else:
        assert len(positional) == 2 and hints[positional[1].name] is contract.input
    assert _hint_types(hints["return"]) == {contract.output, c.ToolError}


# Valid LLM-style arguments (JSON types) for each built read tool, on a make_hotel() hotel.
VALID_ARGS: dict[str, dict[str, Any]] = {
    "get_hotel_rules": {},
    "get_room_types": {},
    "get_extras": {},
    "check_availability": {
        "check_in": d(3).isoformat(),
        "check_out": d(5).isoformat(),
        "adults": 2,
    },
    "get_price_quote": {
        "room_type": "Deluxe",
        "check_in": d(3).isoformat(),
        "check_out": d(5).isoformat(),
        "adults": 2,
        "extras": [{"extra": "breakfast"}, {"extra": "airport pickup", "count": 2}],
    },
    "propose_booking": {
        "guest_name": "Asha Rao",
        "phone": "98765 43210",
        "room_type": "Deluxe",
        "check_in": d(3).isoformat(),
        "check_out": d(5).isoformat(),
        "adults": 2,
        "extras": [{"extra": "breakfast"}],
    },
    # Manager reports (SPEC §5.10), called with a manager context.
    "occupancy": {"start_date": d(3).isoformat(), "end_date": d(5).isoformat()},
    "bookings": {"check_in_from": d(0).isoformat(), "status": "confirmed"},
    "revenue": {"start_date": d(0).isoformat(), "end_date": d(30).isoformat()},
    "open_alerts": {},
    "conversation_outcomes": {"start_date": d(-7).isoformat(), "end_date": d(0).isoformat()},
    "extras_sales": {"start_date": d(0).isoformat(), "end_date": d(30).isoformat()},
}
# Need an existing booking: covered by tests/unit/test_proposals.py.
NEEDS_BOOKING = {"find_booking", "propose_change", "propose_extend", "propose_cancel"}
BAD_ARGS: dict[str, dict[str, Any]] = {
    "check_availability": {"check_in": "next Friday", "check_out": "x", "adults": "two"},
    "get_price_quote": {"room_type": "Deluxe", "check_in": d(3).isoformat()},
    "find_booking": {"reference": "HF-1"},
    "revenue": {"start_date": d(5).isoformat(), "end_date": d(1).isoformat()},  # backwards
    "occupancy": {"start_date": d(0).isoformat(), "end_date": d(90).isoformat()},  # too long
}


def test_ac18_every_built_llm_tool_has_sample_args() -> None:
    reads = {n for n in BUILT if c.TOOL_CONTRACTS[n].llm_callable}
    assert reads - NEEDS_BOOKING == set(VALID_ARGS)


@pytest.mark.parametrize("name", sorted(VALID_ARGS))
def test_ac18_invoke_returns_declared_output(app_engine: Engine, make_hotel, name: str) -> None:  # type: ignore[no-untyped-def]
    hotel = make_hotel(extras=TEST_EXTRAS)
    deps: dict[str, Any] = {"engine": app_engine}
    if "now" in inspect.signature(c.TOOL_CONTRACTS[name].function()).parameters:
        deps["now"] = NOW
    role = "manager" if c.TOOL_CONTRACTS[name].used_by == {"manager"} else "guest"
    res = c.invoke(name, hotel.ctx(role), VALID_ARGS[name], **deps)
    assert not isinstance(res, c.ToolError), res
    c.TOOL_CONTRACTS[name].output_adapter().validate_python(res)


@pytest.mark.parametrize("name", sorted(BAD_ARGS))
def test_ac18_invoke_bad_args_invalid_request(app_engine: Engine, make_hotel, name: str) -> None:  # type: ignore[no-untyped-def]
    res = c.invoke(name, make_hotel().ctx(), BAD_ARGS[name], engine=app_engine)
    assert isinstance(res, c.ToolError) and res.code == "invalid_request"
    assert "Traceback" not in res.message


def test_ac18_find_booking_wrong_identity_is_not_verified(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    res = c.invoke(
        "find_booking",
        make_hotel().ctx(),
        {"reference": "HF-123456", "phone": "9000000000"},
        engine=app_engine,
    )
    assert isinstance(res, c.ToolError) and res.code == "not_verified"


def test_ac18_invoke_turns_exceptions_into_internal_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from hotelflow.tools import booking

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("connection string with password=secret")

    monkeypatch.setattr(booking, "get_extras", boom)
    res = c.invoke("get_extras", ToolContext(hotel_id=uuid.uuid4(), role="guest"), {})
    assert isinstance(res, c.ToolError) and res.code == "internal_error"
    assert "secret" not in res.message


def test_ac18_invoke_hides_undeclared_error_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    from hotelflow.tools import booking

    monkeypatch.setattr(
        booking, "get_extras", lambda *_, **__: c.ToolError(code="not_verified", message="x")
    )
    res = c.invoke("get_extras", ToolContext(hotel_id=uuid.uuid4(), role="guest"), {})
    assert res.code == "internal_error"  # get_extras may not say not_verified


def test_ac18_invoke_unknown_tool() -> None:
    res = c.invoke("drop_tables", ToolContext(hotel_id=uuid.uuid4(), role="guest"), {})
    assert isinstance(res, c.ToolError) and res.code == "invalid_request"


def test_ac18_invoke_is_a_langfuse_tool_span(app_engine: Engine, make_hotel, spans) -> None:  # type: ignore[no-untyped-def]
    c.invoke("get_extras", make_hotel(extras=TEST_EXTRAS).ctx(), {}, engine=app_engine)
    from hotelflow.llm import tracing

    tracing.flush()
    assert "tool.get_extras" in [s.name for s in spans.get_finished_spans()]


def test_br51_get_hotel_rules_includes_local_now(app_engine: Engine, make_hotel) -> None:  # type: ignore[no-untyped-def]
    res = c.invoke("get_hotel_rules", make_hotel().ctx(), {}, engine=app_engine, now=NOW)
    assert isinstance(res, c.HotelRulesInfo)
    assert res.local_now.utcoffset() is not None
    assert (res.local_now.hour, res.local_now.minute) == (10, 0)  # 04:30 UTC in India
