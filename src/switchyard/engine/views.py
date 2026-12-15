"""Drawing geometry for the workbench views (docs/architecture.md §7.2).

The geometry comes from the compiled scenario and the validation result, so a
view never reinterprets a rule. Times are seconds and chainages metres; the
frontend only maps them to pixels.
"""

from __future__ import annotations

from typing import Any

from switchyard.engine.compile import Element, section_orientation
from switchyard.engine.result import Conflict, element_position, position_order
from switchyard.engine.validate import Report
from switchyard.model.schema import CallElement, Closure, SpeedRestriction


class UnknownView(LookupError):
    """A view was asked for an object the scenario does not contain."""

    def __init__(self, kind: str, ident: str) -> None:
        super().__init__(f"unknown {kind} {ident!r}")
        self.kind = kind
        self.ident = ident


def time_distance(report: Report, corridor_id: str) -> dict[str, Any]:
    """Train lines, blocking times, disruptions and conflicts along one corridor.

    - ``trains[].runs`` are polylines of ``[time, chainage]`` points. A run
      breaks where the train leaves the corridor or a section's direction of
      travel is unknown.
    - ``trains[].calls`` are the train's calls at corridor locations, with the
      stored times (which edits change) and the derived ``t_in``/``t_out``.
    - ``blocks`` are blocking-time rectangles of section and station-track
      visits whose locations lie on the corridor.
    - ``disruptions`` are the closures and speed restrictions on the corridor.
    - ``conflicts`` are the conflicts on corridor resources, with the window in
      which the two occupations, with the required gap, overlap.
    """
    scenario = report.compiled.scenario
    infra = scenario.infrastructure
    corridor = infra.corridors.get(corridor_id)
    if corridor is None:
        raise UnknownView("corridor", corridor_id)
    chainage = {p.location: p.chainage_m for p in corridor.points}

    def span(kind: str, ident: str) -> tuple[int, int] | None:
        """The chainage range a resource covers, if it lies on the corridor."""
        if kind == "section":
            section = infra.sections[ident]
            if section.a in chainage and section.b in chainage:
                low, high = sorted((chainage[section.a], chainage[section.b]))
                return low, high
            return None
        location = (
            infra.station_tracks[ident].location
            if kind == "station_track"
            else infra.zones[ident].location
        )
        if location in chainage:
            return chainage[location], chainage[location]
        return None

    trains = []
    for train_id, compiled in sorted(report.compiled.trains.items()):
        runs: list[list[list[int]]] = []
        current: list[list[int]] = []
        for element, ends in zip(
            compiled.elements, _locations(report, compiled.elements), strict=True
        ):
            if ends is None or ends[0] not in chainage or ends[1] not in chainage:
                if len(current) > 1:
                    runs.append(current)
                current = []
                continue
            for point in ([element.t_in, chainage[ends[0]]], [element.t_out, chainage[ends[1]]]):
                if not current or current[-1] != point:
                    current.append(point)
        if len(current) > 1:
            runs.append(current)
        train = scenario.trains[train_id]
        calls = []
        for element, stored in zip(compiled.elements, train.path, strict=True):
            if not isinstance(stored, CallElement):
                continue
            place = infra.station_tracks[stored.track].location
            if place in chainage:
                calls.append(
                    {
                        "call": stored.id,
                        "position": element_position(element.index),
                        "activity": stored.activity,
                        "track": stored.track,
                        "location": place,
                        "chainage": chainage[place],
                        "arr": stored.arr,
                        "dep": stored.dep,
                        "t_in": element.t_in,
                        "t_out": element.t_out,
                    }
                )
        if runs or calls:
            trains.append(
                {
                    "train": train_id,
                    "headcode": train.headcode,
                    "category": train.category,
                    "runs": runs,
                    "calls": calls,
                }
            )

    shared = report.shared_occupations()
    blocks: list[dict[str, Any]] = []
    for visit in report.compiled.visits:
        if visit.resource_kind == "zone":
            continue
        covered = span(visit.resource_kind, visit.resource_id)
        if covered is None:
            continue
        blocks.append(
            {
                "train": visit.id.train,
                "position": visit.id.position,
                "services": _services(shared, visit.id.train, visit.id.position),
                "resource": {"kind": visit.resource_kind, "id": visit.resource_id},
                "core": [visit.t_in, visit.t_out],
                "blocking": [visit.start, visit.end],
                "chainage": list(covered),
            }
        )
    blocks.sort(key=lambda b: (b["blocking"][0], b["train"], position_order(b["position"])))

    disruptions = []
    for disruption_id, disruption in sorted(scenario.disruptions.items()):
        if isinstance(disruption, Closure):
            ref = disruption.resource
            covered = span(ref.kind, ref.id)
            resource = {"kind": ref.kind, "id": ref.id}
        elif isinstance(disruption, SpeedRestriction):
            covered = span("section", disruption.section)
            resource = {"kind": "section", "id": disruption.section}
        else:
            continue
        if covered is not None:
            disruptions.append(
                {
                    "id": disruption_id,
                    "kind": disruption.kind,
                    "resource": resource,
                    "window": [disruption.window.start, disruption.window.end],
                    "chainage": list(covered),
                }
            )

    conflicts = []
    for conflict in report.result.conflicts:
        covered = span(conflict.resource_kind, conflict.resource_id)
        if covered is not None:
            conflicts.append({**_conflict_mark(conflict), "chainage": list(covered)})

    return {
        "document_hash": report.document_hash,
        "corridor": {
            "id": corridor_id,
            "name": corridor.name,
            "points": [
                {
                    "location": p.location,
                    "name": infra.locations[p.location].name,
                    "chainage_m": p.chainage_m,
                }
                for p in corridor.points
            ],
        },
        "horizon": [scenario.horizon.start, scenario.horizon.end],
        "trains": trains,
        "blocks": blocks,
        "disruptions": disruptions,
        "conflicts": conflicts,
    }


