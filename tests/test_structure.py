"""One test per structural rule of docs/rules.md §2.4 and §2.5."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from builders import encode, minimal, with_turnback
from switchyard.model import InvalidDocument, parse_document

Data = dict[str, Any]


def _issues(data: Data) -> set[tuple[str, str | None]]:
    with pytest.raises(InvalidDocument) as info:
        parse_document(encode(data))
    return {(i.code, i.pointer) for i in info.value.issues}


def _infra(data: Data) -> Data:
    infra: Data = data["infrastructure"]
    return infra


def _path(data: Data, train: str) -> list[Data]:
    path: list[Data] = data["trains"][train]["path"]
    return path


# --- mutations ---------------------------------------------------------------------


def horizon_inverted(d: Data) -> None:
    d["horizon"] = {"start": 1000, "end": 1000}


def horizon_too_long(d: Data) -> None:
    d["horizon"] = {"start": 0, "end": 72 * 3600 + 1}


def track_unknown_location(d: Data) -> None:
    _infra(d)["station_tracks"]["A.2"]["location"] = "Z"


def track_at_junction(d: Data) -> None:
    _infra(d)["locations"]["H"]["kind"] = "junction"


def section_unknown_location(d: Data) -> None:
    _infra(d)["sections"]["S2"]["b"] = "Z"


def section_same_ends(d: Data) -> None:
    _infra(d)["sections"]["S1"]["b"] = "A"


def track_zero_margins(d: Data) -> None:
    _infra(d)["station_tracks"]["A.1"].update(approach_s=0, release_s=0)


def section_zero_margins(d: Data) -> None:
    _infra(d)["sections"]["S1"].update(approach_s=0, release_s=0)


def connection_zero_margins(d: Data) -> None:
    _infra(d)["connections"]["A.r1"].update(approach_s=0, release_s=0)


def connection_self(d: Data) -> None:
    _infra(d)["connections"]["H.r1"]["ends"] = [
        {"kind": "station_track", "id": "H.1", "end": "a"},
        {"kind": "station_track", "id": "H.1", "end": "b"},
    ]


def connection_wrong_location(d: Data) -> None:
    _infra(d)["connections"]["A.r1"]["ends"][0]["end"] = "b"  # S1 end b lies at H


def connection_unknown_element(d: Data) -> None:
    _infra(d)["connections"]["A.r1"]["ends"][1]["id"] = "A.9"


def connection_duplicate(d: Data) -> None:
    _infra(d)["connections"]["A.r3"] = dict(_infra(d)["connections"]["A.r1"])


def connection_foreign_zone(d: Data) -> None:
    _infra(d)["connections"]["A.r1"]["zones"] = ["B.T"]


def connection_unknown_zone(d: Data) -> None:
    _infra(d)["connections"]["A.r1"]["zones"] = ["A.Q"]


def zones_unsorted(d: Data) -> None:
    _infra(d)["zones"]["A.U"] = {"location": "A", "label": "Second"}
    _infra(d)["connections"]["A.r1"]["zones"] = ["A.U", "A.T"]


def zones_duplicated(d: Data) -> None:
    _infra(d)["connections"]["A.r1"]["zones"] = ["A.T", "A.T"]


def ends_unsorted(d: Data) -> None:
    _infra(d)["connections"]["A.r1"]["ends"].reverse()


def zone_spans_element(d: Data) -> None:
    _infra(d)["connections"]["H.r2"]["zones"] = ["H.W"]


def zone_unknown_location(d: Data) -> None:
    _infra(d)["zones"]["A.T"]["location"] = "Z"


def corridor_single_point(d: Data) -> None:
    _infra(d)["corridors"]["line"]["points"] = [{"location": "A", "chainage_m": 0}]


def corridor_repeated_location(d: Data) -> None:
    _infra(d)["corridors"]["line"]["points"][2]["location"] = "A"


def corridor_not_increasing(d: Data) -> None:
    _infra(d)["corridors"]["line"]["points"][2]["chainage_m"] = 5000


def corridor_unknown_location(d: Data) -> None:
    _infra(d)["corridors"]["line"]["points"][1]["location"] = "Z"


def train_unknown_stock(d: Data) -> None:
    d["trains"]["T1"]["stock"] = "DMU"


def train_unknown_track(d: Data) -> None:
    _path(d, "T1")[2]["track"] = "H.9"


def train_unknown_section(d: Data) -> None:
    _path(d, "T1")[1]["section"] = "S9"


def path_starts_with_section(d: Data) -> None:
    del _path(d, "T1")[0]


def path_ends_with_section(d: Data) -> None:
    del _path(d, "T1")[-1]


def path_too_short(d: Data) -> None:
    d["trains"]["T1"]["path"] = _path(d, "T1")[:2]


def path_consecutive_calls(d: Data) -> None:
    del _path(d, "T1")[3]


def path_repeated_section(d: Data) -> None:
    _path(d, "T1")[2:3] = [
        {"kind": "section", "section": "S1"},
        {"kind": "section", "section": "S1"},
    ]


def call_id_duplicate(d: Data) -> None:
    _path(d, "T1")[4]["id"] = "c1"


def first_call_is_pass(d: Data) -> None:
    _path(d, "T1")[0].update(activity="pass", arr=3600, min_dwell_s=0)


def last_call_is_pass(d: Data) -> None:
    _path(d, "T1")[4].update(activity="pass", dep=4260)


def intermediate_arrival_missing(d: Data) -> None:
    _path(d, "T1")[2]["arr"] = None


def intermediate_departure_missing(d: Data) -> None:
    _path(d, "T1")[2]["dep"] = None


def origin_arrival_missing(d: Data) -> None:
    _path(d, "T1")[0]["arr"] = None


def terminal_departure_missing(d: Data) -> None:
    _path(d, "T1")[4]["dep"] = None


def pass_times_differ(d: Data) -> None:
    _path(d, "T2")[2]["dep"] = 5730


def pass_with_dwell(d: Data) -> None:
    _path(d, "T2")[2]["min_dwell_s"] = 30


def turnback_inbound_keeps_departure(d: Data) -> None:
    with_turnback(d)
    _path(d, "T1")[4]["dep"] = 4800


def turnback_outbound_keeps_arrival(d: Data) -> None:
    with_turnback(d)
    _path(d, "T2")[0]["arr"] = 5000


def turnback_same_train(d: Data) -> None:
    d["turnbacks"]["TB1"] = {"inbound": "T1", "outbound": "T1"}


def turnback_unknown_train(d: Data) -> None:
    with_turnback(d)
    d["turnbacks"]["TB1"]["outbound"] = "T9"


def turnback_inbound_twice(d: Data) -> None:
    with_turnback(d)
    d["trains"]["T3"] = d["trains"]["T2"]
    d["turnbacks"]["TB2"] = {"inbound": "T1", "outbound": "T3"}


def turnback_cycle(d: Data) -> None:
    with_turnback(d)
    d["turnbacks"]["TB2"] = {"inbound": "T2", "outbound": "T1"}
    _path(d, "T2")[4]["dep"] = None
    _path(d, "T1")[0]["arr"] = None


def turnback_stock_differs(d: Data) -> None:
    with_turnback(d)
    d["stock_types"]["EMU2"] = dict(d["stock_types"]["EMU"])
    d["trains"]["T2"]["stock"] = "EMU2"


def closure_empty_window(d: Data) -> None:
    d["disruptions"]["D1"] = {
        "kind": "closure",
        "resource": {"kind": "section", "id": "S1"},
        "window": {"start": 100, "end": 100},
    }


def closure_unknown_resource(d: Data) -> None:
    d["disruptions"]["D1"] = {
        "kind": "closure",
        "resource": {"kind": "zone", "id": "S1"},
        "window": {"start": 100, "end": 200},
    }


def restriction_unknown_section(d: Data) -> None:
    d["disruptions"]["D1"] = {
        "kind": "speed_restriction",
        "section": "S9",
        "window": {"start": 200, "end": 100},
        "speed_kmh": 40,
        "extra_s": 0,
    }


def delay_unknown_train(d: Data) -> None:
    d["disruptions"]["D1"] = {
        "kind": "delay",
        "train": "T9",
        "call": "c1",
        "event": "dep",
        "not_before": 0,
    }


def delay_unknown_call(d: Data) -> None:
    d["disruptions"]["D1"] = {
        "kind": "delay",
        "train": "T1",
        "call": "c9",
        "event": "dep",
        "not_before": 0,
    }


def delay_on_elided_event(d: Data) -> None:
    with_turnback(d)
    d["disruptions"]["D1"] = {
        "kind": "delay",
        "train": "T1",
        "call": "c3",
        "event": "dep",
        "not_before": 0,
    }


CS = "/infrastructure/connections"
TR = "/infrastructure/station_tracks"
CASES: list[tuple[Callable[[Data], None], str, str]] = [
    (horizon_inverted, "structure.horizon", "/horizon"),
    (horizon_too_long, "structure.horizon", "/horizon"),
    (track_unknown_location, "structure.unknown_reference", f"{TR}/A.2/location"),
    (track_at_junction, "structure.track_location_kind", f"{TR}/H.1/location"),
    (section_unknown_location, "structure.unknown_reference", "/infrastructure/sections/S2/b"),
    (section_same_ends, "structure.section_endpoints", "/infrastructure/sections/S1"),
    (track_zero_margins, "structure.margins", f"{TR}/A.1"),
    (section_zero_margins, "structure.margins", "/infrastructure/sections/S1"),
    (connection_zero_margins, "structure.margins", f"{CS}/A.r1"),
    (connection_self, "structure.connection_self", f"{CS}/H.r1/ends"),
    (connection_wrong_location, "structure.connection_location", f"{CS}/A.r1/ends/0"),
    (connection_unknown_element, "structure.unknown_reference", f"{CS}/A.r1/ends/1/id"),
    (connection_duplicate, "structure.connection_duplicate", f"{CS}/A.r3"),
    (connection_foreign_zone, "structure.zone_location", f"{CS}/A.r1/zones/0"),
    (connection_unknown_zone, "structure.unknown_reference", f"{CS}/A.r1/zones/0"),
    (zones_unsorted, "structure.unsorted_set", f"{CS}/A.r1/zones"),
    (zones_duplicated, "structure.unsorted_set", f"{CS}/A.r1/zones"),
    (ends_unsorted, "structure.unsorted_set", f"{CS}/A.r1/ends"),
    (zone_spans_element, "structure.zone_spans_element", f"{TR}/H.1"),
    (zone_unknown_location, "structure.unknown_reference", "/infrastructure/zones/A.T/location"),
    (corridor_single_point, "structure.corridor", "/infrastructure/corridors/line/points"),
    (
        corridor_repeated_location,
        "structure.corridor",
        "/infrastructure/corridors/line/points/2/location",
    ),
    (
        corridor_not_increasing,
        "structure.corridor",
        "/infrastructure/corridors/line/points/2/chainage_m",
    ),
    (
        corridor_unknown_location,
        "structure.unknown_reference",
        "/infrastructure/corridors/line/points/1/location",
    ),
    (train_unknown_stock, "structure.unknown_reference", "/trains/T1/stock"),
    (train_unknown_track, "structure.unknown_reference", "/trains/T1/path/2/track"),
    (train_unknown_section, "structure.unknown_reference", "/trains/T1/path/1/section"),
    (path_starts_with_section, "structure.path_shape", "/trains/T1/path"),
    (path_ends_with_section, "structure.path_shape", "/trains/T1/path"),
    (path_too_short, "structure.path_shape", "/trains/T1/path"),
    (path_consecutive_calls, "structure.path_shape", "/trains/T1/path/3"),
    (path_repeated_section, "structure.path_shape", "/trains/T1/path/3"),
    (call_id_duplicate, "structure.call_id_duplicate", "/trains/T1/path/4/id"),
    (first_call_is_pass, "structure.call_activity", "/trains/T1/path/0/activity"),
    (last_call_is_pass, "structure.call_activity", "/trains/T1/path/4/activity"),
    (intermediate_arrival_missing, "structure.call_times", "/trains/T1/path/2/arr"),
    (intermediate_departure_missing, "structure.call_times", "/trains/T1/path/2/dep"),
    (origin_arrival_missing, "structure.call_times", "/trains/T1/path/0/arr"),
    (terminal_departure_missing, "structure.call_times", "/trains/T1/path/4/dep"),
    (pass_times_differ, "structure.call_times", "/trains/T2/path/2"),
    (pass_with_dwell, "structure.call_times", "/trains/T2/path/2/min_dwell_s"),
    (turnback_inbound_keeps_departure, "structure.call_times", "/trains/T1/path/4/dep"),
    (turnback_outbound_keeps_arrival, "structure.call_times", "/trains/T2/path/0/arr"),
    (turnback_same_train, "structure.turnback_endpoints", "/turnbacks/TB1"),
    (turnback_unknown_train, "structure.unknown_reference", "/turnbacks/TB1/outbound"),
    (turnback_inbound_twice, "structure.turnback_endpoints", "/turnbacks/TB2/inbound"),
    (turnback_cycle, "structure.turnback_cycle", "/turnbacks/TB1"),
    (turnback_stock_differs, "structure.turnback_stock", "/turnbacks/TB1"),
    (closure_empty_window, "structure.window", "/disruptions/D1/window"),
    (closure_unknown_resource, "structure.unknown_reference", "/disruptions/D1/resource/id"),
    (restriction_unknown_section, "structure.unknown_reference", "/disruptions/D1/section"),
    (restriction_unknown_section, "structure.window", "/disruptions/D1/window"),
    (delay_unknown_train, "structure.unknown_reference", "/disruptions/D1/train"),
    (delay_unknown_call, "structure.delay_event", "/disruptions/D1/call"),
    (delay_on_elided_event, "structure.delay_event", "/disruptions/D1/event"),
]


@pytest.mark.parametrize(
    ("mutation", "code", "pointer"), CASES, ids=lambda v: getattr(v, "__name__", None)
)
def test_structural_rule(mutation: Callable[[Data], None], code: str, pointer: str) -> None:
    data = minimal()
    mutation(data)
    assert (code, pointer) in _issues(data)


def test_every_structure_code_in_rules_is_exercised() -> None:
    import re
    from pathlib import Path

    rules = (Path(__file__).parent.parent / "docs" / "rules.md").read_text()
    documented = set(re.findall(r"`(structure\.[a-z_]+)`", rules))
    assert documented == {code for _, code, _ in CASES}


# --- operational problems are not structural ------------------------------------------


def test_turnback_with_valid_fields_is_accepted() -> None:
    parse_document(encode(with_turnback(minimal())))


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(
            lambda d: _path(d, "T2")[0].update(arr=3000, dep=3600), id="conflicting trains"
        ),
        pytest.param(lambda d: _path(d, "T1")[2].update(arr=3990, dep=3900), id="inverted dwell"),
        pytest.param(lambda d: _path(d, "T1")[4].update(arr=3500), id="negative running time"),
        pytest.param(lambda d: _path(d, "T1")[2].update(track="A.1"), id="track at wrong station"),
        pytest.param(
            lambda d: _path(d, "T1")[0].update(track="A.2"), id="passenger stop without platform"
        ),
        pytest.param(
            lambda d: _path(d, "T1")[4].update(arr=90_000, dep=90_500), id="beyond horizon"
        ),
        pytest.param(
            lambda d: _infra(d)["sections"]["S1"].update(directions="ba"),
            id="direction not permitted",
        ),
        pytest.param(lambda d: d["stock_types"]["EMU"].update(length_m=400), id="train too long"),
        pytest.param(
            lambda d: d["disruptions"].update(
                D1={
                    "kind": "closure",
                    "resource": {"kind": "section", "id": "S1"},
                    "window": {"start": 0, "end": 86_400},
                }
            ),
            id="closed section in use",
        ),
    ],
)
def test_operational_problems_are_structurally_valid(mutation: Callable[[Data], None]) -> None:
    data = minimal()
    mutation(data)
    parse_document(encode(data))


def test_turnback_track_mismatch_is_operational() -> None:
    data = with_turnback(minimal())
    _path(data, "T2")[0]["track"] = "A.1"
    parse_document(encode(data))
