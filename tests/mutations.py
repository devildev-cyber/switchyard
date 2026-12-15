"""Hypothesis strategies that disturb valid scenarios.

Mutations act on plain JSON data and aim to stay structurally valid while
producing every kind of operational problem: retimed and cloned trains,
moved tracks, missing connections, changed margins and directions,
disruptions, removed turnbacks and inverted times. Callers validate the
result and discard the rare structurally invalid draw.
"""

from __future__ import annotations

import copy
import functools
from collections.abc import Callable
from typing import Any

from hypothesis import assume
from hypothesis import strategies as st

from builders import minimal, shift_train, triangle_services, with_turnback
from switchyard.model import InvalidDocument, Scenario, document_data, validate_data
from switchyard.model.schema import TIME_MAX_S
from switchyard.synth.regional import generate_regional

Data = dict[str, Any]
Draw = Callable[..., Any]


@functools.cache
def _regional(seed: int) -> Data:
    return document_data(generate_regional(seed))


def base(name: str) -> Data:
    if name == "minimal":
        return minimal()
    if name == "turnback":
        return with_turnback(minimal())
    if name == "triangle":
        return triangle_services()
    return copy.deepcopy(_regional(int(name.removeprefix("regional-"))))


SMALL = ("minimal", "turnback", "triangle")
REGIONAL = ("regional-1", "regional-2")


def _clamp(t: int) -> int:
    return max(0, min(TIME_MAX_S, t))


def _calls(data: Data, tid: str) -> list[tuple[int, Data]]:
    path = data["trains"][tid]["path"]
    return [(i, e) for i, e in enumerate(path) if e["kind"] == "call"]


def _turnback_trains(data: Data) -> set[str]:
    return {t for tb in data["turnbacks"].values() for t in (tb["inbound"], tb["outbound"])}


# --- individual mutations ------------------------------------------------------


