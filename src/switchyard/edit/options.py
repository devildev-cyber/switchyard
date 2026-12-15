"""Track and path alternatives for manual editing (docs/edits.md).

Alternatives are suggestions: each is reported with the checks that decide
whether it is suitable, and the result of using one is always validated like
any other edit.
"""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass
from typing import Any

from switchyard.engine.running_time import minimum_traversal_s
from switchyard.model.schema import CallElement, Scenario, SectionElement

ElementKey = tuple[str, str]  # (kind, id)
EndKey = tuple[str, str, str]  # (kind, id, end)

_OTHER = {"a": "b", "b": "a"}


class OptionError(Exception):
    """The train or call does not exist, or the calls are not in path order."""


@dataclass(frozen=True, slots=True)
class _Graph:
    links: dict[EndKey, list[EndKey]]

    @staticmethod
    def build(scenario: Scenario) -> _Graph:
        links: dict[EndKey, list[EndKey]] = {}
        for connection in scenario.infrastructure.connections.values():
            first, second = ((e.kind, e.id, e.end) for e in connection.ends)
            links.setdefault(first, []).append(second)
            links.setdefault(second, []).append(first)
        for targets in links.values():
            targets.sort()
        return _Graph(links)

    def end_towards(self, element: ElementKey, other: ElementKey) -> str | None:
        """The end of ``element`` at which a connection joins it to ``other``."""
        for end in ("a", "b"):
            if any(t[:2] == other for t in self.links.get((*element, end), ())):
                return end
        return None


def _key(element: CallElement | SectionElement) -> ElementKey:
    if isinstance(element, CallElement):
        return ("station_track", element.track)
    return ("section", element.section)


def _locate(scenario: Scenario, train_id: str, call_id: str) -> int:
    if train_id not in scenario.trains:
        raise OptionError(f"no train {train_id!r}")
    for index, element in enumerate(scenario.trains[train_id].path):
        if isinstance(element, CallElement) and element.id == call_id:
            return index
    raise OptionError(f"train {train_id!r} has no call {call_id!r}")


def _permitted(directions: str, movement: str) -> bool:
    return directions in (movement, "both")


def track_options(scenario: Scenario, train_id: str, call_id: str) -> list[dict[str, Any]]:
    """Every station track at the call's location, with the checks for using it."""
    index = _locate(scenario, train_id, call_id)
    train = scenario.trains[train_id]
    call = train.path[index]
    assert isinstance(call, CallElement)
    infra = scenario.infrastructure
    stock = scenario.stock_types[train.stock]
    graph = _Graph.build(scenario)
    before = _key(train.path[index - 1]) if index > 0 else None
    after = _key(train.path[index + 1]) if index < len(train.path) - 1 else None
    location = infra.station_tracks[call.track].location
    options = []
    for track_id in sorted(t for t, v in infra.station_tracks.items() if v.location == location):
        track = infra.station_tracks[track_id]
        key = ("station_track", track_id)
        entry = graph.end_towards(key, before) if before else None
        exit_ = graph.end_towards(key, after) if after else None
        movements = []
        if entry is not None:
            movements.append("ab" if entry == "a" else "ba")
        if exit_ is not None:
            movements.append("ab" if exit_ == "b" else "ba")
        stop = call.activity != "pass"
        passenger = call.activity == "passenger"
        platform_ok = (
            track.platform is not None and stock.length_m <= track.platform.length_m
            if passenger
            else None
        )
        checks = {
            "connected_before": before is None or entry is not None,
            "connected_after": after is None or exit_ is not None,
            "direction_permitted": all(_permitted(track.directions, m) for m in movements),
            "length_ok": not stop or stock.length_m <= track.usable_length_m,
            "platform_ok": platform_ok,
        }
        options.append(
            {
                "track": track_id,
                "label": track.label,
                "current": track_id == call.track,
                **checks,
                "suitable": all(v is not False for v in checks.values()),
            }
        )
    return options


