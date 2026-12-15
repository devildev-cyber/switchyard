"""Measure validation time of the engine and the reference checker.

Usage: uv run python scripts/benchmark.py [--repeat N]

Scenarios:
- regional-S: the generated regional timetable for seed S;
- regional-3day: seed 1 repeated on three consecutive days (three times the
  trains, the maximum horizon);
- regional-disturbed: seed 1 with every train moved by a random amount of up
  to ten minutes, which produces many conflicts;
- regional-overlay5: seed 1 overlaid five times, six minutes apart, an
  unrealistically dense worst case with thousands of conflicts.

Each figure is the median of the repeated runs, in milliseconds.
"""

from __future__ import annotations

import argparse
import copy
import functools
import platform
import statistics
import time
from collections.abc import Callable
from typing import Any

from switchyard.engine import validate
from switchyard.model import Scenario, document_bytes, document_data, parse_document, validate_data
from switchyard.synth import generate_regional
from switchyard.synth.prng import SplitMix64
from switchyard.verify import check


def _shift(train: dict[str, Any], delta: int) -> None:
    for element in train["path"]:
        if element["kind"] == "call":
            for event in ("arr", "dep"):
                if element[event] is not None:
                    element[event] += delta


def three_days(seed: int) -> Scenario:
    base = document_data(generate_regional(seed))
    data = copy.deepcopy(base)
    data["trains"], data["turnbacks"] = {}, {}
    for day in range(3):
        suffix = f".d{day}"
        for tid, train in base["trains"].items():
            clone = copy.deepcopy(train)
            _shift(clone, day * 86_400)
            data["trains"][tid + suffix] = clone
        for tb_id, tb in base["turnbacks"].items():
            data["turnbacks"][tb_id + suffix] = {
                "inbound": tb["inbound"] + suffix,
                "outbound": tb["outbound"] + suffix,
            }
    start = base["horizon"]["start"]
    data["horizon"] = {"start": start, "end": start + 3 * 86_400}
    return validate_data(data)


def disturbed(seed: int) -> Scenario:
    data = document_data(generate_regional(seed))
    rng = SplitMix64(seed + 1_000_003)
    for train in data["trains"].values():
        _shift(train, rng.randint(-600, 600))
    # Turnback partners move independently, so turnarounds can become too short.
    return validate_data(data)


def overlay(seed: int, copies: int, offset_s: int) -> Scenario:
    base = document_data(generate_regional(seed))
    data = copy.deepcopy(base)
    for n in range(1, copies):
        suffix = f".o{n}"
        for tid, train in base["trains"].items():
            clone = copy.deepcopy(train)
            _shift(clone, n * offset_s)
            data["trains"][tid + suffix] = clone
        for tb_id, tb in base["turnbacks"].items():
            data["turnbacks"][tb_id + suffix] = {
                "inbound": tb["inbound"] + suffix,
                "outbound": tb["outbound"] + suffix,
            }
    data["horizon"]["end"] += copies * offset_s
    return validate_data(data)


def _median_ms(action: Callable[[], object], repeat: int) -> float:
    samples = []
    for _ in range(repeat):
        started = time.perf_counter()
        action()
        samples.append((time.perf_counter() - started) * 1000)
    return statistics.median(samples)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()

    scenarios: list[tuple[str, Scenario]] = [
        (f"regional-{seed}", generate_regional(seed)) for seed in (1, 2, 3, 42)
    ]
    scenarios += [("regional-3day", three_days(1)), ("regional-disturbed", disturbed(1))]
    scenarios += [("regional-overlay5", overlay(1, 5, 360))]

    print(f"Python {platform.python_version()} on {platform.machine()}, median of {args.repeat}")
    print()
    print(
        "| scenario | trains | visits | conflicts | verdict | parse ms | engine ms "
        "| reference ms | agree |"
    )
    print("|---|---:|---:|---:|---|---:|---:|---:|---|")
    for name, scenario in scenarios:
        raw = document_bytes(scenario)
        report = validate(scenario)
        reference = check(scenario)
        agree = report.result.to_json() == reference
        parse_ms = _median_ms(functools.partial(parse_document, raw), args.repeat)
        engine_ms = _median_ms(functools.partial(validate, scenario), args.repeat)
        reference_ms = _median_ms(functools.partial(check, scenario), args.repeat)
        print(
            f"| {name} | {len(scenario.trains)} | {len(report.compiled.visits)} "
            f"| {len(report.result.conflicts)} | {report.result.verdict} | {parse_ms:.1f} "
            f"| {engine_ms:.1f} | {reference_ms:.1f} | {'yes' if agree else 'NO'} |"
        )


if __name__ == "__main__":
    main()
