"""The engine and the independent reference checker must agree exactly."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings

from builders import minimal, triangle_services, with_turnback
from mutations import REGIONAL, SMALL, mutated
from switchyard.engine import validate
from switchyard.model import Scenario, validate_data
from switchyard.synth.regional import generate_regional
from switchyard.verify import check

# 41, 45 and 397 once produced conflicts: a freight departure that did not
# wait for the passenger train ahead to clear the first block section.
REGIONAL_SEEDS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 41, 42, 45, 397, 1000)


def assert_agree(scenario: Scenario) -> dict[str, Any]:
    engine = validate(scenario).result.to_json()
    reference = check(scenario)
    assert engine == reference
    return engine


@pytest.mark.parametrize("seed", REGIONAL_SEEDS)
def test_regional_timetable_is_feasible_under_both(seed: int) -> None:
    result = assert_agree(generate_regional(seed))
    assert result["verdict"] == "FEASIBLE", result


def test_regional_timetable_is_feasible_for_a_hundred_seeds() -> None:
    infeasible = [
        seed
        for seed in range(100)
        if assert_agree(generate_regional(seed))["verdict"] != "FEASIBLE"
    ]
    assert infeasible == []


@pytest.mark.parametrize(
    "data",
    [minimal(), with_turnback(minimal()), triangle_services()],
    ids=["minimal", "turnback", "triangle"],
)
def test_hand_written_baselines_agree(data: dict[str, Any]) -> None:
    assert assert_agree(validate_data(data))["verdict"] == "FEASIBLE"


_SETTINGS = settings(
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)


@settings(_SETTINGS, max_examples=400)
@given(mutated(SMALL))
def test_agreement_on_disturbed_small_scenarios(scenario: Scenario) -> None:
    assert_agree(scenario)


@settings(_SETTINGS, max_examples=60)
@given(mutated(REGIONAL, max_mutations=10))
def test_agreement_on_disturbed_regional_scenarios(scenario: Scenario) -> None:
    assert_agree(scenario)
