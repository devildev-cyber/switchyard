"""Edit batches: parsing, operations, rejection and editing alternatives."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from builders import call, minimal, sec, train, triangle, with_turnback
from switchyard.edit import (
    EditBatch,
    EditRejected,
    OptionError,
    apply_batch,
    path_options,
    track_options,
)
from switchyard.engine import validate
from switchyard.model import (
    InvalidDocument,
    document_data,
    document_hash,
    parse_model,
    validate_data,
)


def batch(*operations: dict[str, Any], label: str = "test") -> EditBatch:
    return parse_model(
        json.dumps({"label": label, "operations": list(operations)}).encode(), EditBatch
    )


def edited(data: dict[str, Any], *operations: dict[str, Any]) -> dict[str, Any]:
    return document_data(apply_batch(validate_data(data), batch(*operations)))


def rejected(data: dict[str, Any], *operations: dict[str, Any]) -> EditRejected:
    with pytest.raises(EditRejected) as info:
        apply_batch(validate_data(data), batch(*operations))
    return info.value


# --- parsing ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "code", "pointer"),
    [
        (b'{"label": "x", "operations": []}', "schema.too_short", "/operations"),
        (
            b'{"label": "x", "operations": [{"op": "fly"}]}',
            "schema.union_tag_invalid",
            "/operations/0",
        ),
        (
            b'{"label": "x", "operations": [{"op": "remove_turnback", "id": "A", "x": 1}]}',
            "schema.extra_forbidden",
            "/operations/0/x",
        ),
        (
            b'{"label": "x", "operations": [{"op": "shift", "train": "T1", "from_call": "c1",'
            b' "from_event": "dep", "delta_s": 1.5}]}',
            "json.float",
            None,
        ),
        (b'{"label": "x", "label": "y", "operations": []}', "json.duplicate_key", None),
    ],
)
def test_batches_are_parsed_strictly(body: bytes, code: str, pointer: str | None) -> None:
    with pytest.raises(InvalidDocument) as info:
        parse_model(body, EditBatch)
    issues = info.value.issues
    assert any(i.code == code and (pointer is None or i.pointer == pointer) for i in issues)


# --- operations ------------------------------------------------------------------------


def _call(data: dict[str, Any], train: str, index: int) -> dict[str, Any]:
    element: dict[str, Any] = data["trains"][train]["path"][index]
    return element


def test_set_times() -> None:
    data = edited(
        minimal(), {"op": "set_times", "train": "T1", "call": "c2", "arr": 3920, "dep": 3990}
    )
    assert (_call(data, "T1", 2)["arr"], _call(data, "T1", 2)["dep"]) == (3920, 3990)


def test_shift_from_departure_keeps_the_arrival() -> None:
    op = {"op": "shift", "train": "T1", "from_call": "c2", "from_event": "dep", "delta_s": 120}
    data = edited(minimal(), op)
    assert [
        _call(data, "T1", i)[e] for i, e in ((2, "arr"), (2, "dep"), (4, "arr"), (4, "dep"))
    ] == [
        3900,
        4080,
        4380,
        4920,
    ]


def test_shift_from_arrival_moves_the_whole_call() -> None:
    op = {"op": "shift", "train": "T1", "from_call": "c2", "from_event": "arr", "delta_s": -60}
    data = edited(minimal(), op)
    assert (_call(data, "T1", 2)["arr"], _call(data, "T1", 2)["dep"]) == (3840, 3900)
    assert _call(data, "T1", 0)["dep"] == 3600


def test_shift_leaves_elided_turnback_events_elided() -> None:
    op = {"op": "shift", "train": "T1", "from_call": "c1", "from_event": "arr", "delta_s": 60}
    data = edited(with_turnback(minimal()), op)
    assert _call(data, "T1", 4)["dep"] is None
    assert _call(data, "T1", 4)["arr"] == 4320


def test_set_track_and_activity() -> None:
    data = edited(
        minimal(),
        {"op": "set_track", "train": "T1", "call": "c1", "track": "A.2"},
        {
            "op": "set_activity",
            "train": "T2",
            "call": "c2",
            "activity": "operational",
            "min_dwell_s": 0,
        },
    )
    assert _call(data, "T1", 0)["track"] == "A.2"
    assert (_call(data, "T2", 2)["activity"], _call(data, "T2", 2)["min_dwell_s"]) == (
        "operational",
        0,
    )


def _detour(**changes: Any) -> dict[str, Any]:
    """T1's route from c1 to c3 again, with the passenger stop c2 changed."""
    stop = {
        "kind": "call",
        "id": "c2",
        "track": "H.1",
        "activity": "passenger",
        "arr": 3900,
        "dep": 3960,
        "min_dwell_s": 30,
        **changes,
    }
    return {
        "op": "replace_segment",
        "train": "T1",
        "from_call": "c1",
        "to_call": "c3",
        "elements": [
            {"kind": "section", "section": "S1"},
            stop,
            {"kind": "section", "section": "S2"},
        ],
    }


