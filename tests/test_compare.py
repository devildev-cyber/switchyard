"""Scenario comparison and the apply and diff commands."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from builders import encode, minimal, shift_train
from switchyard.cli import EXIT_INVALID, EXIT_OK, main
from switchyard.compare import compare
from switchyard.model import validate_data
from switchyard.synth.regional import generate_regional
from test_engine import _loop_pair


def _compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    return compare(validate_data(a), validate_data(b))


def test_identical_documents_have_no_differences() -> None:
    report = _compare(minimal(), minimal())
    assert report["a"] == report["b"]
    assert report["calls"] == []
    assert report["conflicts"] == {"resolved": [], "introduced": [], "persisting": []}
    assert report["destination_delay"] == {
        "per_train": [],
        "trains_delayed": 0,
        "total_s": 0,
        "max_s": 0,
    }


def test_delay_measures_are_reported_separately() -> None:
    later = shift_train(minimal(), "T1", 120)
    later["trains"]["T2"]["path"][2]["arr"] -= 30  # a pass, earlier: not a passenger stop
    later["trains"]["T2"]["path"][2]["dep"] -= 30
    report = _compare(minimal(), later)
    assert report["destination_delay"] == {
        "per_train": [{"train": "T1", "delta_s": 120}],
        "trains_delayed": 1,
        "total_s": 120,
        "max_s": 120,
    }
    # T1 arrives 120 s late at c2 and c3; its origin has an arrival too, but
    # it is the start of the service, not counted separately.
    assert report["passenger_arrival_delay"] == {"calls_delayed": 3, "total_s": 360, "max_s": 120}
    rows = {(r["train"], r["call"]): r for r in report["calls"]}
    assert rows[("T2", "c2")]["arr_delta_s"] == -30


def test_conflicts_resolved_introduced_and_persisting() -> None:
    base = minimal()
    base["trains"]["T3"] = copy.deepcopy(base["trains"]["T1"])
    retimed = shift_train(copy.deepcopy(base), "T3", 340)  # S1 needs 345 s
    report = _compare(base, retimed)
    keys = {name: [c["key"] for c in rows] for name, rows in report["conflicts"].items()}
    assert "section/S1/T1#1/T3#1" in keys["persisting"]
    # Running later, T3 now overlaps T2's preparation at B.1.
    assert keys["introduced"] == ["station_track/B.1/T2#1/T3#1"]
    assert "zone/A.T/T1#1/T3#1" in keys["resolved"]
    persisting = {c["key"]: c for c in report["conflicts"]["persisting"]}
    assert persisting["section/S1/T1#1/T3#1"]["deficit_delta_s"] == -340


def test_a_reroute_keeps_conflicts_persisting() -> None:
    report = _compare(_loop_pair(False), _loop_pair(True))
    persisting = {c["key"] for c in report["conflicts"]["persisting"]}
    assert {"section/QR/L#1/M#1", "station_track/Q.1/L#1/M#1"} <= persisting
    assert report["trains"]["path_changed"] == ["L"]
    # The documented limitation: an earlier visit to R.1 renumbers L's last one.
    assert {c["key"] for c in report["conflicts"]["introduced"]} == {"station_track/R.1/L#2/M#1"}
    assert {c["key"] for c in report["conflicts"]["resolved"]} == {"station_track/R.1/L#1/M#1"}


def test_entity_differences() -> None:
    changed = minimal()
    changed["infrastructure"]["sections"]["S1"]["line_speed_kmh"] = 80
    del changed["trains"]["T2"]
    changed["disruptions"]["X"] = {
        "kind": "closure",
        "resource": {"kind": "zone", "id": "A.T"},
        "window": {"start": 0, "end": 10},
    }
    report = _compare(minimal(), changed)
    assert report["infrastructure"]["sections"] == {"added": [], "removed": [], "changed": ["S1"]}
    assert report["trains"]["removed"] == ["T2"]
    assert report["disruptions"]["added"] == ["X"]


def test_comparison_is_deterministic() -> None:
    a, b = generate_regional(1), generate_regional(2)
    first = json.dumps(compare(a, b), sort_keys=False)
    assert first == json.dumps(compare(a, b), sort_keys=False)
    assert first == json.dumps(compare(generate_regional(1), generate_regional(2)), sort_keys=False)


# --- command line ------------------------------------------------------------------------


def test_apply_and_diff_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    doc, batch, out = tmp_path / "a b.json", tmp_path / "batch.json", tmp_path / "out.json"
    doc.write_bytes(encode(minimal()))
    batch.write_text(
        json.dumps(
            {
                "label": "late T1",
                "operations": [
                    {
                        "op": "shift",
                        "train": "T1",
                        "from_call": "c1",
                        "from_event": "dep",
                        "delta_s": 60,
                    }
                ],
            }
        )
    )
    assert main(["apply", str(doc), str(batch), "-o", str(out)]) == EXIT_OK
    assert capsys.readouterr().err.startswith("sha256 ")
    assert main(["diff", str(doc), str(out)]) == EXIT_OK
    text = capsys.readouterr().out
    assert "destination delay: 1 train(s) late, total 60 s, max 60 s" in text
    assert main(["diff", "--json", str(doc), str(out)]) == EXIT_OK
    assert json.loads(capsys.readouterr().out)["destination_delay"]["max_s"] == 60

    batch.write_text(
        json.dumps({"label": "x", "operations": [{"op": "remove_turnback", "id": "N"}]})
    )
    assert main(["apply", str(doc), str(batch)]) == EXIT_INVALID
    assert "edit.unknown_turnback  /operations/0/id" in capsys.readouterr().err
