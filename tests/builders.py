"""A small, hand-written scenario used as the starting point of most tests.

    A ──S1── H ──S2── B
   (A.1 platform,    (H.1 halt     (B.1 platform)
    A.2 siding)       platform)

T1 runs A → B calling at H; T2 runs B → A passing H.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from switchyard.model.canonical import canonical_bytes


def _track(location: str, label: str, platform: int | None, usable: int = 250) -> dict[str, Any]:
    return {
        "location": location,
        "label": label,
        "usable_length_m": usable,
        "platform": None if platform is None else {"label": label, "length_m": platform},
        "directions": "both",
        "approach_s": 30,
        "release_s": 30,
    }


def _section(label: str, a: str, b: str) -> dict[str, Any]:
    return {
        "label": label,
        "a": a,
        "b": b,
        "length_m": 5000,
        "line_speed_kmh": 100,
        "directions": "both",
        "approach_s": 30,
        "release_s": 15,
        "reversal_s": 60,
    }


def _end(kind: str, ident: str, end: str) -> dict[str, str]:
    return {"kind": kind, "id": ident, "end": end}


def _connection(
    location: str, first: dict[str, str], second: dict[str, str], zones: list[str]
) -> dict[str, Any]:
    return {
        "location": location,
        "ends": [first, second],
        "zones": zones,
        "approach_s": 30,
        "release_s": 20,
    }


def _call(
    cid: str, track: str, activity: str, arr: int | None, dep: int | None, dwell: int
) -> dict[str, Any]:
    return {
        "kind": "call",
        "id": cid,
        "track": track,
        "activity": activity,
        "arr": arr,
        "dep": dep,
        "min_dwell_s": dwell,
    }


def _sec(section: str) -> dict[str, str]:
    return {"kind": "section", "section": section}


_BASE: dict[str, Any] = {
    "format": "switchyard.scenario",
    "format_version": 1,
    "horizon": {"start": 0, "end": 86_400},
    "infrastructure": {
        "locations": {
            "A": {"name": "Alpha", "kind": "station", "schematic": {"x": 0, "y": 0}},
            "H": {"name": "Halt", "kind": "halt", "schematic": {"x": 250, "y": 0}},
            "B": {"name": "Bravo", "kind": "station", "schematic": {"x": 500, "y": 0}},
        },
        "station_tracks": {
            "A.1": _track("A", "Platform 1", 200),
            "A.2": _track("A", "Siding", None, usable=600),
            "H.1": _track("H", "Platform", 120),
            "B.1": _track("B", "Platform 1", 200),
        },
        "sections": {
            "S1": _section("Alpha – Halt", "A", "H"),
            "S2": _section("Halt – Bravo", "H", "B"),
        },
        "zones": {
            "A.T": {"location": "A", "label": "Alpha throat"},
            "H.W": {"location": "H", "label": "Halt west"},
            "H.E": {"location": "H", "label": "Halt east"},
            "B.T": {"location": "B", "label": "Bravo throat"},
        },
        "connections": {
            "A.r1": _connection(
                "A", _end("section", "S1", "a"), _end("station_track", "A.1", "b"), ["A.T"]
            ),
            "A.r2": _connection(
                "A", _end("section", "S1", "a"), _end("station_track", "A.2", "b"), ["A.T"]
            ),
            "H.r1": _connection(
                "H", _end("section", "S1", "b"), _end("station_track", "H.1", "a"), ["H.W"]
            ),
            "H.r2": _connection(
                "H", _end("section", "S2", "a"), _end("station_track", "H.1", "b"), ["H.E"]
            ),
            "B.r1": _connection(
                "B", _end("section", "S2", "b"), _end("station_track", "B.1", "a"), ["B.T"]
            ),
        },
        "corridors": {
            "line": {
                "name": "Alpha – Bravo",
                "points": [
                    {"location": "A", "chainage_m": 0},
                    {"location": "H", "chainage_m": 5000},
                    {"location": "B", "chainage_m": 10000},
                ],
            }
        },
    },
    "stock_types": {
        "EMU": {
            "name": "Electric unit",
            "length_m": 90,
            "max_speed_kmh": 120,
            "accel_s": 30,
            "brake_s": 20,
            "min_reversal_s": 180,
            "min_turnaround_s": 300,
        }
    },
    "trains": {
        "T1": {
            "headcode": "1A01",
            "category": "passenger",
            "stock": "EMU",
            "path": [
                _call("c1", "A.1", "passenger", 3000, 3600, 0),
                _sec("S1"),
                _call("c2", "H.1", "passenger", 3900, 3960, 30),
                _sec("S2"),
                _call("c3", "B.1", "passenger", 4260, 4800, 0),
            ],
        },
        "T2": {
            "headcode": "1B01",
            "category": "passenger",
            "stock": "EMU",
            "path": [
                _call("c1", "B.1", "passenger", 5000, 5400, 0),
                _sec("S2"),
                _call("c2", "H.1", "pass", 5700, 5700, 0),
                _sec("S1"),
                _call("c3", "A.1", "passenger", 6000, 6600, 0),
            ],
        },
    },
    "turnbacks": {},
    "disruptions": {},
}


def minimal() -> dict[str, Any]:
    """A fresh, structurally valid scenario as plain JSON data."""
    return copy.deepcopy(_BASE)


def with_turnback(data: dict[str, Any]) -> dict[str, Any]:
    """T1 turns back at B.1 to form T2."""
    data["turnbacks"]["TB1"] = {"inbound": "T1", "outbound": "T2"}
    data["trains"]["T1"]["path"][-1]["dep"] = None
    data["trains"]["T2"]["path"][0]["arr"] = None
    return data


def encode(data: Any) -> bytes:
    return canonical_bytes(data)


def encode_pretty(data: Any) -> bytes:
    return json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