def occupation(
    report: Report, *, kind: str | None = None, location: str | None = None
) -> dict[str, Any]:
    """Occupation bars per resource, with the core occupation and its margins.

    Rows are the resources of the requested kind and location that the
    scenario defines, in id order, including idle ones. Each bar is one visit:
    ``core`` is ``[t_in, t_out)`` and ``blocking`` adds the approach and
    release margins. A merged turnback occupation lists both services.
    """
    scenario = report.compiled.scenario
    infra = scenario.infrastructure
    if location is not None and location not in infra.locations:
        raise UnknownView("location", location)

    rows: list[dict[str, Any]] = []
    if kind in (None, "station_track"):
        for ident, track in sorted(infra.station_tracks.items()):
            if location in (None, track.location):
                rows.append(_row("station_track", ident, track.label, track.location))
    if kind in (None, "section"):
        for ident, section in sorted(infra.sections.items()):
            if location in (None, section.a, section.b):
                rows.append(_row("section", ident, section.label, None))
    if kind in (None, "zone"):
        for ident, zone in sorted(infra.zones.items()):
            if location in (None, zone.location):
                rows.append(_row("zone", ident, zone.label, zone.location))
    index = {(row["kind"], row["id"]): row for row in rows}

    shared = report.shared_occupations()
    for visit in report.compiled.visits:
        row = index.get((visit.resource_kind, visit.resource_id))
        if row is not None:
            element = (
                None
                if visit.id.position.endswith(":c")
                else scenario.trains[visit.id.train].path[int(visit.id.position)]
            )
            row["bars"].append(
                {
                    "train": visit.id.train,
                    "position": visit.id.position,
                    "call": element.id if isinstance(element, CallElement) else None,
                    "occurrence": visit.occurrence,
                    "services": _services(shared, visit.id.train, visit.id.position),
                    "core": [visit.t_in, visit.t_out],
                    "blocking": [visit.start, visit.end],
                }
            )
    for conflict in report.result.conflicts:
        row = index.get((conflict.resource_kind, conflict.resource_id))
        if row is not None:
            row["conflicts"].append(_conflict_mark(conflict))
    for row in rows:
        row["bars"].sort(
            key=lambda b: (b["blocking"][0], b["train"], position_order(b["position"]))
        )

    return {
        "document_hash": report.document_hash,
        "horizon": [scenario.horizon.start, scenario.horizon.end],
        "rows": rows,
    }


def _row(kind: str, ident: str, label: str, location: str | None) -> dict[str, Any]:
    return {
        "kind": kind,
        "id": ident,
        "label": label,
        "location": location,
        "bars": [],
        "conflicts": [],
    }


def _conflict_mark(conflict: Conflict) -> dict[str, Any]:
    """A conflict's key and the window in which the required gap is violated."""
    start = conflict.second_interval[0]
    return {
        "key": conflict.key,
        "kind": conflict.kind,
        "resource": {"kind": conflict.resource_kind, "id": conflict.resource_id},
        "trains": sorted({conflict.first.train, conflict.second.train}),
        "window": [start, start + conflict.deficit_s],
    }


def _services(shared: dict[tuple[str, str], str], train: str, position: str) -> list[str]:
    continuation = shared.get((train, position))
    return [train] if continuation is None else [train, continuation]


def _locations(report: Report, elements: tuple[Element, ...]) -> list[tuple[str, str] | None]:
    """The locations at which each element is entered and left.

    A section's direction comes from its traversal ends (rules §4.4); where
    they are unknown, from the location of the neighbouring element.
    """
    infra = report.compiled.scenario.infrastructure
    result: list[tuple[str, str] | None] = []
    for element in elements:
        if element.kind == "call":
            place = infra.station_tracks[element.ref].location
            result.append((place, place))
            continue
        section = infra.sections[element.ref]
        orientation = section_orientation(element.entry, element.exit)
        if orientation is None:
            before = result[-1] if result else None
            if before is not None and before[1] in (section.a, section.b):
                orientation = "ab" if before[1] == section.a else "ba"
        if orientation == "ab":
            result.append((section.a, section.b))
        elif orientation == "ba":
            result.append((section.b, section.a))
        else:
            result.append(None)
    return result


__all__ = ["UnknownView", "occupation", "time_distance"]
