"""Engine behaviour on hand-written micro-scenarios (docs/rules.md §4–§13).

Times below are derived by hand from the builders: tracks have margins
30/30, sections 30/15 with reversal 60, connections 30/20. A 5 km section at
100 km/h takes 180 s, plus 30 s acceleration from and 20 s braking to a stop.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from builders import (
    _connection,
    _end,
    _track,
    call,
    minimal,
    sec,
    shift_train,
    train,
    triangle,
    with_turnback,
)
from switchyard.engine import validate
from switchyard.model import document_hash, validate_data

Row = tuple[str, str | None, str | None, str | None, str | None, int | None]


def run(data: dict[str, Any]) -> dict[str, Any]:
    return validate(validate_data(data)).result.to_json()


def conflicts(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["key"]: c for c in result["conflicts"]}


def findings(result: dict[str, Any]) -> set[Row]:
    return {
        (f["code"], f["train"], f["position"], f["event"], f["ref"], f["deficit"])
        for f in result["findings"]
    }


def codes(result: dict[str, Any]) -> set[str]:
    return {f["code"] for f in result["findings"]}


def coverage(result: dict[str, Any]) -> set[tuple[str, str, str]]:
    return {(c["code"], c["train"], c["position"]) for c in result["coverage"]}


def tb() -> dict[str, Any]:
    return with_turnback(minimal())


def follower(data: dict[str, Any], source: str, new: str, delta: int) -> dict[str, Any]:
    data["trains"][new] = copy.deepcopy(data["trains"][source])
    return shift_train(data, new, delta)


# --- baselines -------------------------------------------------------------------


@pytest.mark.parametrize("make", [minimal, tb])
def test_baselines_are_feasible(make: Any) -> None:
    assert run(make()) == {"verdict": "FEASIBLE", "conflicts": [], "findings": [], "coverage": []}


def test_validation_does_not_change_the_document_hash() -> None:
    scenario = validate_data(tb())
    before = document_hash(scenario)
    report = validate(scenario)
    assert report.document_hash == before
    assert document_hash(scenario) == before


def test_report_json_carries_metadata_and_messages() -> None:
    data = follower(minimal(), "T1", "T3", 0)
    report = validate(validate_data(data)).to_json()
    assert report["verdict"] == "CONFLICTED"
    assert len(report["document_hash"]) == 64
    assert isinstance(report["rules_version"], int)
    assert all(isinstance(item["message"], str) for item in report["conflicts"])
    assert all(isinstance(item["message"], str) for item in report["findings"])


# --- pair rule on sections ---------------------------------------------------------


def test_same_direction_headway_boundary() -> None:
    # T1 blocks S1 over [3570, 3915); a follower shifted by x blocks [3570+x, 3915+x).
    key = "section/S1/T1#1/T3#1"
    assert key not in conflicts(run(follower(minimal(), "T1", "T3", 345)))
    conflict = conflicts(run(follower(minimal(), "T1", "T3", 344)))[key]
    assert conflict["kind"] == "HEADWAY"
    assert conflict["deficit_s"] == 1
    assert conflict["gap_s"] == 0
    assert conflict["first"] == {"train": "T1", "position": "1", "occurrence": 1}
    assert conflict["first_interval"] == [3570, 3915]
    assert conflict["second_interval"] == [3914, 4259]


def test_opposing_movement_boundary_includes_reversal_margin() -> None:
    # T2 blocks S1 over [5670−y, 6015−y) in the opposite direction; gap 60.
    key = "section/S1/T1#1/T2#1"
    assert key not in conflicts(run(shift_train(minimal(), "T2", -1695)))
    conflict = conflicts(run(shift_train(minimal(), "T2", -1696)))[key]
    assert conflict["kind"] == "OPPOSING_MOVEMENT"
    assert conflict["gap_s"] == 60
    assert conflict["deficit_s"] == 1


def test_invalid_overtaking() -> None:
    data = follower(minimal(), "T1", "T3", 0)
    path = data["trains"]["T3"]["path"]
    path[0]["dep"] = 3650  # leaves A after T1 ...
    path[2]["arr"] = 3890  # ... and reaches H before it
    conflict = conflicts(run(data))["section/S1/T1#1/T3#1"]
    assert conflict["kind"] == "INVALID_OVERTAKING"


def test_simultaneous_events_conflict_and_order_by_train() -> None:
    result = run(follower(minimal(), "T1", "T3", 0))
    conflict = conflicts(result)["zone/A.T/T1#1/T3#1"]
    assert conflict["kind"] == "ROUTE_CONFLICT"
    assert conflict["first"]["train"] == "T1"
    assert conflict["first_interval"] == conflict["second_interval"] == [3570, 3620]
    assert conflict["deficit_s"] == 50
    assert conflicts(result)["station_track/A.1/T1#1/T3#1"]["kind"] == "PLATFORM_OCCUPATION"


def test_track_without_platform_is_track_occupation() -> None:
    data = minimal()
    for tid in ("T1", "T3"):
        if tid == "T3":
            follower(data, "T1", "T3", 0)
        first = data["trains"][tid]["path"][0]
        first["track"], first["activity"] = "A.2", "operational"
    assert conflicts(run(data))["station_track/A.2/T1#1/T3#1"]["kind"] == "TRACK_OCCUPATION"


def test_conflict_identity_is_independent_of_scheduled_order() -> None:
    # The follower first runs 200 s behind T1, then 200 s ahead of it: the same
    # pair of visits stays in conflict, under the same key, in reverse order.
    behind = conflicts(run(follower(minimal(), "T1", "T3", 200)))
    ahead = conflicts(run(follower(minimal(), "T1", "T3", -200)))
    key = "section/S1/T1#1/T3#1"
    assert behind[key]["first"]["train"] == "T1"
    assert ahead[key]["first"]["train"] == "T3"
    pair = {k for k in behind if "T1#" in k and "T3#" in k}
    assert pair == {k for k in ahead if "T1#" in k and "T3#" in k}
    assert key in pair


# --- turnbacks -----------------------------------------------------------------------


def test_turnback_endpoints_form_one_visit() -> None:
    report = validate(validate_data(tb()))
    b1 = [v for v in report.compiled.visits if v.resource_id == "B.1"]
    assert [(v.id.train, v.id.position, v.start, v.end) for v in b1] == [("T1", "4", 4230, 5430)]


def test_turnback_reoccupation_is_self_reoccupation() -> None:
    data = tb()
    data["trains"]["T2"]["path"][0]["dep"] = 4300
    data["trains"]["T2"]["path"][2]["arr"] = data["trains"]["T2"]["path"][2]["dep"] = 4600
    result = run(data)
    zone = conflicts(result)["zone/B.T/T1#1/T2#1"]
    assert zone["kind"] == "SELF_REOCCUPATION"
    assert zone["deficit_s"] == 10
    assert ("MIN_TURNAROUND", "T1", "4", None, "TB1", 260) in findings(result)


def test_turnaround_requires_reversal_when_reversing() -> None:
    data = tb()
    data["stock_types"]["EMU"]["min_reversal_s"] = 1500
    # T1 enters B.1 at end a and T2 leaves at end a: the consist reverses.
    assert ("MIN_TURNAROUND", "T1", "4", None, "TB1", 1500 - 1140) in findings(run(data))


def _through_turnback(drop: str | None) -> dict[str, Any]:
    """I runs P → Q and turns into O, which continues Q → R through end b of Q.1."""
    data = triangle()
    data["stock_types"]["EMU"]["min_reversal_s"] = 600
    data["trains"]["I"] = train(
        [
            call("p", "P.1", "passenger", 1000, 1100),
            sec("PQ"),
            call("q", "Q.1", "passenger", 1400, None),
        ]
    )
    data["trains"]["O"] = train(
        [
            call("q", "Q.1", "passenger", None, 1800),
            sec("QR"),
            call("r", "R.1", "passenger", 2100, 2200),
        ]
    )
    data["turnbacks"]["TB"] = {"inbound": "I", "outbound": "O"}
    if drop:
        del data["infrastructure"]["connections"][drop]
    return data


def test_turnback_without_reversal_needs_only_turnaround() -> None:
    assert run(_through_turnback(None))["verdict"] == "FEASIBLE"


@pytest.mark.parametrize("drop", ["Q.w", "Q.e"])
def test_turnback_with_unknown_end_assumes_reversal(drop: str) -> None:
    result = run(_through_turnback(drop))
    assert ("MIN_TURNAROUND", "I", "2", None, "TB", 200) in findings(result)
    assert result["verdict"] == "INCOMPLETE"


def _with_b2(data: dict[str, Any]) -> dict[str, Any]:
    infra = data["infrastructure"]
    infra["station_tracks"]["B.2"] = _track("B", "Platform 2", 200)
    infra["connections"]["B.r2"] = _connection(
        "B", _end("section", "S2", "b"), _end("station_track", "B.2", "a"), ["B.T"]
    )
    return data


def test_turnback_track_mismatch() -> None:
    data = _with_b2(tb())
    data["stock_types"]["EMU"]["min_reversal_s"] = 1200
    data["trains"]["T2"]["path"][0]["track"] = "B.2"
    report = validate(validate_data(data))
    result = report.result.to_json()
    assert ("TURNBACK_TRACK_MISMATCH", "T1", "4", None, "TB1", None) in findings(result)
    # Different tracks: reversal is assumed, so the turnaround needs 1200 s.
    assert ("MIN_TURNAROUND", "T1", "4", None, "TB1", 60) in findings(result)
    visits = {
        (v.resource_id, v.id.train, v.id.position, v.start, v.end)
        for v in report.compiled.visits
        if v.resource_kind == "station_track" and v.resource_id.startswith("B.")
    }
    assert visits == {("B.1", "T1", "4", 4230, 5430), ("B.2", "T2", "0", 4230, 5430)}


def test_min_dwell_applies_to_both_turnback_endpoints() -> None:
    data = tb()
    data["trains"]["T1"]["path"][-1]["min_dwell_s"] = 1500
    data["trains"]["T2"]["path"][0]["min_dwell_s"] = 2000
    rows = findings(run(data))
    assert ("MIN_DWELL", "T1", "4", None, None, 360) in rows
    assert ("MIN_DWELL", "T2", "0", None, None, 860) in rows


def test_inverted_turnback_interval() -> None:
    data = tb()
    data["trains"]["T2"]["path"][0]["dep"] = 4200
    result = run(data)
    rows = findings(result)
    assert ("INVALID_INTERVAL", "T1", "4", None, "TB1", 60) in rows
    assert ("MIN_TURNAROUND", "T1", "4", None, "TB1", 360) in rows
    report = validate(validate_data(data))
    (visit,) = [v for v in report.compiled.visits if v.resource_id == "B.1"]
    assert (visit.start, visit.end) == (4170, 4290)  # envelope


# --- circular routes, reversals and invalid paths -------------------------------------


def test_circular_route_revisits_are_separate_visits() -> None:
    data = triangle()
    data["trains"]["L"] = train(
        [
            call("p1", "P.1", "passenger", 1000, 1100),
            sec("PQ"),
            call("q1", "Q.1", "pass", 1400, 1400),
            sec("QR"),
            call("r1", "R.1", "pass", 1700, 1700),
            sec("RP"),
            call("p2", "P.1", "passenger", 2000, 2100, 30),
            sec("PQ"),
            call("q2", "Q.1", "passenger", 2400, 2500),
        ]
    )
    report = validate(validate_data(data))
    assert report.result.verdict == "FEASIBLE"
    positions = sorted(v.id.position for v in report.compiled.visits if v.resource_id == "PQ")
    assert positions == ["1", "7"]
    # The same circuit, timed so that the train is back at P while its
    # previous occupation of P.1 is still blocking: it conflicts with itself.
    data["trains"]["L"]["path"][6]["arr"] = 1110
    data["trains"]["L"]["path"][6]["dep"] = 1200
    result = run(data)
    assert conflicts(result)["station_track/P.1/L#1/L#2"]["kind"] == "SELF_REOCCUPATION"


def _reversing(activity: str, dwell_until: int) -> dict[str, Any]:
    data = triangle()
    data["trains"]["L"] = train(
        [
            call("p", "P.1", "passenger", 1000, 1000 + 0),
            sec("PQ"),
            call("q", "Q.1", activity, 1300, dwell_until),
            sec("PQ"),
            call("p2", "P.1", "passenger", dwell_until + 300, dwell_until + 400),
        ]
    )
    data["trains"]["L"]["path"][0]["arr"] = 900
    return data


def test_intermediate_reversal_reoccupies_section_and_zone() -> None:
    result = run(_reversing("passenger", 1400))
    # PQ: [970, 1315) forward, then [1370, 1715) reverse; gap 60 → 5 s short.
    conflict = conflicts(result)["section/PQ/L#1/L#2"]
    assert conflict["kind"] == "SELF_REOCCUPATION"
    assert conflict["deficit_s"] == 5
    # Both passages use connection Q.w and its zone, 100 s apart: clear.
    assert "zone/Q.W/L#1/L#2" not in conflicts(result)
    assert ("MIN_REVERSAL", "L", "2", None, None, 80) in findings(result)


def test_intermediate_reversal_with_enough_time_is_feasible() -> None:
    data = _reversing("passenger", 1480)
    assert run(data)["verdict"] == "FEASIBLE"


@pytest.mark.parametrize("min_reversal", [0, 180])
def test_pass_through_the_same_end_is_a_pass_reversal(min_reversal: int) -> None:
    data = _reversing("pass", 1300)
    data["stock_types"]["EMU"]["min_reversal_s"] = min_reversal
    result = run(data)
    rows = findings(result)
    assert ("PASS_REVERSAL", "L", "2", None, None, None) in rows
    assert not any(r[0] == "MIN_REVERSAL" for r in rows)
    assert conflicts(result)["zone/Q.W/L#1/L#2"]["kind"] == "SELF_REOCCUPATION"


def test_section_entered_and_left_through_the_same_end() -> None:
    data = triangle()
    data["trains"]["L"] = train(
        [
            call("p", "P.1", "passenger", 900, 1000),
            sec("PQ"),
            call("p2", "P.1", "passenger", 1300, 1400),
        ]
    )
    data["infrastructure"]["sections"]["PQ"]["directions"] = "ba"
    data["trains"]["M"] = train(
        [
            call("p", "P.1", "passenger", 1700, 1800),
            sec("PQ"),
            call("q", "Q.1", "passenger", 2100, 2200),
        ]
    )
    result = run(data)
    rows = findings(result)
    assert ("INVALID_SECTION_TRAVERSAL", "L", "1", None, None, None) in rows
    # No direction is assigned to a contradictory traversal ...
    assert ("DIRECTION_NOT_PERMITTED", "L", "1", None, None, None) not in rows
    assert ("DIRECTION_NOT_PERMITTED", "M", "1", None, None, None) in rows
    assert result["coverage"] == []
    # ... and the conservative reversal gap applies against other trains:
    # L blocks PQ over [970, 1315); M from 1770.
    shifted = shift_train(copy.deepcopy(data), "M", 1315 + 60 - 1771)
    conflict = conflicts(run(shifted))["section/PQ/L#1/M#1"]
    assert (conflict["kind"], conflict["gap_s"], conflict["deficit_s"]) == ("HEADWAY", 60, 1)


def test_missing_connection_is_incomplete_and_conservative() -> None:
    data = minimal()
    del data["infrastructure"]["connections"]["H.r1"]
    result = run(data)
    assert result["verdict"] == "INCOMPLETE"
    assert coverage(result) == {
        ("UNCHECKED_CONNECTION", "T1", "1:c"),
        ("UNCHECKED_CONNECTION", "T2", "2:c"),
    }
    rows = findings(result)
    assert ("PATH_DISCONNECTED", "T1", "1:c", None, None, None) in rows
    # T1 stops at H.1 with an unknown entry end: treated as reversing.
    assert ("MIN_REVERSAL", "T1", "2", None, None, 120) in rows
    # T2 passes H.1 with an unknown exit end: not assumed to reverse.
    assert not any(r[0] == "MIN_REVERSAL" and r[1] == "T2" for r in rows)


def test_unknown_section_direction_uses_reversal_gap() -> None:
    data = minimal()
    connections = data["infrastructure"]["connections"]
    del connections["A.r1"], connections["H.r1"]
    result = run(data)
    assert ("UNCHECKED_DIRECTION", "T1", "1") in coverage(result)
    assert result["verdict"] == "INCOMPLETE"
    # T1 blocks S1 over [3570, 3915) in an unknown direction. A same-direction
    # follower then needs the reversal gap as well.
    data = follower(data, "T1", "T3", 345)
    conflict = conflicts(run(data))["section/S1/T1#1/T3#1"]
    assert (conflict["kind"], conflict["gap_s"], conflict["deficit_s"]) == ("HEADWAY", 60, 60)


# --- invalid timing ----------------------------------------------------------------


def test_zero_running_time_section_is_kept_as_envelope() -> None:
    data = minimal()
    data["trains"]["T1"]["path"][2]["arr"] = 3600
    data["trains"]["T1"]["path"][2]["dep"] = 3660
    report = validate(validate_data(data))
    rows = findings(report.result.to_json())
    assert ("INVALID_INTERVAL", "T1", "1", None, None, 1) in rows
    assert ("MIN_RUNNING_TIME", "T1", "0", None, None, 230) in rows
    (s1,) = [v for v in report.compiled.visits if v.id == v.id.__class__("T1", "1")]
    assert (s1.start, s1.end) == (3570, 3615)


def test_inverted_call_interval() -> None:
    data = minimal()
    data["trains"]["T1"]["path"][2]["dep"] = 3850
    report = validate(validate_data(data))
    rows = findings(report.result.to_json())
    assert ("INVALID_INTERVAL", "T1", "2", None, None, 50) in rows
    assert ("MIN_DWELL", "T1", "2", None, None, 80) in rows
    (h1,) = [v for v in report.compiled.visits if v.resource_id == "H.1" and v.id.train == "T1"]
    assert (h1.start, h1.end) == (3820, 3930)


def test_running_time_boundary() -> None:
    data = minimal()
    data["trains"]["T1"]["path"][2]["arr"] = 3830  # exactly the 230 s minimum
    data["trains"]["T1"]["path"][2]["dep"] = 3860
    assert "MIN_RUNNING_TIME" not in codes(run(data))
    data["trains"]["T1"]["path"][2]["arr"] = 3829
    assert ("MIN_RUNNING_TIME", "T1", "0", None, None, 1) in findings(run(data))


def test_dwell_boundary() -> None:
    data = minimal()
    data["trains"]["T1"]["path"][2]["min_dwell_s"] = 60
    assert "MIN_DWELL" not in codes(run(data))
    data["trains"]["T1"]["path"][2]["min_dwell_s"] = 61
    assert ("MIN_DWELL", "T1", "2", None, None, 1) in findings(run(data))


def test_dwell_applies_at_origin_and_destination() -> None:
    data = minimal()
    data["trains"]["T1"]["path"][0]["min_dwell_s"] = 700
    data["trains"]["T1"]["path"][-1]["min_dwell_s"] = 600
    rows = findings(run(data))
    assert ("MIN_DWELL", "T1", "0", None, None, 100) in rows
    assert ("MIN_DWELL", "T1", "4", None, None, 60) in rows
    assert "MIN_REVERSAL" not in codes(run(data))


# --- overnight ---------------------------------------------------------------------


def test_overnight_service_is_not_wrapped() -> None:
    data = follower(minimal(), "T1", "T3", 344)
    data["horizon"] = {"start": 80_000, "end": 200_000}
    for tid in data["trains"]:
        shift_train(data, tid, 83_000)  # T1 runs 23:40 → 24:21
    result = run(data)
    conflict = conflicts(result)["section/S1/T1#1/T3#1"]
    assert conflict["first_interval"] == [86_570, 86_915]
    assert conflict["deficit_s"] == 1
    assert result["findings"] == []


# --- platforms, direction, horizon ---------------------------------------------------


def test_platform_too_short_but_passes_exempt() -> None:
    data = minimal()
    data["stock_types"]["EMU"]["length_m"] = 150
    rows = findings(run(data))
    assert rows == {("PLATFORM_TOO_SHORT", "T1", "2", None, None, 30)}


def test_train_too_long_for_the_track() -> None:
    data = minimal()
    data["stock_types"]["EMU"]["length_m"] = 260
    rows = findings(run(data))
    too_long = {(r[1], r[2]) for r in rows if r[0] == "TRAIN_TOO_LONG"}
    assert too_long == {("T1", "0"), ("T1", "2"), ("T1", "4"), ("T2", "0"), ("T2", "4")}


def test_platform_required_only_for_passenger_stops() -> None:
    data = minimal()
    data["trains"]["T1"]["path"][0]["track"] = "A.2"
    assert ("PLATFORM_REQUIRED", "T1", "0", None, None, None) in findings(run(data))
    data["trains"]["T1"]["path"][0]["activity"] = "operational"
    assert run(data)["verdict"] == "FEASIBLE"


def test_direction_not_permitted() -> None:
    data = minimal()
    data["infrastructure"]["sections"]["S1"]["directions"] = "ba"
    data["infrastructure"]["station_tracks"]["H.1"]["directions"] = "ab"
    rows = findings(run(data))
    assert rows == {
        ("DIRECTION_NOT_PERMITTED", "T1", "1", None, None, None),
        ("DIRECTION_NOT_PERMITTED", "T2", "2", None, None, None),
    }


def test_horizon_boundaries() -> None:
    data = minimal()
    data["horizon"] = {"start": 3000, "end": 6600}
    assert findings(run(data)) == {("OUTSIDE_HORIZON", "T2", "4", "dep", None, None)}
    data["horizon"] = {"start": 3001, "end": 6601}
    assert findings(run(data)) == {("OUTSIDE_HORIZON", "T1", "0", "arr", None, None)}


# --- disruptions ---------------------------------------------------------------------


def _disruption(data: dict[str, Any], did: str, body: dict[str, Any]) -> dict[str, Any]:
    data["disruptions"][did] = body
    return data


def _closure(kind: str, rid: str, start: int, end: int) -> dict[str, Any]:
    return {
        "kind": "closure",
        "resource": {"kind": kind, "id": rid},
        "window": {"start": start, "end": end},
    }


def test_closure_boundary() -> None:
    # T1 blocks S1 over [3570, 3915).
    data = _disruption(minimal(), "X", _closure("section", "S1", 3915, 5000))
    assert run(data)["verdict"] == "FEASIBLE"
    data = _disruption(minimal(), "X", _closure("section", "S1", 3914, 5000))
    assert findings(run(data)) == {("CLOSED_RESOURCE", "T1", "1", None, "X", None)}


def test_closure_of_zone_and_merged_turnback_visit() -> None:
    data = _disruption(tb(), "Z", _closure("zone", "H.E", 3900, 3950))
    data = _disruption(data, "B", _closure("station_track", "B.1", 5000, 5001))
    assert findings(run(data)) == {
        ("CLOSED_RESOURCE", "T1", "2:c", None, "Z", None),
        ("CLOSED_RESOURCE", "T1", "4", None, "B", None),
    }


def _restriction(start: int, end: int, speed: int, extra: int) -> dict[str, Any]:
    return {
        "kind": "speed_restriction",
        "section": "S1",
        "window": {"start": start, "end": end},
        "speed_kmh": speed,
        "extra_s": extra,
    }


def test_restriction_applies_when_window_meets_the_leg() -> None:
    # T1's leg over S1 spans [3600, 3900). At 50 km/h S1 takes 360 s (+50).
    data = _disruption(minimal(), "R", _restriction(3900, 4000, 50, 0))
    assert run(data)["verdict"] == "FEASIBLE"
    data = _disruption(minimal(), "R", _restriction(3899, 4000, 50, 0))
    assert findings(run(data)) == {("MIN_RUNNING_TIME", "T1", "0", None, None, 110)}


def test_several_restrictions_combine() -> None:
    data = _disruption(minimal(), "R1", _restriction(0, 4000, 80, 10))
    data = _disruption(data, "R2", _restriction(3000, 3700, 50, 5))
    assert findings(run(data)) == {("MIN_RUNNING_TIME", "T1", "0", None, None, 125)}


def test_delay_release() -> None:
    delay = {"kind": "delay", "train": "T1", "call": "c2", "event": "dep", "not_before": 3960}
    assert run(_disruption(minimal(), "D", delay))["verdict"] == "FEASIBLE"
    delay["not_before"] = 4000
    assert findings(run(_disruption(minimal(), "D", delay))) == {
        ("BEFORE_RELEASE", "T1", "2", "dep", "D", 40)
    }


# --- ordering ------------------------------------------------------------------------


def test_result_lists_are_sorted() -> None:
    data = follower(minimal(), "T1", "T3", 0)
    data["stock_types"]["EMU"]["length_m"] = 260
    del data["infrastructure"]["connections"]["H.r2"]
    result = run(data)
    keys = [c["key"] for c in result["conflicts"]]
    assert keys == sorted(keys)
    assert result["findings"] == sorted(
        result["findings"],
        key=lambda f: (
            f["code"],
            f["train"],
            _order(f["position"]),
            f["event"] or "",
            f["ref"] or "",
        ),
    )


def _order(position: str) -> int:
    return 2 * int(position[:-2]) + 1 if position.endswith(":c") else 2 * int(position)


def test_every_operational_code_in_the_rules_is_exercised_here() -> None:
    import re
    from pathlib import Path

    root = Path(__file__).parent.parent
    rules = (root / "docs" / "rules.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"`([A-Z][A-Z_]{3,})`", rules)) - {"UPPER_CASE"}
    source = Path(__file__).read_text(encoding="utf-8")
    exercised = set(re.findall(r'"([A-Z][A-Z_]{3,})"', source))
    assert documented
    assert documented - exercised == set()


# --- identity across path edits, shared occupations, units ---------------------------


def _loop_pair(detour: bool) -> dict[str, Any]:
    """L runs to R.1 via Q; M follows it out of Q.1 too closely.

    With ``detour``, L starts one station earlier, which inserts two path
    elements in front of its Q.1 and QR visits.
    """
    data = triangle()
    head = (
        [call("r0", "R.1", "passenger", 600, 700), sec("RP"), call("p", "P.1", "pass", 1000, 1000)]
        if detour
        else [call("p", "P.1", "passenger", 900, 1000)]
    )
    data["trains"]["L"] = train(
        [
            *head,
            sec("PQ"),
            call("q", "Q.1", "pass", 1300, 1300),
            sec("QR"),
            call("r", "R.1", "passenger", 1600, 1700),
        ]
    )
    data["trains"]["M"] = train(
        [
            call("q", "Q.1", "passenger", 1250, 1350),
            sec("QR"),
            call("r", "R.1", "passenger", 1700, 1800),
        ]
    )
    return data


def test_conflict_keys_survive_insertions_earlier_in_the_path() -> None:
    direct, detour = run(_loop_pair(False)), run(_loop_pair(True))
    for key in ("section/QR/L#1/M#1", "station_track/Q.1/L#1/M#1"):
        assert key in conflicts(direct)
        assert key in conflicts(detour)
    # Positions moved by two elements; the keys did not.
    assert conflicts(direct)["section/QR/L#1/M#1"]["first"]["position"] == "3"
    assert conflicts(detour)["section/QR/L#1/M#1"]["first"]["position"] == "5"
    # Documented limitation: the detour adds an earlier visit of L to R.1, so
    # its final R.1 visit is now the second occurrence.
    assert "station_track/R.1/L#1/M#1" in conflicts(direct)
    assert "station_track/R.1/L#2/M#1" in conflicts(detour)


def test_merged_turnback_occupation_names_both_services() -> None:
    data = follower(tb(), "T1", "T3", 500)
    data["trains"]["T3"]["path"][-1]["dep"] = 5300
    data["disruptions"]["X"] = {
        "kind": "closure",
        "resource": {"kind": "station_track", "id": "B.1"},
        "window": {"start": 5000, "end": 5100},
    }
    report = validate(validate_data(data)).to_json()
    conflict = next(c for c in report["conflicts"] if c["key"] == "station_track/B.1/T1#1/T3#1")
    sides = {c["train"]: c["services"] for c in (conflict["first"], conflict["second"])}
    assert sides == {"T1": ["T1", "T2"], "T3": ["T3"]}
    closed = {
        (f["train"], tuple(f["services"]))
        for f in report["findings"]
        if f["code"] == "CLOSED_RESOURCE"
    }
    assert ("T1", ("T1", "T2")) in closed
    assert ("T3", ("T3",)) in closed


def test_length_deficits_are_in_metres_and_timing_deficits_in_seconds() -> None:
    data = minimal()
    data["stock_types"]["EMU"]["length_m"] = 150
    data["trains"]["T1"]["path"][2]["min_dwell_s"] = 61
    units = {(f["code"], f["deficit"], f["unit"]) for f in run(data)["findings"]}
    assert units == {("PLATFORM_TOO_SHORT", 30, "m"), ("MIN_DWELL", 1, "s")}