@pytest.mark.parametrize(
    ("operation", "pointer"),
    [
        (
            {
                "op": "set_activity",
                "train": "T1",
                "call": "c2",
                "activity": "pass",
                "min_dwell_s": 0,
            },
            "/operations/0/activity",
        ),
        ({"op": "set_track", "train": "T1", "call": "c2", "track": "B.1"}, "/operations/0/track"),
        (_detour(activity="pass", arr=3930, dep=3930, min_dwell_s=0), "/operations/0/elements"),
        (_detour(id="h"), "/operations/0/elements"),
        (_detour(track="A.2"), "/operations/0/elements"),
    ],
)
def test_passenger_stops_cannot_be_removed_by_an_edit(
    operation: dict[str, Any], pointer: str
) -> None:
    with pytest.raises(EditRejected) as info:
        apply_batch(validate_data(minimal()), batch(operation))
    assert [(i.code, i.pointer) for i in info.value.issues] == [("edit.stop_removed", pointer)]


def test_a_reroute_may_keep_a_stop_on_another_track_of_its_station() -> None:
    data = minimal()
    data["infrastructure"]["station_tracks"]["H.2"] = dict(
        data["infrastructure"]["station_tracks"]["H.1"], label="Platform 2"
    )
    result = apply_batch(validate_data(data), batch(_detour(track="H.2")))
    assert result.trains["T1"].path[2].track == "H.2"  # type: ignore[union-attr]


def test_add_and_remove_turnback() -> None:
    data = edited(minimal(), {"op": "add_turnback", "id": "TB9", "inbound": "T1", "outbound": "T2"})
    assert data["turnbacks"] == {"TB9": {"inbound": "T1", "outbound": "T2"}}
    assert _call(data, "T1", 4)["dep"] is None
    assert _call(data, "T2", 0)["arr"] is None
    restored = edited(data, {"op": "remove_turnback", "id": "TB9"})
    # docs/rules.md §7.4: the elided events take the partner's times.
    assert _call(restored, "T1", 4)["dep"] == 5400
    assert _call(restored, "T2", 0)["arr"] == 4260


def test_put_and_remove_disruption() -> None:
    closure = {
        "kind": "closure",
        "resource": {"kind": "section", "id": "S1"},
        "window": {"start": 3000, "end": 4000},
    }
    data = edited(minimal(), {"op": "put_disruption", "id": "X", "disruption": closure})
    assert data["disruptions"]["X"] == closure
    report = validate(validate_data(data)).result
    assert [f.code for f in report.findings] == ["CLOSED_RESOURCE"]
    assert edited(data, {"op": "remove_disruption", "id": "X"})["disruptions"] == {}


def test_replace_segment_with_new_calls() -> None:
    elements = [
        {"kind": "section", "section": "S2"},
        {
            "kind": "call",
            "id": "h",
            "track": "H.1",
            "activity": "pass",
            "arr": 5720,
            "dep": 5720,
            "min_dwell_s": 0,
        },
        {"kind": "section", "section": "S1"},
    ]
    op = {
        "op": "replace_segment",
        "train": "T2",
        "from_call": "c1",
        "to_call": "c3",
        "elements": elements,
    }
    data = edited(minimal(), op)
    path = data["trains"]["T2"]["path"]
    assert [e.get("id") or e["section"] for e in path] == ["c1", "S2", "h", "S1", "c3"]
    assert path[2]["arr"] == 5720


# --- rejection -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operation", "code", "pointer"),
    [
        (
            {"op": "set_track", "train": "T9", "call": "c1", "track": "A.2"},
            "edit.unknown_train",
            "/operations/1/train",
        ),
        (
            {"op": "set_track", "train": "T1", "call": "c9", "track": "A.2"},
            "edit.unknown_call",
            "/operations/1/call",
        ),
        ({"op": "remove_turnback", "id": "TB9"}, "edit.unknown_turnback", "/operations/1/id"),
        ({"op": "remove_disruption", "id": "X"}, "edit.unknown_disruption", "/operations/1/id"),
        (
            {
                "op": "replace_segment",
                "train": "T1",
                "from_call": "c3",
                "to_call": "c1",
                "elements": [{"kind": "section", "section": "S1"}],
            },
            "edit.call_order",
            "/operations/1/to_call",
        ),
        (
            {
                "op": "shift",
                "train": "T1",
                "from_call": "c1",
                "from_event": "arr",
                "delta_s": -4000,
            },
            "edit.time_range",
            "/operations/1/delta_s",
        ),
        (
            {"op": "add_turnback", "id": "TB1", "inbound": "T1", "outbound": "T2"},
            "edit.duplicate_id",
            "/operations/1/id",
        ),
    ],
)
def test_operation_errors_point_into_the_batch(
    operation: dict[str, Any], code: str, pointer: str
) -> None:
    harmless = {"op": "set_times", "train": "T1", "call": "c2", "arr": 3900, "dep": 3970}
    data = with_turnback(minimal()) if operation.get("op") == "add_turnback" else minimal()
    error = rejected(data, harmless, operation)
    assert error.layer == "operation"
    assert [(i.code, i.pointer) for i in error.issues] == [(code, pointer)]


