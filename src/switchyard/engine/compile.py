"""Compilation of a scenario into derived times and visits (docs/rules.md §4, §5, §7).

The compiled form is private to the engine. It is derived from an immutable
``Scenario`` and never written back.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from switchyard.engine.result import (
    ResourceKind,
    VisitId,
    element_position,
    passage_position,
    position_order,
)
from switchyard.engine.running_time import minimum_traversal_s
from switchyard.engine.timing import proportional_boundaries
from switchyard.model.schema import (
    CallElement,
    Scenario,
    SectionElement,
    SpeedRestriction,
    StockType,
    Turnback,
)

End = Literal["a", "b"]
# "invalid" marks a contradictory section traversal (§4.4); None an unknown one.
Orientation = Literal["ab", "ba", "invalid"] | None
ElementKey = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Passage:
    """A connection passed between elements ``index`` and ``index + 1``."""

    connection: str
    zones: tuple[str, ...]
    approach_s: int
    release_s: int


@dataclass(frozen=True, slots=True)
class Element:
    """One path element with its derived times and traversal ends."""

    index: int
    kind: Literal["call", "section"]
    ref: str  # station track id or section id
    t_in: int
    t_out: int
    entry: End | None
    exit: End | None


@dataclass(frozen=True, slots=True)
class Leg:
    """The sections between two consecutive calls (§4.2, §4.3)."""

    dep_index: int
    arr_index: int
    departure: int
    arrival: int
    weights: tuple[int, ...]

    @property
    def minimum_s(self) -> int:
        return sum(self.weights)


@dataclass(frozen=True, slots=True)
class CompiledTrain:
    id: str
    stock: StockType
    elements: tuple[Element, ...]
    passages: tuple[Passage | None, ...]  # passages[i] joins elements i and i + 1
    legs: tuple[Leg, ...]
    inbound_turnback: tuple[str, Turnback] | None  # turnback this train feeds
    outbound_turnback: tuple[str, Turnback] | None  # turnback this train is formed by


@dataclass(frozen=True, slots=True)
class Visit:
    """One claim of one movement on one resource (§5)."""

    resource_kind: ResourceKind
    resource_id: str
    id: VisitId
    t_in: int
    t_out: int
    start: int
    end: int
    orientation: Orientation
    chain: int
    # §6.6: this is the train's n-th visit to the resource, in position order.
    occurrence: int = 0
    # The outbound train of a merged turnback visit (§7.2), which shares it.
    continuation: str | None = None


@dataclass(frozen=True, slots=True)
class Compiled:
    scenario: Scenario
    trains: Mapping[str, CompiledTrain]
    visits: tuple[Visit, ...]


def section_orientation(entry: End | None, exit_: End | None) -> Orientation:
    """§4.4: orientation of a section traversal from its entry and exit ends."""
    if entry is not None and exit_ is not None:
        if entry == exit_:
            return "invalid"
        return "ab" if entry == "a" else "ba"
    if entry is not None:
        return "ab" if entry == "a" else "ba"
    if exit_ is not None:
        return "ab" if exit_ == "b" else "ba"
    return None


def stop_reverses(entry: End | None, exit_: End | None) -> bool:
    """§4.4: whether an intermediate stop reverses; an unknown end counts as reversing."""
    if entry is not None and exit_ is not None:
        return entry == exit_
    return True


def compile_scenario(scenario: Scenario) -> Compiled:
    connections = _connection_index(scenario)
    restrictions = _restrictions_by_section(scenario)
    inbound = {tb.inbound: (tid, tb) for tid, tb in scenario.turnbacks.items()}
    outbound = {tb.outbound: (tid, tb) for tid, tb in scenario.turnbacks.items()}
    chains = _chains(scenario)

    trains: dict[str, CompiledTrain] = {}
    for train_id, train in scenario.trains.items():
        stock = scenario.stock_types[train.stock]
        path = train.path
        keys = [_element_key(e) for e in path]
        joins = [connections.get(frozenset(pair)) for pair in itertools.pairwise(keys)]

        passages: list[Passage | None] = []
        for join in joins:
            if join is None:
                passages.append(None)
                continue
            cid = join[0]
            conn = scenario.infrastructure.connections[cid]
            passages.append(Passage(cid, conn.zones, conn.approach_s, conn.release_s))

        times = _call_times(scenario, train_id, inbound.get(train_id), outbound.get(train_id))
        legs = _legs(scenario, train_id, stock, restrictions)
        section_times: dict[int, tuple[int, int]] = {}
        for leg in legs:
            bounds = proportional_boundaries(leg.departure, leg.arrival, leg.weights)
            for k in range(len(leg.weights)):
                section_times[leg.dep_index + 1 + k] = (bounds[k], bounds[k + 1])

        elements: list[Element] = []
        for i, element in enumerate(path):
            before = joins[i - 1] if i > 0 else None
            after = joins[i] if i < len(path) - 1 else None
            entry = before[1][keys[i]] if before is not None else None
            exit_ = after[1][keys[i]] if after is not None else None
            if isinstance(element, CallElement):
                t_in, t_out = times[i]
                elements.append(Element(i, "call", element.track, t_in, t_out, entry, exit_))
            else:
                t_in, t_out = section_times[i]
                elements.append(Element(i, "section", element.section, t_in, t_out, entry, exit_))

        trains[train_id] = CompiledTrain(
            id=train_id,
            stock=stock,
            elements=tuple(elements),
            passages=tuple(passages),
            legs=tuple(legs),
            inbound_turnback=inbound.get(train_id),
            outbound_turnback=outbound.get(train_id),
        )

    visits = _visits(scenario, trains, chains)
    return Compiled(scenario=scenario, trains=trains, visits=tuple(visits))


# --- helpers -----------------------------------------------------------------


def _element_key(element: CallElement | SectionElement) -> ElementKey:
    if isinstance(element, CallElement):
        return ("station_track", element.track)
    return ("section", element.section)


def _connection_index(
    scenario: Scenario,
) -> dict[frozenset[ElementKey], tuple[str, dict[ElementKey, End]]]:
    """Connections keyed by the pair of elements they join, with each element's end."""
    index: dict[frozenset[ElementKey], tuple[str, dict[ElementKey, End]]] = {}
    for cid, conn in scenario.infrastructure.connections.items():
        ends: dict[ElementKey, End] = {(e.kind, e.id): e.end for e in conn.ends}
        index[frozenset(ends)] = (cid, ends)
    return index