def m_shift_train(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    delta = draw(st.integers(-900, 900))
    shift_train(data, tid, delta)
    for element in data["trains"][tid]["path"]:
        for event in ("arr", "dep"):
            if element.get(event) is not None:
                element[event] = _clamp(element[event])


def m_shift_event(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    _, call = draw(st.sampled_from(_calls(data, tid)))
    events = [e for e in ("arr", "dep") if call[e] is not None]
    delta = draw(st.integers(-400, 400))
    if call["activity"] == "pass":
        call["arr"] = call["dep"] = _clamp(call["arr"] + delta)
    else:
        event = draw(st.sampled_from(events))
        call[event] = _clamp(call[event] + delta)


def m_clone_train(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    new = f"{tid}.x{len(data['trains'])}"
    clone = copy.deepcopy(data["trains"][tid])
    path = clone["path"]
    if path[0]["arr"] is None:
        path[0]["arr"] = max(0, path[0]["dep"] - 300)
    if path[-1]["dep"] is None:
        path[-1]["dep"] = path[-1]["arr"] + 300
    data["trains"][new] = clone
    shift_train(data, new, draw(st.integers(-600, 900)))
    for element in path:
        for event in ("arr", "dep"):
            if element.get(event) is not None:
                element[event] = _clamp(element[event])


def m_change_track(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    _, call = draw(st.sampled_from(_calls(data, tid)))
    tracks = data["infrastructure"]["station_tracks"]
    same_place = sorted(
        t for t, v in tracks.items() if v["location"] == tracks[call["track"]]["location"]
    )
    pool = same_place if draw(st.integers(0, 3)) else sorted(tracks)
    call["track"] = draw(st.sampled_from(pool))


def m_drop_connection(data: Data, draw: Draw) -> None:
    connections = data["infrastructure"]["connections"]
    if connections:
        del connections[draw(st.sampled_from(sorted(connections)))]


def m_margin(data: Data, draw: Draw) -> None:
    infra = data["infrastructure"]
    kind = draw(st.sampled_from(["sections", "station_tracks", "connections"]))
    rid = draw(st.sampled_from(sorted(infra[kind])))
    fields = ["approach_s", "release_s"] + (["reversal_s"] if kind == "sections" else [])
    field = draw(st.sampled_from(fields))
    infra[kind][rid][field] = min(3600, infra[kind][rid][field] + draw(st.integers(1, 240)))


def m_directions(data: Data, draw: Draw) -> None:
    infra = data["infrastructure"]
    kind = draw(st.sampled_from(["sections", "station_tracks"]))
    rid = draw(st.sampled_from(sorted(infra[kind])))
    infra[kind][rid]["directions"] = draw(st.sampled_from(["ab", "ba", "both"]))


def m_stock(data: Data, draw: Draw) -> None:
    sid = draw(st.sampled_from(sorted(data["stock_types"])))
    field = draw(
        st.sampled_from(
            ["length_m", "min_reversal_s", "min_turnaround_s", "accel_s", "max_speed_kmh"]
        )
    )
    bounds = {"length_m": (20, 700), "max_speed_kmh": (20, 200)}.get(field, (0, 1800))
    data["stock_types"][sid][field] = draw(st.integers(*bounds))


def m_min_dwell(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    _, call = draw(st.sampled_from(_calls(data, tid)))
    if call["activity"] != "pass":
        call["min_dwell_s"] = draw(st.integers(0, 1500))


def m_activity(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    calls = _calls(data, tid)[1:-1]
    if not calls:
        return
    _, call = draw(st.sampled_from(calls))
    if call["activity"] == "pass":
        call["activity"] = draw(st.sampled_from(["passenger", "operational"]))
        call["dep"] = call["arr"] + draw(st.integers(0, 300))
    else:
        call["activity"], call["dep"], call["min_dwell_s"] = "pass", call["arr"], 0


def _window(draw: Draw, around: int) -> dict[str, int]:
    start = _clamp(around + draw(st.integers(-1800, 1800)))
    return {"start": start, "end": min(TIME_MAX_S, start + draw(st.integers(1, 3600)))}


def _some_time(data: Data, draw: Draw) -> int:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    _, call = draw(st.sampled_from(_calls(data, tid)))
    return int(call["dep"] if call["dep"] is not None else call["arr"])


def m_closure(data: Data, draw: Draw) -> None:
    infra = data["infrastructure"]
    kind = draw(st.sampled_from(["section", "station_track", "zone"]))
    collection = {"section": "sections", "station_track": "station_tracks", "zone": "zones"}[kind]
    if not infra[collection]:
        return
    rid = draw(st.sampled_from(sorted(infra[collection])))
    data["disruptions"][f"C{len(data['disruptions'])}"] = {
        "kind": "closure",
        "resource": {"kind": kind, "id": rid},
        "window": _window(draw, _some_time(data, draw)),
    }


def m_restriction(data: Data, draw: Draw) -> None:
    section = draw(st.sampled_from(sorted(data["infrastructure"]["sections"])))
    data["disruptions"][f"R{len(data['disruptions'])}"] = {
        "kind": "speed_restriction",
        "section": section,
        "window": _window(draw, _some_time(data, draw)),
        "speed_kmh": draw(st.integers(10, 200)),
        "extra_s": draw(st.integers(0, 120)),
    }


def m_delay(data: Data, draw: Draw) -> None:
    tid = draw(st.sampled_from(sorted(data["trains"])))
    _, call = draw(st.sampled_from(_calls(data, tid)))
    events = [e for e in ("arr", "dep") if call[e] is not None]
    event = draw(st.sampled_from(events))
    data["disruptions"][f"D{len(data['disruptions'])}"] = {
        "kind": "delay",
        "train": tid,
        "call": call["id"],
        "event": event,
        "not_before": _clamp(call[event] + draw(st.integers(-300, 300))),
    }


def m_drop_turnback(data: Data, draw: Draw) -> None:
    """Remove a turnback, restoring the elided events as §7.4 prescribes."""
    if not data["turnbacks"]:
        return
    tb_id = draw(st.sampled_from(sorted(data["turnbacks"])))
    tb = data["turnbacks"].pop(tb_id)
    last = data["trains"][tb["inbound"]]["path"][-1]
    first = data["trains"][tb["outbound"]]["path"][0]
    last["dep"], first["arr"] = first["dep"], last["arr"]


def m_horizon(data: Data, draw: Draw) -> None:
    start = draw(st.integers(0, 30_000))
    data["horizon"] = {"start": start, "end": start + draw(st.integers(3_600, 3 * 86_400))}


def m_overtake(data: Data, draw: Draw) -> None:
    """Clone a train and squeeze one leg so the clone may overtake its source."""
    m_clone_train(data, draw)
    tid = _last_clone(data)
    calls = _calls(data, tid)
    k = draw(st.integers(0, len(calls) - 2))
    dep, arr = calls[k][1], calls[k + 1][1]
    dep["dep"] = _clamp(dep["dep"] + draw(st.integers(0, 300)))
    arr["arr"] = _clamp(arr["arr"] - draw(st.integers(0, 300)))
    if arr["activity"] == "pass":
        arr["dep"] = arr["arr"]


def _last_clone(data: Data) -> str:
    return str(next(reversed(data["trains"])))


def m_isolate_section(data: Data, draw: Draw) -> None:
    """Remove every connection at both ends of a section some train uses."""
    tid = draw(st.sampled_from(sorted(data["trains"])))
    sections = [e["section"] for e in data["trains"][tid]["path"] if e["kind"] == "section"]
    section = draw(st.sampled_from(sections))
    connections = data["infrastructure"]["connections"]
    for cid in [c for c, v in connections.items() if any(e["id"] == section for e in v["ends"])]:
        del connections[cid]


def m_bounce(data: Data, draw: Draw) -> None:
    """Add a train that runs into a section and comes back through the same end."""
    tid = draw(st.sampled_from(sorted(data["trains"])))
    path = data["trains"][tid]["path"]
    first, section = copy.deepcopy(path[0]), path[1]
    t = int(first["dep"])
    first["arr"] = max(0, t - 120)
    back = copy.deepcopy(first)
    back["id"], back["arr"], back["dep"] = "back", t + draw(st.integers(200, 900)), None
    back["dep"] = back["arr"] + 120
    data["trains"][f"{tid}.b"] = {**data["trains"][tid], "path": [first, section, back]}


def m_turnback_track(data: Data, draw: Draw) -> None:
    """Form a turnback's outbound train on another track at the same location."""
    if not data["turnbacks"]:
        return
    tb = data["turnbacks"][draw(st.sampled_from(sorted(data["turnbacks"])))]
    first = data["trains"][tb["outbound"]]["path"][0]
    tracks = data["infrastructure"]["station_tracks"]
    here = tracks[first["track"]]["location"]
    first["track"] = draw(
        st.sampled_from(sorted(t for t, v in tracks.items() if v["location"] == here))
    )


def m_tighten_turnback(data: Data, draw: Draw) -> None:
    """Let a turnback's outbound train leave soon after (or before) the arrival."""
    if not data["turnbacks"]:
        return
    tb = data["turnbacks"][draw(st.sampled_from(sorted(data["turnbacks"])))]
    arrival = data["trains"][tb["inbound"]]["path"][-1]["arr"]
    first = data["trains"][tb["outbound"]]["path"][0]
    first["dep"] = _clamp(arrival + draw(st.integers(-60, 400)))


MUTATIONS = (
    m_shift_train,
    m_shift_train,
    m_shift_event,
    m_shift_event,
    m_clone_train,
    m_change_track,
    m_drop_connection,
    m_margin,
    m_directions,
    m_stock,
    m_min_dwell,
    m_activity,
    m_closure,
    m_restriction,
    m_delay,
    m_drop_turnback,
    m_horizon,
    m_overtake,
    m_isolate_section,
    m_bounce,
    m_turnback_track,
    m_tighten_turnback,
)


@st.composite
def mutated_data(draw: Draw, bases: tuple[str, ...] = SMALL, max_mutations: int = 6) -> Data:
    data = base(draw(st.sampled_from(bases)))
    for _ in range(draw(st.integers(1, max_mutations))):
        draw(st.sampled_from(MUTATIONS))(data, draw)
    return data


@st.composite
def mutated(draw: Draw, bases: tuple[str, ...] = SMALL, max_mutations: int = 6) -> Scenario:
    data = draw(mutated_data(bases, max_mutations))
    try:
        return validate_data(data)
    except InvalidDocument:
        assume(False)
        raise  # unreachable
