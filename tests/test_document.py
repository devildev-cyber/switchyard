from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from builders import encode, encode_pretty, minimal, with_turnback
from switchyard.model import (
    InvalidDocument,
    Scenario,
    document_bytes,
    document_hash,
    document_pretty_bytes,
    parse_document,
)


def _issues(data: dict[str, Any]) -> list[tuple[str, str | None]]:
    with pytest.raises(InvalidDocument) as info:
        parse_document(encode(data))
    return [(i.code, i.pointer) for i in info.value.issues]


def test_minimal_scenario_is_valid() -> None:
    scenario = parse_document(encode(minimal()))
    assert isinstance(scenario, Scenario)
    assert set(scenario.trains) == {"T1", "T2"}


def test_canonical_round_trip_is_byte_identical() -> None:
    raw = encode(with_turnback(minimal()))
    scenario = parse_document(raw)
    assert document_bytes(scenario) == raw
    assert parse_document(document_bytes(scenario)) == scenario


def test_pretty_and_reordered_input_have_the_same_hash() -> None:
    data = minimal()
    reordered = dict(reversed(list(data.items())))
    pretty = parse_document(encode_pretty(reordered))
    assert document_hash(pretty) == document_hash(parse_document(encode(data)))
    assert document_pretty_bytes(pretty).endswith(b"\n")
    assert parse_document(document_pretty_bytes(pretty)) == pretty


def test_hash_changes_with_content() -> None:
    data = minimal()
    before = document_hash(parse_document(encode(data)))
    data["trains"]["T1"]["path"][0]["dep"] += 1
    assert document_hash(parse_document(encode(data))) != before


# --- format layer ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("format", "other", "format.unknown"),
        ("format", None, "format.unknown"),
        ("format_version", 2, "format.unsupported_version"),
        ("format_version", True, "format.unsupported_version"),
        ("format_version", "1", "format.unsupported_version"),
    ],
)
def test_format_layer(field: str, value: Any, code: str) -> None:
    data = minimal()
    data[field] = value
    assert _issues(data) == [(code, f"/{field}")]


def test_missing_format_is_unknown() -> None:
    data = minimal()
    del data["format"]
    assert _issues(data) == [("format.unknown", "/format")]


# --- schema layer ---------------------------------------------------------------

Mutation = Callable[[dict[str, Any]], None]


def _set(path: str, value: Any) -> Mutation:
    keys = [int(k) if k.isdigit() else k for k in path.strip("/").split("/")]

    def mutate(data: dict[str, Any]) -> None:
        node: Any = data
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value

    return mutate


def _delete(path: str) -> Mutation:
    keys = path.strip("/").split("/")

    def mutate(data: dict[str, Any]) -> None:
        node: Any = data
        for key in keys[:-1]:
            node = node[int(key) if key.isdigit() else key]
        del node[keys[-1]]

    return mutate


@pytest.mark.parametrize(
    ("mutation", "code", "pointer"),
    [
        (_set("/horizon/start", True), "schema.int_type", "/horizon/start"),
        (_set("/horizon/start", "0"), "schema.int_type", "/horizon/start"),
        (_set("/horizon/end", 7 * 86_400 + 1), "schema.less_than_equal", "/horizon/end"),
        (
            _set("/infrastructure/sections/S1/length_m", 0),
            "schema.greater_than_equal",
            "/infrastructure/sections/S1/length_m",
        ),
        (
            _delete("/infrastructure/sections/S1/reversal_s"),
            "schema.missing",
            "/infrastructure/sections/S1/reversal_s",
        ),
        (
            _set("/infrastructure/sections/S1/colour", "red"),
            "schema.extra_forbidden",
            "/infrastructure/sections/S1/colour",
        ),
        (
            _set("/infrastructure/sections/S1/directions", "up"),
            "schema.literal_error",
            "/infrastructure/sections/S1/directions",
        ),
        (_set("/trains/T1/path/0/track", 7), "schema.string_type", "/trains/T1/path/0/track"),
        (_delete("/trains/T1/path/0/track"), "schema.missing", "/trains/T1/path/0/track"),
        (_set("/trains/T1/path/1/kind", "tunnel"), "schema.union_tag_invalid", "/trains/T1/path/1"),
        (_set("/trains/T1/path/0/arr", -1), "schema.greater_than_equal", "/trains/T1/path/0/arr"),
        (_set("/trains/T1/headcode", ""), "schema.string_too_short", "/trains/T1/headcode"),
        (
            _set("/trains/bad id", minimal()["trains"]["T1"]),
            "schema.string_pattern_mismatch",
            "/trains/bad id",
        ),
        (
            _set("/disruptions/D1", {"kind": "closure", "resource": {"kind": "zone", "id": "A.T"}}),
            "schema.missing",
            "/disruptions/D1/window",
        ),
        (
            _set("/infrastructure/station_tracks/A.1/platform", {"label": "P"}),
            "schema.missing",
            "/infrastructure/station_tracks/A.1/platform/length_m",
        ),
        (
            _set("/infrastructure/connections/A.r1/ends", []),
            "schema.too_short",
            "/infrastructure/connections/A.r1/ends",
        ),
    ],
)
def test_schema_errors_carry_pointers(mutation: Mutation, code: str, pointer: str) -> None:
    data = minimal()
    mutation(data)
    assert (code, pointer) in _issues(data)


def test_all_schema_errors_are_reported_together() -> None:
    data = minimal()
    data["horizon"]["start"] = True
    del data["trains"]["T2"]["stock"]
    assert {code for code, _ in _issues(data)} == {"schema.int_type", "schema.missing"}


def test_invalid_document_message_names_first_issue() -> None:
    data = minimal()
    data["horizon"]["start"] = True
    with pytest.raises(InvalidDocument, match=r"^schema.int_type at /horizon/start"):
        parse_document(encode(data))


# --- robustness -----------------------------------------------------------------------

_any_json = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**40), 2**40) | st.text(max_size=5),
    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=5), c, max_size=3),
    max_leaves=8,
)


def _paths(node: Any, prefix: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    found = [prefix]
    if isinstance(node, dict):
        for key, child in node.items():
            found += _paths(child, (*prefix, key))
    elif isinstance(node, list):
        for i, child in enumerate(node):
            found += _paths(child, (*prefix, i))
    return found


_ALL_PATHS = [p for p in _paths(with_turnback(minimal())) if p]


@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(st.sampled_from(_ALL_PATHS), _any_json)
def test_any_single_replacement_is_accepted_or_rejected_cleanly(
    path: tuple[Any, ...], value: Any
) -> None:
    data = with_turnback(minimal())
    node: Any = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    try:
        scenario = parse_document(encode(data))
    except InvalidDocument:
        return  # InvalidDocument always carries at least one issue
    assert document_bytes(scenario) == encode(data)


def test_documented_example_is_a_valid_document() -> None:
    from pathlib import Path

    text = (Path(__file__).parent.parent / "docs" / "scenario-format.md").read_text()
    example = text.split("```json\n", 1)[1].split("```", 1)[0]
    scenario = parse_document(example.encode())
    assert set(scenario.trains) == {"T1"}