def _restrictions_by_section(scenario: Scenario) -> dict[str, list[SpeedRestriction]]:
    out: dict[str, list[SpeedRestriction]] = {}
    for disruption in scenario.disruptions.values():
        if isinstance(disruption, SpeedRestriction):
            out.setdefault(disruption.section, []).append(disruption)
    return out


def _chains(scenario: Scenario) -> dict[str, int]:
    """Turnback chain number of every train (trains joined by turnbacks share one)."""
    parent = {tid: tid for tid in scenario.trains}

    def find(tid: str) -> str:
        while parent[tid] != tid:
            parent[tid] = parent[parent[tid]]
            tid = parent[tid]
        return tid

    for tb in scenario.turnbacks.values():
        a, b = find(tb.inbound), find(tb.outbound)
        if a != b:
            parent[max(a, b)] = min(a, b)
    roots = sorted({find(tid) for tid in parent})
    number = {root: n for n, root in enumerate(roots)}
    return {tid: number[find(tid)] for tid in parent}


def _call_times(
    scenario: Scenario,
    train_id: str,
    inbound: tuple[str, Turnback] | None,
    outbound: tuple[str, Turnback] | None,
) -> dict[int, tuple[int, int]]:
    """Effective (arr, dep) of every call (§4.1, §7.2)."""
    calls = scenario.trains[train_id].calls()
    out: dict[int, tuple[int, int]] = {}
    for n, (i, call) in enumerate(calls):
        arr, dep = call.arr, call.dep
        if n == 0 and outbound is not None:
            arr = scenario.trains[outbound[1].inbound].calls()[-1][1].arr
        if n == len(calls) - 1 and inbound is not None:
            dep = scenario.trains[inbound[1].outbound].calls()[0][1].dep
        assert arr is not None, "guaranteed by structure.call_times"
        assert dep is not None, "guaranteed by structure.call_times"
        out[i] = (arr, dep)
    return out