def test_structurally_invalid_results_point_into_the_document() -> None:
    error = rejected(
        minimal(), {"op": "set_times", "train": "T1", "call": "c2", "arr": None, "dep": 3960}
    )
    assert error.layer == "document"
    assert (error.issues[0].code, error.issues[0].pointer) == (
        "structure.call_times",
        "/trains/T1/path/2/arr",
    )


def test_turnback_over_a_delayed_elided_event_is_rejected() -> None:
    data = minimal()
    data["disruptions"]["D"] = {
        "kind": "delay",
        "train": "T1",
        "call": "c3",
        "event": "dep",
        "not_before": 1,
    }
    error = rejected(data, {"op": "add_turnback", "id": "TB9", "inbound": "T1", "outbound": "T2"})
    assert error.issues[0].code == "structure.delay_event"


def test_a_rejected_batch_changes_nothing() -> None:
    scenario = validate_data(minimal())
    before = document_hash(scenario)
    with pytest.raises(EditRejected):
        apply_batch(
            scenario,
            batch(
                {"op": "set_times", "train": "T1", "call": "c2", "arr": 3920, "dep": 3990},
                {"op": "set_track", "train": "T1", "call": "c2", "track": "NOPE"},
            ),
        )
    assert document_hash(scenario) == before


_IDS = st.sampled_from(["T1", "T2", "T9", "c1", "c2", "c3", "c9", "TB1", "X", "S1", "A.2", "H.1"])
_OPS = st.one_of(
    st.fixed_dictionaries(
        {
            "op": st.just("set_times"),
            "train": _IDS,
            "call": _IDS,
            "arr": st.none() | st.integers(0, 9000),
            "dep": st.none() | st.integers(0, 9000),
        }
    ),
    st.fixed_dictionaries(
        {
            "op": st.just("shift"),
            "train": _IDS,
            "from_call": _IDS,
            "from_event": st.sampled_from(["arr", "dep"]),
            "delta_s": st.integers(-7000, 7000),
        }
    ),
    st.fixed_dictionaries({"op": st.just("set_track"), "train": _IDS, "call": _IDS, "track": _IDS}),
    st.fixed_dictionaries(
        {
            "op": st.just("set_activity"),
            "train": _IDS,
            "call": _IDS,
            "activity": st.sampled_from(["passenger", "operational", "pass"]),
            "min_dwell_s": st.integers(0, 600),
        }
    ),
    st.fixed_dictionaries(
        {"op": st.just("add_turnback"), "id": _IDS, "inbound": _IDS, "outbound": _IDS}
    ),
    st.fixed_dictionaries({"op": st.just("remove_turnback"), "id": _IDS}),
    st.fixed_dictionaries({"op": st.just("remove_disruption"), "id": _IDS}),
    st.fixed_dictionaries(
        {
            "op": st.just("replace_segment"),
            "train": _IDS,
            "from_call": _IDS,
            "to_call": _IDS,
            "elements": st.lists(
                st.fixed_dictionaries(
                    {"kind": st.just("section"), "section": st.sampled_from(["S1", "S2"])}
                ),
                min_size=1,
                max_size=3,
            ),
        }
    ),
)


@settings(deadline=None, max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(_OPS, min_size=1, max_size=5), st.booleans())
def test_any_batch_either_applies_or_is_rejected_cleanly(
    ops: list[dict[str, Any]], tb: bool
) -> None:
    data = with_turnback(minimal()) if tb else minimal()
    scenario = validate_data(data)
    before = document_hash(scenario)
    issues = []
    try:
        result = apply_batch(scenario, batch(*ops))
    except EditRejected as exc:
        issues = exc.issues
    if issues:
        assert all(i.code.startswith(("edit.", "structure.", "schema.")) for i in issues)
    else:
        validate(result)  # a valid document, ready for the engine
        assert validate_data(document_data(result)) == result
    assert document_hash(scenario) == before


# --- alternatives ----------------------------------------------------------------------


