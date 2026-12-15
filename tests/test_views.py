"""View geometry computed by the engine (docs/architecture.md §7.2)."""

from __future__ import annotations

import itertools

import pytest

from builders import minimal
from switchyard.engine import validate
from switchyard.engine.views import UnknownView, occupation, time_distance
from switchyard.model import validate_data
from switchyard.synth import generate_regional


@pytest.fixture(scope="module")
def regional_report():  # type: ignore[no-untyped-def]
    return validate(generate_regional(3))


def test_runs_follow_the_corridor_in_time(regional_report) -> None:  # type: ignore[no-untyped-def]
    for corridor in ("main", "branch"):
        view = time_distance(regional_report, corridor)
        chainages = {p["chainage_m"] for p in view["corridor"]["points"]}
        assert view["trains"]
        for line in view["trains"]:
            for run in line["runs"]:
                assert len(run) >= 2
                times = [t for t, _ in run]
                assert times == sorted(times)
                assert {c for _, c in run} <= chainages
                # Consecutive points never jump over a corridor location.
                for (_, c0), (_, c1) in itertools.pairwise(run):
                    between = {c for c in chainages if min(c0, c1) < c < max(c0, c1)}
                    assert not between


def test_branch_trains_leave_the_main_corridor(regional_report) -> None:  # type: ignore[no-untyped-def]
    main = {t["train"]: t["runs"] for t in time_distance(regional_report, "main")["trains"]}
    branch = {t["train"]: t["runs"] for t in time_distance(regional_report, "branch")["trains"]}
    branch_only = set(branch) - {
        t for t, runs in main.items() if max(c for run in runs for _, c in run) > 13_382
    }
    assert branch_only
    for train in branch_only & set(main):
        # On the main corridor these trains end at the junction.
        assert max(c for run in main[train] for _, c in run) <= 13_382


def test_occupation_rows_hold_every_visit(regional_report) -> None:  # type: ignore[no-untyped-def]
    view = occupation(regional_report)
    bars = sum(len(row["bars"]) for row in view["rows"])
    assert bars == len(regional_report.compiled.visits)
    for row in view["rows"]:
        for bar in row["bars"]:
            start, end = bar["blocking"]
            t_in, t_out = bar["core"]
            assert start <= t_in <= t_out <= end
        conflict_resources = {
            (c["resource"]["kind"], c["resource"]["id"]) for c in row["conflicts"]
        }
        assert conflict_resources <= {(row["kind"], row["id"])}


def test_unknown_view_objects() -> None:
    report = validate(validate_data(minimal()))
    with pytest.raises(UnknownView):
        time_distance(report, "nope")
    with pytest.raises(UnknownView):
        occupation(report, location="nope")


def test_unknown_section_direction_is_taken_from_the_previous_location() -> None:
    data = minimal()
    # Without these connections neither end of S2 is known on either train.
    del data["infrastructure"]["connections"]["H.r2"]
    del data["infrastructure"]["connections"]["B.r1"]
    report = validate(validate_data(data))
    assert report.result.verdict == "INCOMPLETE"
    lines = {t["train"]: t["runs"] for t in time_distance(report, "line")["trains"]}
    assert lines["T1"] == [
        [[3000, 0], [3600, 0], [3900, 5000], [3960, 5000], [4260, 10000], [4800, 10000]]
    ]
    assert lines["T2"][0][:3] == [[5000, 10000], [5400, 10000], [5700, 5000]]


def test_a_section_with_no_known_direction_breaks_the_run() -> None:
    data = minimal()
    del data["infrastructure"]["connections"]["H.r2"]
    del data["infrastructure"]["connections"]["B.r1"]
    # T2 now starts at Alpha, which is not an end of S2: its direction is unknown.
    data["trains"]["T2"]["path"][0]["track"] = "A.1"
    report = validate(validate_data(data))
    lines = {t["train"]: t["runs"] for t in time_distance(report, "line")["trains"]}
    assert lines["T2"][0] == [[5000, 0], [5400, 0]]
    assert lines["T2"][1][0] == [5700, 5000]


def test_call_marks_are_the_stored_calls_at_corridor_locations(regional_report) -> None:  # type: ignore[no-untyped-def]
    scenario = regional_report.compiled.scenario
    view = time_distance(regional_report, "main")
    chainage = {p["location"]: p["chainage_m"] for p in view["corridor"]["points"]}
    infra = scenario.infrastructure
    marked = 0
    for line in view["trains"]:
        path = {e.id: e for e in scenario.trains[line["train"]].path if e.kind == "call"}
        for mark in line["calls"]:
            stored = path[mark["call"]]
            location = infra.station_tracks[stored.track].location
            assert (mark["track"], mark["location"]) == (stored.track, location)
            assert mark["chainage"] == chainage[location]
            assert (mark["arr"], mark["dep"], mark["activity"]) == (
                stored.arr,
                stored.dep,
                stored.activity,
            )
            assert mark["t_in"] <= mark["t_out"]
            marked += 1
    assert marked > 0


def test_station_track_bars_name_their_call(regional_report) -> None:  # type: ignore[no-untyped-def]
    for kind in ("station_track", "section"):
        for row in occupation(regional_report, kind=kind)["rows"]:
            for bar in row["bars"]:
                train = regional_report.compiled.scenario.trains[bar["train"]]
                calls = {e.id for e in train.path if e.kind == "call"}
                if kind == "station_track":
                    assert bar["call"] in calls
                else:
                    assert bar["call"] is None
