"""Structural invariants of a schema-valid scenario (docs/rules.md §2.4, §2.5).

A violation here means the document is rejected as a whole. Operational
problems (conflicts, timing, broken paths) are not checked here.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from itertools import pairwise

from switchyard.model.issues import Issue, json_pointer, sorted_issues
from switchyard.model.schema import (
    HORIZON_MAX_SPAN_S,
    CallElement,
    Closure,
    Connection,
    Delay,
    ElementEnd,
    Scenario,
    SectionElement,
    SpeedRestriction,
    Window,
)

_INFRA = ("infrastructure",)
_NO_TRACKS_AT = frozenset({"junction", "block_post"})


def check_structure(doc: Scenario) -> tuple[Issue, ...]:
    """Return every structural issue of ``doc``, sorted; empty when valid."""
    return sorted_issues(_Checker(doc).run())


class _Checker:
    def __init__(self, doc: Scenario) -> None:
        self.doc = doc
        self.infra = doc.infrastructure

    def run(self) -> Iterator[Issue]:
        yield from self._horizon()
        yield from self._station_tracks()
        yield from self._sections()
        yield from self._zones()
        yield from self._connections()
        yield from self._zone_locality()
        yield from self._corridors()
        yield from self._trains()
        yield from self._turnbacks()
        yield from self._disruptions()

    # --- helpers -------------------------------------------------------------

    def _unknown(self, kind: str, ident: str, *pointer: str | int) -> Issue:
        return Issue(
            "structure.unknown_reference", json_pointer(*pointer), f"unknown {kind} {ident!r}"
        )

    def _element_exists(self, end: ElementEnd) -> bool:
        if end.kind == "section":
            return end.id in self.infra.sections
        return end.id in self.infra.station_tracks

    def _end_location(self, end: ElementEnd) -> str:
        if end.kind == "station_track":
            return self.infra.station_tracks[end.id].location
        section = self.infra.sections[end.id]
        return section.a if end.end == "a" else section.b

    def _margins(self, approach_s: int, release_s: int, *pointer: str | int) -> Iterator[Issue]:
        if approach_s + release_s < 1:
            yield Issue(
                "structure.margins",
                json_pointer(*pointer),
                "approach_s + release_s must be at least 1",
            )

    def _window(self, window: Window, *pointer: str | int) -> Iterator[Issue]:
        if window.start >= window.end:
            yield Issue("structure.window", json_pointer(*pointer), "window start must precede end")

    # --- horizon and infrastructure --------------------------------------------

    def _horizon(self) -> Iterator[Issue]:
        h = self.doc.horizon
        if h.start >= h.end:
            yield Issue("structure.horizon", "/horizon", "horizon start must precede end")
        elif h.end - h.start > HORIZON_MAX_SPAN_S:
            yield Issue("structure.horizon", "/horizon", "horizon must not exceed 72 hours")

    def _station_tracks(self) -> Iterator[Issue]:
        for tid, track in self.infra.station_tracks.items():
            base = (*_INFRA, "station_tracks", tid)
            location = self.infra.locations.get(track.location)
            if location is None:
                yield self._unknown("location", track.location, *base, "location")
            elif location.kind in _NO_TRACKS_AT:
                yield Issue(
                    "structure.track_location_kind",
                    json_pointer(*base, "location"),
                    f"a {location.kind} location cannot have station tracks",
                )
            yield from self._margins(track.approach_s, track.release_s, *base)

    def _sections(self) -> Iterator[Issue]:
        for sid, section in self.infra.sections.items():
            base = (*_INFRA, "sections", sid)
            for field in ("a", "b"):
                ident = getattr(section, field)
                if ident not in self.infra.locations:
                    yield self._unknown("location", ident, *base, field)
            if section.a == section.b:
                yield Issue(
                    "structure.section_endpoints",
                    json_pointer(*base),
                    "section ends must be at different locations",
                )
            yield from self._margins(section.approach_s, section.release_s, *base)

    def _zones(self) -> Iterator[Issue]:
        for zid, zone in self.infra.zones.items():
            if zone.location not in self.infra.locations:
                yield self._unknown("location", zone.location, *_INFRA, "zones", zid, "location")

    def _connections(self) -> Iterator[Issue]:
        seen_pairs: dict[frozenset[tuple[str, str]], str] = {}
        for cid in sorted(self.infra.connections):
            conn = self.infra.connections[cid]
            base = (*_INFRA, "connections", cid)
            location_ok = conn.location in self.infra.locations
            if not location_ok:
                yield self._unknown("location", conn.location, *base, "location")
            yield from self._margins(conn.approach_s, conn.release_s, *base)
            yield from self._connection_ends(cid, conn, location_ok)
            yield from self._connection_zones(conn, location_ok, base)

            pair = frozenset((e.kind, e.id) for e in conn.ends)
            if len(pair) == 2:
                if pair in seen_pairs:
                    yield Issue(
                        "structure.connection_duplicate",
                        json_pointer(*base),
                        f"elements already joined by connection {seen_pairs[pair]!r}",
                    )
                else:
                    seen_pairs[pair] = cid

    def _connection_ends(self, cid: str, conn: Connection, location_ok: bool) -> Iterator[Issue]:
        base = (*_INFRA, "connections", cid)
        first, second = conn.ends
        if not first.sort_key() < second.sort_key():
            yield Issue(
                "structure.unsorted_set",
                json_pointer(*base, "ends"),
                "ends must be strictly ascending by (kind, id, end)",
            )
        if (first.kind, first.id) == (second.kind, second.id):
            yield Issue(
                "structure.connection_self",
                json_pointer(*base, "ends"),
                "a connection must join two different elements",
            )
        for i, end in enumerate(conn.ends):
            if not self._element_exists(end):
                yield self._unknown(end.kind, end.id, *base, "ends", i, "id")
                continue
            if not location_ok:
                continue
            actual = self._end_location(end)
            if actual != conn.location:
                yield Issue(
                    "structure.connection_location",
                    json_pointer(*base, "ends", i),
                    f"end {end.end} of {end.kind} {end.id!r} lies at {actual!r}, "
                    f"not at {conn.location!r}",
                )

    def _connection_zones(
        self, conn: Connection, location_ok: bool, base: tuple[str, ...]
    ) -> Iterator[Issue]:
        if any(a >= b for a, b in pairwise(conn.zones)):
            yield Issue(
                "structure.unsorted_set",
                json_pointer(*base, "zones"),
                "zones must be strictly ascending",
            )
        for i, zid in enumerate(conn.zones):
            zone = self.infra.zones.get(zid)
            if zone is None:
                yield self._unknown("zone", zid, *base, "zones", i)
            elif location_ok and zone.location != conn.location:
                yield Issue(
                    "structure.zone_location",
                    json_pointer(*base, "zones", i),
                    f"zone {zid!r} lies at {zone.location!r}, not at {conn.location!r}",
                )

    def _zone_locality(self) -> Iterator[Issue]:
        claimed: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(
            lambda: {"a": set(), "b": set()}
        )
        for conn in self.infra.connections.values():
            for end in conn.ends:
                claimed[(end.kind, end.id)][end.end].update(conn.zones)
        for (kind, ident), by_end in sorted(claimed.items()):
            shared = by_end["a"] & by_end["b"]
            if shared:
                collection = "sections" if kind == "section" else "station_tracks"
                yield Issue(
                    "structure.zone_spans_element",
                    json_pointer(*_INFRA, collection, ident),
                    f"zones claimed at both ends of {kind} {ident!r}: {sorted(shared)}",
                )

    def _corridors(self) -> Iterator[Issue]:
        for cid, corridor in self.infra.corridors.items():
            base = (*_INFRA, "corridors", cid)
            if len(corridor.points) < 2:
                yield Issue(
                    "structure.corridor", json_pointer(*base, "points"), "at least two points"
                )
            seen: set[str] = set()
            for i, point in enumerate(corridor.points):
                if point.location not in self.infra.locations:
                    yield self._unknown("location", point.location, *base, "points", i, "location")
                if point.location in seen:
                    yield Issue(
                        "structure.corridor",
                        json_pointer(*base, "points", i, "location"),
                        f"location {point.location!r} appears twice",
                    )
                seen.add(point.location)
                if i > 0 and point.chainage_m <= corridor.points[i - 1].chainage_m:
                    yield Issue(
                        "structure.corridor",
                        json_pointer(*base, "points", i, "chainage_m"),
                        "chainages must strictly increase",
                    )

    # --- trains ----------------------------------------------------------------

    def _turnback_roles(self) -> tuple[set[str], set[str]]:
        inbound = {t.inbound for t in self.doc.turnbacks.values()}
        outbound = {t.outbound for t in self.doc.turnbacks.values()}
        return inbound, outbound

    def _trains(self) -> Iterator[Issue]:
        inbound, outbound = self._turnback_roles()
        for tid, train in self.doc.trains.items():
            base = ("trains", tid)
            if train.stock not in self.doc.stock_types:
                yield self._unknown("stock type", train.stock, *base, "stock")
            yield from self._path_references(tid)
            shape_issues = list(self._path_shape(tid))
            yield from shape_issues
            yield from self._call_ids(tid)
            if not shape_issues:
                yield from self._call_times(tid, tid in inbound, tid in outbound)

    def _path_references(self, tid: str) -> Iterator[Issue]:
        for i, element in enumerate(self.doc.trains[tid].path):
            if isinstance(element, CallElement):
                if element.track not in self.infra.station_tracks:
                    yield self._unknown(
                        "station track", element.track, "trains", tid, "path", i, "track"
                    )
            elif element.section not in self.infra.sections:
                yield self._unknown("section", element.section, "trains", tid, "path", i, "section")

    def _path_shape(self, tid: str) -> Iterator[Issue]:
        path = self.doc.trains[tid].path
        pointer = json_pointer("trains", tid, "path")
        if len(path) < 3 or not isinstance(path[0], CallElement):
            yield Issue("structure.path_shape", pointer, "a path must start with a call")
        if len(path) < 3 or not isinstance(path[-1], CallElement):
            yield Issue("structure.path_shape", pointer, "a path must end with a call")
        if len(path) < 3:
            return
        for i in range(1, len(path)):
            prev, cur = path[i - 1], path[i]
            if isinstance(prev, CallElement) and isinstance(cur, CallElement):
                yield Issue(
                    "structure.path_shape",
                    json_pointer("trains", tid, "path", i),
                    "consecutive calls need at least one section between them",
                )
            elif (
                isinstance(prev, SectionElement)
                and isinstance(cur, SectionElement)
                and prev.section == cur.section
            ):
                yield Issue(
                    "structure.path_shape",
                    json_pointer("trains", tid, "path", i),
                    f"section {cur.section!r} repeated in immediate succession",
                )

    def _call_ids(self, tid: str) -> Iterator[Issue]:
        seen: set[str] = set()
        for i, call in self.doc.trains[tid].calls():
            if call.id in seen:
                yield Issue(
                    "structure.call_id_duplicate",
                    json_pointer("trains", tid, "path", i, "id"),
                    f"call id {call.id!r} is not unique in its train",
                )
            seen.add(call.id)

    def _call_times(self, tid: str, is_inbound: bool, is_outbound: bool) -> Iterator[Issue]:
        calls = self.doc.trains[tid].calls()
        last_index = len(calls) - 1
        for n, (i, call) in enumerate(calls):
            base = ("trains", tid, "path", i)
            first, last = n == 0, n == last_index
            if (first or last) and call.activity == "pass":
                yield Issue(
                    "structure.call_activity",
                    json_pointer(*base, "activity"),
                    "the first and last calls must not be passes",
                )
            arr_required = not (first and is_outbound)
            dep_required = not (last and is_inbound)
            yield from self._presence(call.arr, arr_required, "arr", first, base)
            yield from self._presence(call.dep, dep_required, "dep", first, base)
            if call.activity == "pass":
                if call.arr is not None and call.dep is not None and call.arr != call.dep:
                    yield Issue(
                        "structure.call_times",
                        json_pointer(*base),
                        "a pass must have arr equal to dep",
                    )
                if call.min_dwell_s != 0:
                    yield Issue(
                        "structure.call_times",
                        json_pointer(*base, "min_dwell_s"),
                        "a pass must have min_dwell_s 0",
                    )

    @staticmethod
    def _presence(
        value: int | None,
        required: bool,
        field: str,
        first: bool,
        base: tuple[str | int, ...],
    ) -> Iterator[Issue]:
        pointer = json_pointer(*base, field)
        if required and value is None:
            yield Issue("structure.call_times", pointer, f"{field} is required here")
        elif not required and value is not None:
            role = "outbound" if first else "inbound"
            where = "first" if first else "last"
            yield Issue(
                "structure.call_times",
                pointer,
                f"{field} must be null at the {where} call of a turnback's {role} train",
            )

    # --- turnbacks ---------------------------------------------------------------

    def _turnbacks(self) -> Iterator[Issue]:
        inbound_seen: dict[str, str] = {}
        outbound_seen: dict[str, str] = {}
        edges: dict[str, tuple[str, str]] = {}
        for bid in sorted(self.doc.turnbacks):
            turnback = self.doc.turnbacks[bid]
            base = ("turnbacks", bid)
            known = True
            for field in ("inbound", "outbound"):
                ident = getattr(turnback, field)
                if ident not in self.doc.trains:
                    yield self._unknown("train", ident, *base, field)
                    known = False
            if turnback.inbound == turnback.outbound:
                yield Issue(
                    "structure.turnback_endpoints",
                    json_pointer(*base),
                    "inbound and outbound trains must differ",
                )
                continue
            for role, seen, ident in (
                ("inbound", inbound_seen, turnback.inbound),
                ("outbound", outbound_seen, turnback.outbound),
            ):
                if ident in seen:
                    yield Issue(
                        "structure.turnback_endpoints",
                        json_pointer(*base, role),
                        f"train {ident!r} is already the {role} train of turnback {seen[ident]!r}",
                    )
                else:
                    seen[ident] = bid
            if known:
                edges.setdefault(turnback.inbound, (turnback.outbound, bid))
                inbound_train = self.doc.trains[turnback.inbound]
                outbound_train = self.doc.trains[turnback.outbound]
                if inbound_train.stock != outbound_train.stock:
                    yield Issue(
                        "structure.turnback_stock",
                        json_pointer(*base),
                        f"stock types differ: {inbound_train.stock!r} and {outbound_train.stock!r}",
                    )
        yield from self._turnback_cycles(edges)

    @staticmethod
    def _turnback_cycles(edges: dict[str, tuple[str, str]]) -> Iterator[Issue]:
        state: dict[str, int] = {}  # 1 = on current walk, 2 = finished
        for start in sorted(edges):
            walk: list[str] = []
            node: str | None = start
            while node is not None and node not in state:
                state[node] = 1
                walk.append(node)
                node = edges[node][0] if node in edges else None
            if node is not None and state[node] == 1:
                cycle = walk[walk.index(node) :]
                bid = min(edges[t][1] for t in cycle)
                yield Issue(
                    "structure.turnback_cycle",
                    json_pointer("turnbacks", bid),
                    f"turnbacks form a cycle through trains {sorted(cycle)}",
                )
            for visited in walk:
                state[visited] = 2

    # --- disruptions -----------------------------------------------------------

    def _disruptions(self) -> Iterator[Issue]:
        for did, disruption in self.doc.disruptions.items():
            base = ("disruptions", did)
            if isinstance(disruption, Closure):
                ref = disruption.resource
                exists = {
                    "section": ref.id in self.infra.sections,
                    "station_track": ref.id in self.infra.station_tracks,
                    "zone": ref.id in self.infra.zones,
                }[ref.kind]
                if not exists:
                    yield self._unknown(ref.kind.replace("_", " "), ref.id, *base, "resource", "id")
                yield from self._window(disruption.window, *base, "window")
            elif isinstance(disruption, SpeedRestriction):
                if disruption.section not in self.infra.sections:
                    yield self._unknown("section", disruption.section, *base, "section")
                yield from self._window(disruption.window, *base, "window")
            else:
                yield from self._delay(did, disruption)

    def _delay(self, did: str, delay: Delay) -> Iterator[Issue]:
        base = ("disruptions", did)
        train = self.doc.trains.get(delay.train)
        if train is None:
            yield self._unknown("train", delay.train, *base, "train")
            return
        call = next((c for _, c in train.calls() if c.id == delay.call), None)
        if call is None:
            yield Issue(
                "structure.delay_event",
                json_pointer(*base, "call"),
                f"train {delay.train!r} has no call {delay.call!r}",
            )
        elif getattr(call, delay.event) is None:
            yield Issue(
                "structure.delay_event",
                json_pointer(*base, "event"),
                f"call {delay.call!r} of train {delay.train!r} has no {delay.event} event",
            )