def _leg_span(departure: int, arrival: int) -> tuple[int, int]:
    """§8.2: the span of a leg for restriction applicability."""
    if arrival > departure:
        return (departure, arrival)
    return (arrival, max(departure, arrival + 1))


def _legs(
    scenario: Scenario,
    train_id: str,
    stock: StockType,
    restrictions: Mapping[str, list[SpeedRestriction]],
) -> list[Leg]:
    path = scenario.trains[train_id].path
    calls = scenario.trains[train_id].calls()
    sections = scenario.infrastructure.sections
    legs: list[Leg] = []
    for (i, dep_call), (j, arr_call) in itertools.pairwise(calls):
        departure, arrival = dep_call.dep, arr_call.arr
        assert departure is not None, "guaranteed by structure.call_times"
        assert arrival is not None, "guaranteed by structure.call_times"
        span_start, span_end = _leg_span(departure, arrival)
        weights: list[int] = []
        for k in range(i + 1, j):
            element = path[k]
            assert isinstance(element, SectionElement)
            applying = [
                r
                for r in restrictions.get(element.section, ())
                if r.window.start < span_end and span_start < r.window.end
            ]
            weights.append(
                minimum_traversal_s(
                    sections[element.section],
                    stock,
                    starts_from_stop=k == i + 1 and dep_call.activity != "pass",
                    ends_at_stop=k == j - 1 and arr_call.activity != "pass",
                    restriction_speeds_kmh=[r.speed_kmh for r in applying],
                    restriction_extra_s=sum(r.extra_s for r in applying),
                )
            )
        legs.append(Leg(i, j, departure, arrival, tuple(weights)))
    return legs


def _visits(
    scenario: Scenario, trains: Mapping[str, CompiledTrain], chains: Mapping[str, int]
) -> list[Visit]:
    visits: list[Visit] = []
    for train in trains.values():
        own = _train_visits(scenario, trains, train, chains[train.id])
        own.sort(key=lambda v: position_order(v.id.position))
        seen: dict[tuple[str, str], int] = {}
        for visit in own:
            resource = (visit.resource_kind, visit.resource_id)
            seen[resource] = seen.get(resource, 0) + 1
            visits.append(replace(visit, occurrence=seen[resource]))
    return visits


def _train_visits(
    scenario: Scenario, trains: Mapping[str, CompiledTrain], train: CompiledTrain, chain: int
) -> list[Visit]:
    infra = scenario.infrastructure
    visits: list[Visit] = []
    merged_first = False
    continuation = None
    if train.inbound_turnback is not None:
        outbound = trains[train.inbound_turnback[1].outbound]
        if outbound.elements[0].ref == train.elements[-1].ref:
            continuation = outbound.id
    if train.outbound_turnback is not None:
        inbound = trains[train.outbound_turnback[1].inbound]
        merged_first = inbound.elements[-1].ref == train.elements[0].ref
    for element in train.elements:
        low, high = min(element.t_in, element.t_out), max(element.t_in, element.t_out)
        if element.kind == "section":
            section = infra.sections[element.ref]
            visits.append(
                Visit(
                    "section",
                    element.ref,
                    VisitId(train.id, element_position(element.index)),
                    element.t_in,
                    element.t_out,
                    low - section.approach_s,
                    high + section.release_s,
                    section_orientation(element.entry, element.exit),
                    chain,
                )
            )
        elif not (element.index == 0 and merged_first):
            # The first call of a same-track turnback is merged into the
            # inbound train's last call, which already spans both (§7.2).
            track = infra.station_tracks[element.ref]
            visits.append(
                Visit(
                    "station_track",
                    element.ref,
                    VisitId(train.id, element_position(element.index)),
                    element.t_in,
                    element.t_out,
                    low - track.approach_s,
                    high + track.release_s,
                    None,
                    chain,
                    continuation=continuation if element.index == len(train.elements) - 1 else None,
                )
            )
    for i, passage in enumerate(train.passages):
        if passage is None:
            continue
        t = train.elements[i].t_out
        for zone in passage.zones:
            visits.append(
                Visit(
                    "zone",
                    zone,
                    VisitId(train.id, passage_position(i)),
                    t,
                    t,
                    t - passage.approach_s,
                    t + passage.release_s,
                    None,
                    chain,
                )
            )
    return visits