def test_track_options() -> None:
    options = {o["track"]: o for o in track_options(validate_data(minimal()), "T1", "c1")}
    assert options["A.1"]["current"]
    assert options["A.1"]["suitable"]
    assert options["A.2"]["platform_ok"] is False
    assert not options["A.2"]["suitable"]
    assert options["A.2"]["connected_after"]


def test_path_options_find_the_way_round_the_triangle() -> None:
    data = triangle()
    data["trains"]["X"] = {
        "headcode": "2X01",
        "category": "passenger",
        "stock": "EMU",
        "path": [
            {
                "kind": "call",
                "id": "p",
                "track": "P.1",
                "activity": "passenger",
                "arr": 900,
                "dep": 1000,
                "min_dwell_s": 0,
            },
            {"kind": "section", "section": "PQ"},
            {
                "kind": "call",
                "id": "q",
                "track": "Q.1",
                "activity": "passenger",
                "arr": 2000,
                "dep": 2100,
                "min_dwell_s": 0,
            },
        ],
    }
    scenario = validate_data(data)
    options = path_options(scenario, "X", "p", "q")
    assert [o["via"] for o in options] == [
        ["Papa – Quebec"],
        ["Romeo – Papa", "Romeo", "Quebec – Romeo"],
    ]
    direct, detour = options
    assert direct["current"]
    assert not detour["current"]
    assert detour["fits"]
    # The pass at R.1 divides the 1000 s in proportion to minimum running times:
    # RP takes 180 + 30 (start) s and QR 180 + 20 (stop) s, so 1000 · 210/410.
    (r1,) = [e for e in detour["elements"] if e["kind"] == "call"]
    assert r1 == {
        "kind": "call",
        "id": "R.1",
        "track": "R.1",
        "activity": "pass",
        "arr": 1512,
        "dep": 1512,
        "min_dwell_s": 0,
    }
    result = apply_batch(
        scenario,
        batch(
            {
                "op": "replace_segment",
                "train": "X",
                "from_call": "p",
                "to_call": "q",
                "elements": detour["elements"],
            }
        ),
    )
    assert validate(result).result.verdict == "FEASIBLE"


def test_path_options_respect_permitted_directions() -> None:
    data = triangle()
    data["infrastructure"]["sections"]["RP"]["directions"] = "ab"  # R → P only
    data["trains"]["X"] = {
        "headcode": "2X01",
        "category": "passenger",
        "stock": "EMU",
        "path": [
            {
                "kind": "call",
                "id": "p",
                "track": "P.1",
                "activity": "passenger",
                "arr": 900,
                "dep": 1000,
                "min_dwell_s": 0,
            },
            {"kind": "section", "section": "PQ"},
            {
                "kind": "call",
                "id": "q",
                "track": "Q.1",
                "activity": "passenger",
                "arr": 2000,
                "dep": 2100,
                "min_dwell_s": 0,
            },
        ],
    }
    assert len(path_options(validate_data(data), "X", "p", "q")) == 1


def test_option_errors() -> None:
    scenario = validate_data(minimal())
    with pytest.raises(OptionError):
        track_options(scenario, "T9", "c1")
    with pytest.raises(OptionError):
        path_options(scenario, "T1", "c3", "c1")


@pytest.mark.parametrize("activity", ["pass", "passenger"])
def test_path_options_keep_passenger_stops(activity: str) -> None:
    data = triangle()
    data["trains"]["X"] = train(
        [
            call("p", "P.1", "passenger", 900, 1000),
            sec("PQ"),
            call("q", "Q.1", activity, 1300, 1300 if activity == "pass" else 1360),
            sec("QR"),
            call("r", "R.1", "passenger", 1700, 1800),
        ]
    )
    scenario = validate_data(data)
    options = path_options(scenario, "X", "p", "r")
    vias = [o["via"] for o in options]
    route_through_q = ["Papa – Quebec", "Quebec", "Quebec – Romeo"]
    if activity == "pass":
        assert vias == [["Romeo – Papa"], route_through_q]
        return
    # The direct route would drop the stop at Quebec, so it is not offered.
    assert vias == [route_through_q]
    [option] = options
    assert option["stops"] == ["q"]
    assert option["elements"][1] == {
        "kind": "call",
        "id": "q",
        "track": "Q.1",
        "activity": "passenger",
        "arr": 1300,
        "dep": 1360,
        "min_dwell_s": 0,
    }
    assert option["current"]
    assert option["available_s"] == (1300 - 1000) + (1700 - 1360)
    apply_batch(
        scenario,
        batch(
            {
                "op": "replace_segment",
                "train": "X",
                "from_call": "p",
                "to_call": "r",
                "elements": option["elements"],
            }
        ),
    )
