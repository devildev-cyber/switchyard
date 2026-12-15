"""Comparison of two scenario documents (docs/edits.md, Comparison).

Trains are matched by id and calls by ``(train id, call id)``; conflicts are
matched by key (docs/rules.md §6.6). Every list in the result is sorted, so the
same two documents always give byte-identical comparisons.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from switchyard.engine import Result, validate
from switchyard.model import Scenario, document_data, document_hash
from switchyard.model.schema import CallElement

_INFRASTRUCTURE = ("locations", "station_tracks", "sections", "zones", "connections", "corridors")


def compare(
    a: Scenario, b: Scenario, *, result_a: Result | None = None, result_b: Result | None = None
) -> dict[str, Any]:
    """Differences from ``a`` to ``b``. Pass validation results to reuse them."""
    result_a = result_a if result_a is not None else validate(a).result
    result_b = result_b if result_b is not None else validate(b).result
    data_a, data_b = document_data(a), document_data(b)
    return {
        "a": {"document_hash": document_hash(a), "verdict": result_a.verdict},
        "b": {"document_hash": document_hash(b), "verdict": result_b.verdict},
        "trains": _trains(a, b),
        "calls": _calls(a, b),
        "destination_delay": _destination_delay(a, b),
        "passenger_arrival_delay": _passenger_arrival_delay(a, b),
        "conflicts": _conflicts(result_a, result_b),
        "findings": _findings(result_a, result_b),
        "infrastructure": {
            name: _entities(data_a["infrastructure"][name], data_b["infrastructure"][name])
            for name in _INFRASTRUCTURE
        },
        "stock_types": _entities(data_a["stock_types"], data_b["stock_types"]),
        "turnbacks": _entities(data_a["turnbacks"], data_b["turnbacks"]),
        "disruptions": _entities(data_a["disruptions"], data_b["disruptions"]),
    }


def _entities(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, list[str]]:
    return {
        "added": sorted(set(b) - set(a)),
        "removed": sorted(set(a) - set(b)),
        "changed": sorted(k for k in set(a) & set(b) if a[k] != b[k]),
    }


def _calls_of(scenario: Scenario, train: str) -> dict[str, CallElement]:
    return {call.id: call for _, call in scenario.trains[train].calls()}


def _trains(a: Scenario, b: Scenario) -> dict[str, list[str]]:
    common = sorted(set(a.trains) & set(b.trains))
    return {
        "added": sorted(set(b.trains) - set(a.trains)),
        "removed": sorted(set(a.trains) - set(b.trains)),
        "path_changed": [
            t
            for t in common
            if [_element_ref(e) for e in a.trains[t].path]
            != [_element_ref(e) for e in b.trains[t].path]
        ],
        "changed": [t for t in common if a.trains[t] != b.trains[t]],
    }


def _element_ref(element: Any) -> tuple[str, str]:
    if isinstance(element, CallElement):
        return ("call", f"{element.id}@{element.track}")
    return ("section", element.section)


def _delta(old: int | None, new: int | None) -> int | None:
    return None if old is None or new is None else new - old


def _calls(a: Scenario, b: Scenario) -> list[dict[str, Any]]:
    """Every call present in both documents whose times, track or activity changed."""
    rows = []
    for train in sorted(set(a.trains) & set(b.trains)):
        old, new = _calls_of(a, train), _calls_of(b, train)
        for call_id in sorted(set(old) & set(new)):
            x, y = old[call_id], new[call_id]
            if (x.arr, x.dep, x.track, x.activity) == (y.arr, y.dep, y.track, y.activity):
                continue
            rows.append(
                {
                    "train": train,
                    "call": call_id,
                    "arr_delta_s": _delta(x.arr, y.arr),
                    "dep_delta_s": _delta(x.dep, y.dep),
                    "track": [x.track, y.track] if x.track != y.track else None,
                    "activity": [x.activity, y.activity] if x.activity != y.activity else None,
                }
            )
        for call_id in sorted(set(new) - set(old)):
            rows.append({"train": train, "call": call_id, "added": True})
        for call_id in sorted(set(old) - set(new)):
            rows.append({"train": train, "call": call_id, "removed": True})
    return rows


def _destination_delay(a: Scenario, b: Scenario) -> dict[str, Any]:
    """Arrival delta at each common train's last call; summary counts lateness only."""
    per_train: list[dict[str, Any]] = []
    for train in sorted(set(a.trains) & set(b.trains)):
        old = a.trains[train].calls()[-1][1].arr
        new = b.trains[train].calls()[-1][1].arr
        delta = _delta(old, new)
        if delta is not None:
            per_train.append({"train": train, "delta_s": delta})
    late: list[int] = [row["delta_s"] for row in per_train if row["delta_s"] > 0]
    return {
        "per_train": [row for row in per_train if row["delta_s"] != 0],
        "trains_delayed": len(late),
        "total_s": sum(late),
        "max_s": max(late, default=0),
    }


def _passenger_arrival_delay(a: Scenario, b: Scenario) -> dict[str, Any]:
    """Positive arrival deltas at calls that are passenger stops in both documents."""
    late = []
    for train in sorted(set(a.trains) & set(b.trains)):
        old, new = _calls_of(a, train), _calls_of(b, train)
        for call_id in sorted(set(old) & set(new)):
            x, y = old[call_id], new[call_id]
            if x.activity != "passenger" or y.activity != "passenger":
                continue
            delta = _delta(x.arr, y.arr)
            if delta is not None and delta > 0:
                late.append(delta)
    return {"calls_delayed": len(late), "total_s": sum(late), "max_s": max(late, default=0)}


def _conflicts(a: Result, b: Result) -> dict[str, Any]:
    old = {c.key: c for c in a.conflicts}
    new = {c.key: c for c in b.conflicts}

    def rows(keys: set[str], source: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [{"key": k, "kind": source[k].kind} for k in sorted(keys)]

    persisting = sorted(set(old) & set(new))
    return {
        "resolved": rows(set(old) - set(new), old),
        "introduced": rows(set(new) - set(old), new),
        "persisting": [
            {
                "key": k,
                "kind": new[k].kind,
                "deficit_delta_s": new[k].deficit_s - old[k].deficit_s,
            }
            for k in persisting
        ],
    }


def _findings(a: Result, b: Result) -> dict[str, dict[str, int]]:
    """Finding counts by code. Findings are not matched individually."""
    old = Counter(f.code for f in a.findings)
    new = Counter(f.code for f in b.findings)
    return {"a": dict(sorted(old.items())), "b": dict(sorted(new.items()))}
