"""A generous guard against accidental slowdowns of validation."""

from __future__ import annotations

import time

from switchyard.engine import validate
from switchyard.synth.regional import generate_regional
from switchyard.verify import check

# Measured at about 10 ms (engine) and 10 ms (reference) on a desktop
# machine; scripts/benchmark.py gives detailed figures. The budget only
# catches order-of-magnitude regressions, such as a lost sweep pruning.
BUDGET_S = 1.0


def _best_of(runs: int, action: object) -> float:
    assert callable(action)
    best = float("inf")
    for _ in range(runs):
        started = time.perf_counter()
        action()
        best = min(best, time.perf_counter() - started)
    return best


def test_regional_validation_is_fast() -> None:
    scenario = generate_regional(1)
    assert _best_of(3, lambda: validate(scenario)) < BUDGET_S
    assert _best_of(3, lambda: check(scenario)) < BUDGET_S