def path_options(
    scenario: Scenario,
    train_id: str,
    from_call: str,
    to_call: str,
    *,
    limit: int = 8,
    max_elements: int = 15,
) -> list[dict[str, Any]]:
    """Routes between two calls of a train, shortest first.

    Each route lists the path elements to put between the two calls.

    - Every passenger stop between the two calls is kept, in order, at its
      location: the route reaches it on some station track there, and the
      call keeps its id and times. Routes that cannot are not offered.
    - Other station tracks on the way become ``pass`` calls. Their times divide
      the time between the neighbouring fixed calls in proportion to minimum
      running times (docs/rules.md §4.3).
    - Routes never reverse except at the two calls themselves when they are
      stops, and respect the permitted directions of every element.
    """
    start = _locate(scenario, train_id, from_call)
    end = _locate(scenario, train_id, to_call)
    if end <= start:
        raise OptionError(f"{to_call!r} does not follow {from_call!r}")
    train = scenario.trains[train_id]
    origin, target = train.path[start], train.path[end]
    assert isinstance(origin, CallElement)
    assert isinstance(target, CallElement)
    infra = scenario.infrastructure
    graph = _Graph.build(scenario)
    stops = [
        e
        for e in train.path[start + 1 : end]
        if isinstance(e, CallElement) and e.activity == "passenger"
    ]
    stop_places = [infra.station_tracks[e.track].location for e in stops]

    exits = ["a", "b"]
    if origin.activity == "pass" and start > 0:
        entry = graph.end_towards(_key(origin), _key(train.path[start - 1]))
        exits = [_OTHER[entry]] if entry else exits
    required_entry: str | None = None
    if target.activity == "pass" and end < len(train.path) - 1:
        onward = graph.end_towards(_key(target), _key(train.path[end + 1]))
        required_entry = _OTHER[onward] if onward else None

    def permitted(kind: str, ident: str, entry_end: str) -> bool:
        movement = "ab" if entry_end == "a" else "ba"
        resource = infra.sections[ident] if kind == "section" else infra.station_tracks[ident]
        return _permitted(resource.directions, movement)

    # A state is a route (starting with the origin), the end it leaves by, and
    # the route positions at which the kept stops have been reached so far.
    found: list[tuple[list[ElementKey], tuple[int, ...]]] = []
    queue: deque[tuple[list[ElementKey], str, tuple[int, ...]]] = deque(
        ([_key(origin)], exit_end, ()) for exit_end in exits
    )
    explored = 0
    while queue and len(found) < limit and explored < 50_000:
        route, exit_end, reached = queue.popleft()
        explored += 1
        here = route[-1]
        for kind, ident, entry_end in graph.links.get((*here, exit_end), ()):
            nxt = (kind, ident)
            if kind == "station_track" and here[0] == "station_track":
                continue  # two calls need a section between them
            if nxt == _key(target):
                if (
                    len(route) > 1
                    and len(reached) == len(stops)
                    and (required_entry is None or entry_end == required_entry)
                ):
                    found.append((route[1:], tuple(i - 1 for i in reached)))
                continue
            if nxt in route or len(route) >= max_elements or not permitted(kind, ident, entry_end):
                continue
            step = reached
            if kind == "station_track":
                place = infra.station_tracks[ident].location
                if len(reached) < len(stops) and place == stop_places[len(reached)]:
                    step = (*reached, len(route))
                elif place in stop_places[len(reached) :]:
                    continue  # a later stop's station before an earlier stop
            queue.append(([*route, nxt], _OTHER[entry_end], step))
        if len(found) >= limit:
            break

    current = [_key(e) for e in train.path[start + 1 : end]]
    used_ids = {e.id for e in train.path if isinstance(e, CallElement)}
    return [
        _route_option(
            scenario,
            train_id,
            origin,
            target,
            route,
            dict(zip(at, stops, strict=True)),
            used_ids,
            route == current,
        )
        for route, at in found
    ]


def _route_option(
    scenario: Scenario,
    train_id: str,
    origin: CallElement,
    target: CallElement,
    route: list[ElementKey],
    kept: dict[int, CallElement],
    used_ids: set[str],
    current: bool,
) -> dict[str, Any]:
    """The path elements of a route, timed between its fixed calls."""
    infra = scenario.infrastructure
    stock = scenario.stock_types[scenario.trains[train_id].stock]
    departure, arrival = origin.dep, target.arr
    assert departure is not None
    assert arrival is not None

    # Legs run between consecutive fixed calls: the origin, the kept stops and
    # the target. Positions -1 and len(route) stand for the origin and target.
    fixed = [-1, *sorted(kept), len(route)]
    elements: list[dict[str, Any]] = [{} for _ in route]
    taken = set(used_ids) - {stop.id for stop in kept.values()}
    total_minimum = total_available = 0
    fits = True
    for first, last in itertools.pairwise(fixed):
        leg = range(first + 1, last)
        leg_departure = departure if first == -1 else kept[first].dep
        leg_arrival = arrival if last == len(route) else kept[last].arr
        assert leg_departure is not None
        assert leg_arrival is not None
        starts_from_stop = first != -1 or origin.activity != "pass"
        ends_at_stop = last != len(route) or target.activity != "pass"
        sections = [i for i in leg if route[i][0] == "section"]
        weights = {
            i: minimum_traversal_s(
                infra.sections[route[i][1]],
                stock,
                starts_from_stop=starts_from_stop and i == first + 1,
                ends_at_stop=ends_at_stop and i == last - 1,
            )
            for i in sections
        }
        minimum = sum(weights.values())
        available = leg_arrival - leg_departure
        total_minimum += minimum
        total_available += available
        fits = fits and minimum <= available
        cumulative = 0
        for i in leg:
            kind, ident = route[i]
            if kind == "section":
                cumulative += weights[i]
                elements[i] = {"kind": "section", "section": ident}
                continue
            time = leg_departure + (cumulative * available // minimum if minimum else 0)
            call_id, suffix = ident, 2
            while call_id in taken:
                call_id, suffix = f"{ident}.{suffix}", suffix + 1
            taken.add(call_id)
            elements[i] = {
                "kind": "call",
                "id": call_id,
                "track": ident,
                "activity": "pass",
                "arr": time,
                "dep": time,
                "min_dwell_s": 0,
            }
    for i, stop in kept.items():
        elements[i] = {**stop.model_dump(mode="json"), "track": route[i][1]}
    return {
        "elements": elements,
        "current": current,
        "stops": [kept[i].id for i in sorted(kept)],
        "sections": sum(1 for kind, _ in route if kind == "section"),
        "minimum_running_s": total_minimum,
        "available_s": total_available,
        "fits": fits,
        "via": [
            infra.locations[infra.station_tracks[ident].location].name
            if kind == "station_track"
            else infra.sections[ident].label
            for kind, ident in route
        ],
    }
