"""Ownership and immutability of validated documents."""

from __future__ import annotations

import copy
import pickle
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from builders import encode, minimal, with_turnback
from switchyard.model import (
    InvalidDocument,
    Scenario,
    document_data,
    document_hash,
    parse_document,
    validate_data,
)
from switchyard.model.canonical import canonical_bytes, sha256_hex
from switchyard.model.frozen import FrozenDict, owned_copy
from switchyard.synth.regional import generate_regional


def _turnback() -> dict[str, Any]:
    return with_turnback(minimal())


def _walk(value: Any, path: str = "") -> list[tuple[str, Any]]:
    out = [(path, value)]
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            out += _walk(getattr(value, name), f"{path}.{name}")
    elif isinstance(value, dict):
        for key, item in value.items():
            out += _walk(item, f"{path}[{key!r}]")
    elif isinstance(value, tuple | list):
        for index, item in enumerate(value):
            out += _walk(item, f"{path}[{index}]")
    return out


@pytest.mark.parametrize("make", [minimal, _turnback])
def test_validation_does_not_modify_its_input(make: Any) -> None:
    raw = make()
    snapshot = copy.deepcopy(raw)
    before = sha256_hex(canonical_bytes(raw))
    scenario = validate_data(raw)
    assert raw == snapshot
    assert sha256_hex(canonical_bytes(raw)) == before
    assert document_hash(scenario) == before


def test_rejected_validation_does_not_modify_its_input() -> None:
    raw = minimal()
    raw["trains"]["T1"]["path"][0]["track"] = "NOPE"
    snapshot = copy.deepcopy(raw)
    with pytest.raises(InvalidDocument):
        validate_data(raw)
    assert raw == snapshot


def test_scenario_does_not_retain_caller_objects() -> None:
    raw = minimal()
    scenario = validate_data(raw)
    before = document_hash(scenario)
    raw["trains"]["T1"]["path"][0]["arr"] = 1
    raw["trains"]["T1"]["path"].append({"kind": "call"})
    raw["infrastructure"]["connections"]["H.r1"]["zones"].clear()
    raw["trains"].clear()
    assert document_hash(scenario) == before


def test_document_data_is_owned_by_the_caller() -> None:
    scenario = parse_document(encode(minimal()))
    before = document_hash(scenario)
    data = document_data(scenario)
    data["trains"]["T1"]["path"].append({})
    data["infrastructure"]["connections"]["H.r1"]["zones"].append("X")
    data["trains"].clear()
    assert document_hash(scenario) == before
    assert document_data(scenario) == minimal()


def test_every_container_of_a_scenario_is_immutable() -> None:
    scenario = generate_regional(seed=3)
    kinds: set[str] = set()
    for path, value in _walk(scenario):
        assert not isinstance(value, list | set | bytearray), path
        if isinstance(value, dict):
            assert isinstance(value, FrozenDict), path
            kinds.add("map")
        elif isinstance(value, tuple):
            kinds.add("tuple")
        elif isinstance(value, BaseModel):
            assert type(value).model_config.get("frozen") is True, path
            kinds.add("model")
        else:
            assert value is None or isinstance(value, str | int), path
    assert kinds == {"map", "tuple", "model"}


def test_mutation_attempts_raise() -> None:
    scenario: Any = parse_document(encode(_turnback()))
    with pytest.raises(ValidationError):
        scenario.horizon = scenario.horizon
    with pytest.raises(ValidationError):
        scenario.trains["T1"].path[0].arr = 0
    with pytest.raises(ValidationError):
        scenario.infrastructure.sections["S1"].length_m = 1
    with pytest.raises(TypeError):
        scenario.trains["T9"] = scenario.trains["T1"]
    with pytest.raises(TypeError):
        del scenario.trains["T1"]
    with pytest.raises(TypeError):
        scenario.trains.update({})
    with pytest.raises(TypeError):
        scenario.trains |= {}
    for method in ("clear", "popitem"):
        with pytest.raises(TypeError):
            getattr(scenario.turnbacks, method)()
    with pytest.raises(TypeError):
        scenario.turnbacks.pop("TB1")
    with pytest.raises(TypeError):
        scenario.turnbacks.setdefault("TB9", None)
    with pytest.raises(TypeError):
        scenario.trains["T1"].path[0] = None
    with pytest.raises(AttributeError):
        scenario.infrastructure.connections["H.r1"].zones.append("X")


def test_copies_and_pickles_are_equal_documents() -> None:
    scenario = parse_document(encode(_turnback()))
    for clone in (
        copy.copy(scenario),
        copy.deepcopy(scenario),
        pickle.loads(pickle.dumps(scenario)),
    ):
        assert isinstance(clone, Scenario)
        assert clone == scenario
        assert document_hash(clone) == document_hash(scenario)
        assert isinstance(clone.trains, FrozenDict)


def test_owned_copy_shares_no_mutable_object() -> None:
    raw = {"a": [1, {"b": [2, 3]}], "c": {"d": []}}
    out = owned_copy(raw)
    assert out == {"a": (1, {"b": (2, 3)}), "c": {"d": ()}}
    ids_in = {id(v) for _, v in _walk(raw) if isinstance(v, dict | list)}
    ids_out = {id(v) for _, v in _walk(out) if isinstance(v, dict | list)}
    assert not ids_in & ids_out
