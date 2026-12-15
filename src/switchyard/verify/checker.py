"""Reference checker implemented directly from docs/rules.md §4–§13.

This module is deliberately independent of ``switchyard.engine``. It favours
obviously correct code over speed: every derived quantity is recomputed from
its definition and every pair of visits on a resource is compared.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from switchyard.model.schema import (
    CallElement,
    Closure,
    Connection,
    Delay,
    Scenario,
    SectionElement,
    SpeedRestriction,
    StockType,
    Train,
)

# Orientation of a section traversal (§4.4).
AB = "ab"
BA = "ba"
UNKNOWN = "unknown"
CONTRADICTORY = "contradictory"

ElementRef = tuple[str, str]  # (element kind, element id)


def _ceil_div(x: int, y: int) -> int:
    """⌈x / y⌉ for y > 0 (§1.3)."""
    return -(-x // y)


def _intersects(a: int, b: int, c: int, d: int) -> bool:
    """Half-open intervals [a, b) and [c, d) intersect (§1.2)."""
    return a < d and c < b


def _element_position(i: int) -> str:
    """Position of path element ``i`` (§4.1)."""
    return str(i)


def _passage_position(i: int) -> str:
    """Position of the connection passage between elements ``i`` and ``i+1`` (§4.1)."""
    return f"{i}:c"


def position_order(position: str) -> int:
    """Order of a position: ``2i`` for element ``i``, ``2i+1`` for ``i:c`` (§4.1)."""
    if position.endswith(":c"):
        return 2 * int(position[:-2]) + 1
    return 2 * int(position)


def _element_ref(element: CallElement | SectionElement) -> ElementRef:
    if isinstance(element, CallElement):
        return ("station_track", element.track)
    return ("section", element.section)


def _required(value: int | None) -> int:
    """A time that §2.5 guarantees to be present."""
    if value is None:  # pragma: no cover - excluded by structural validation
        raise ValueError("time required by rules.md §2.5 is missing")
    return value


@dataclass(frozen=True)
class _Visit:
    """One claim of one movement on one resource (§5.1) with its interval (§5.2)."""

    train: str
    position: str
    resource_kind: str
    resource_id: str
    t_in: int
    t_out: int
    start: int
    end: int
    orientation: str | None  # sections only (§4.4)
    occurrence: int = 0  # n-th visit of this train to this resource (§6.6)

    @property
    def order(self) -> tuple[str, int]:
        return (self.train, position_order(self.position))


@dataclass
class _TrainInfo:
    """Derived per-train data: connections, ends and element times."""

    train: Train
    stock: StockType
    # connection id of passage i:c, or None when disconnected (§4.4, §9.1)
    passages: list[str | None]
    # entry/exit end of each element, None when unknown (§4.4)
    entry_end: list[str | None]
    exit_end: list[str | None]
    # derived t_in / t_out of every element (§4.3)
    t_in: list[int]
    t_out: list[int]
    # orientation of each section element (§4.4); None for calls
    orientation: list[str | None]


def _nullable_key(value: str | None) -> tuple[int, str]:
    """``null`` sorts before any value (§13)."""
    return (0, "") if value is None else (1, value)


def _finding_sort_key(f: Mapping[str, Any]) -> tuple[Any, ...]:
    """Findings are sorted by ``(code, train, position order, event, ref)`` (§13)."""
    position = f["position"]
    return (
        f["code"],
        _nullable_key(f["train"]),
        (0, 0) if position is None else (1, position_order(position)),
        _nullable_key(f["event"]),
        _nullable_key(f["ref"]),
    )


class _Checker:
    def __init__(self, scenario: Scenario) -> None:
        self.s = scenario
        self.infra = scenario.infrastructure
        self.findings: list[dict[str, Any]] = []
        self.coverage: list[dict[str, Any]] = []
        self.visits: list[_Visit] = []
        self.info: dict[str, _TrainInfo] = {}

        # Turnback lookups (§7).
        self.inbound_of: dict[str, str] = {}  # train -> turnback where it is inbound
        self.outbound_of: dict[str, str] = {}  # train -> turnback where it is outbound
        for tb_id in sorted(scenario.turnbacks):
            tb = scenario.turnbacks[tb_id]
            self.inbound_of[tb.inbound] = tb_id
            self.outbound_of[tb.outbound] = tb_id

        # Connection between an unordered pair of elements (at most one exists,
        # by structure.connection_duplicate).
        self.connection_by_pair: dict[frozenset[ElementRef], str] = {}
        for conn_id in sorted(self.infra.connections):
            conn = self.infra.connections[conn_id]
            pair = frozenset((e.kind, e.id) for e in conn.ends)
            self.connection_by_pair[pair] = conn_id

        # Trains joined by turnbacks (§6.4 row 1): connected components.
        self.group: dict[str, str] = {t: t for t in scenario.trains}
        for tb_id in sorted(scenario.turnbacks):
            tb = scenario.turnbacks[tb_id]
            self._union(tb.inbound, tb.outbound)

    # --- helpers --------------------------------------------------------------

    def _find(self, t: str) -> str:
        while self.group[t] != t:
            t = self.group[t]
        return t

    def _union(self, a: str, b: str) -> None:
        ra, rb = self._find(a), self._find(b)
        if ra != rb:
            self.group[max(ra, rb)] = min(ra, rb)

    def _finding(
        self,
        code: str,
        train: str,
        position: str,
        *,
        event: str | None = None,
        ref: str | None = None,
        deficit: int | None = None,
        unit: str | None = None,
    ) -> None:
        """Record a finding; a deficit is in seconds unless ``unit`` says otherwise (§13)."""
        if deficit is not None and unit is None:
            unit = "s"
        self.findings.append(
            {
                "code": code,
                "train": train,
                "position": position,
                "event": event,
                "ref": ref,
                "deficit": deficit,
                "unit": unit,
            }
        )

    def _precedence(
        self,
        code: str,
        train: str,
        position: str,
        t_from: int,
        t_to: int,
        lag: int,
        *,
        event: str | None = None,
        ref: str | None = None,
    ) -> None:
        """Violated when ``to − from < lag``, with deficit ``lag − (to − from)`` (§9.3)."""
        if t_to - t_from < lag:
            self._finding(
                code, train, position, event=event, ref=ref, deficit=lag - (t_to - t_from)
            )

    def _connection_end(self, conn_id: str, ref: ElementRef) -> str:
        """The end of element ``ref`` at which connection ``conn_id`` joins it."""
        for e in self.infra.connections[conn_id].ends:
            if (e.kind, e.id) == ref:
                return e.end
        raise ValueError(f"connection {conn_id} does not join {ref}")  # pragma: no cover

    def eff_arr(self, train_id: str, index: int) -> int:
        """Effective arrival of call ``index`` (§4.1, §7.2)."""
        train = self.s.trains[train_id]
        call = train.path[index]
        assert isinstance(call, CallElement)
        if index == 0 and train_id in self.outbound_of:
            inbound = self.s.trains[self.s.turnbacks[self.outbound_of[train_id]].inbound]
            last = inbound.path[-1]
            assert isinstance(last, CallElement)
            return _required(last.arr)
        return _required(call.arr)

    def eff_dep(self, train_id: str, index: int) -> int:
        """Effective departure of call ``index`` (§4.1, §7.2)."""
        train = self.s.trains[train_id]
        call = train.path[index]
        assert isinstance(call, CallElement)
        if index == len(train.path) - 1 and train_id in self.inbound_of:
            outbound = self.s.trains[self.s.turnbacks[self.inbound_of[train_id]].outbound]
            first = outbound.path[0]
            assert isinstance(first, CallElement)
            return _required(first.dep)
        return _required(call.dep)

    # --- §4 paths and derived times ---------------------------------------------

    def _analyse_train(self, train_id: str) -> _TrainInfo:
        train = self.s.trains[train_id]
        stock = self.s.stock_types[train.stock]
        path = train.path
        n = len(path)

        # Connections between consecutive elements (§4.1, §9.1 PATH_DISCONNECTED,
        # §10 UNCHECKED_CONNECTION).
        passages: list[str | None] = []
        for i in range(n - 1):
            pair = frozenset((_element_ref(path[i]), _element_ref(path[i + 1])))
            conn_id = self.connection_by_pair.get(pair)
            passages.append(conn_id)
            if conn_id is None:
                self._finding("PATH_DISCONNECTED", train_id, _passage_position(i))
                self.coverage.append(
                    {
                        "code": "UNCHECKED_CONNECTION",
                        "train": train_id,
                        "position": _passage_position(i),
                    }
                )

        # Entry and exit ends (§4.4).
        entry_end: list[str | None] = [None] * n
        exit_end: list[str | None] = [None] * n
        for i in range(n - 1):
            conn_id = passages[i]
            if conn_id is not None:
                exit_end[i] = self._connection_end(conn_id, _element_ref(path[i]))
                entry_end[i + 1] = self._connection_end(conn_id, _element_ref(path[i + 1]))

        # Times of every element (§4.3).
        t_in: list[int] = [0] * n
        t_out: list[int] = [0] * n
        calls = [i for i, e in enumerate(path) if isinstance(e, CallElement)]
        for i in calls:
            t_in[i] = self.eff_arr(train_id, i)
            t_out[i] = self.eff_dep(train_id, i)
        for k in range(len(calls) - 1):
            self._leg(train_id, train, stock, calls[k], calls[k + 1], t_in, t_out)

        # Section orientation (§4.4).
        orientation: list[str | None] = [None] * n
        for i, e in enumerate(path):
            if isinstance(e, SectionElement):
                orientation[i] = _section_orientation(entry_end[i], exit_end[i])

        return _TrainInfo(
            train=train,
            stock=stock,
            passages=passages,
            entry_end=entry_end,
            exit_end=exit_end,
            t_in=t_in,
            t_out=t_out,
            orientation=orientation,
        )

    def _restrictions_for(self, section_id: str, span: tuple[int, int]) -> list[SpeedRestriction]:
        """Restrictions on ``section_id`` whose window intersects the leg span (§8.2)."""
        out: list[SpeedRestriction] = []
        for d_id in sorted(self.s.disruptions):
            d = self.s.disruptions[d_id]
            if (
                isinstance(d, SpeedRestriction)
                and d.section == section_id
                and _intersects(span[0], span[1], d.window.start, d.window.end)
            ):
                out.append(d)
        return out

    def _leg(
        self,
        train_id: str,
        train: Train,
        stock: StockType,
        dep_index: int,
        arr_index: int,
        t_in: list[int],
        t_out: list[int],
    ) -> None:
        """Minimum running time (§4.2), proportional timing (§4.3) and MIN_RUNNING_TIME (§9.3)."""
        dep_call = train.path[dep_index]
        arr_call = train.path[arr_index]
        assert isinstance(dep_call, CallElement)
        assert isinstance(arr_call, CallElement)
        d = _required(dep_call.dep)  # stored times (§4.3)
        a = _required(arr_call.arr)
        span = (d, a) if a > d else (a, max(d, a + 1))  # §8.2
        starts_at_stop = dep_call.activity != "pass"
        ends_at_stop = arr_call.activity != "pass"

        section_indices = list(range(dep_index + 1, arr_index))
        ws: list[int] = []
        for j, idx in enumerate(section_indices):
            el = train.path[idx]
            assert isinstance(el, SectionElement)
            sec = self.infra.sections[el.section]
            restrictions = self._restrictions_for(el.section, span)
            v = min([sec.line_speed_kmh, stock.max_speed_kmh] + [r.speed_kmh for r in restrictions])
            w = _ceil_div(sec.length_m * 18, 5 * v)
            if j == 0 and starts_at_stop:
                w += stock.accel_s
            if j == len(section_indices) - 1 and ends_at_stop:
                w += stock.brake_s
            w += sum(r.extra_s for r in restrictions)
            ws.append(w)
        big_w = sum(ws)

        self._precedence("MIN_RUNNING_TIME", train_id, _element_position(dep_index), d, a, big_w)

        # e_i = d + ⌊cum_i · (a − d) / W⌋
        e: list[int] = []
        cum = 0
        e.append(d + (cum * (a - d)) // big_w)
        for w in ws:
            cum += w
            e.append(d + (cum * (a - d)) // big_w)
        assert e[0] == d
        assert e[-1] == a
        for j, idx in enumerate(section_indices):
            t_in[idx] = e[j]
            t_out[idx] = e[j + 1]

    # --- §9 per-train rules, §5 visits --------------------------------------------

    def _train_rules_and_visits(self, train_id: str) -> None:
        info = self.info[train_id]
        train = info.train
        stock = info.stock
        path = train.path
        n = len(path)
        horizon = self.s.horizon

        for i, el in enumerate(path):
            pos = _element_position(i)
            if isinstance(el, SectionElement):
                self._section_element(train_id, info, i, el)
                continue

            track = self.infra.station_tracks[el.track]
            is_first = i == 0
            is_last = i == n - 1
            is_stop = el.activity != "pass"
            tb_endpoint = (is_first and train_id in self.outbound_of) or (
                is_last and train_id in self.inbound_of
            )

            # DIRECTION_NOT_PERMITTED for a station track (§4.4, §9.1, §7.3).
            entering = _track_entering(info.entry_end[i])
            leaving = _track_leaving(info.exit_end[i])
            if any(
                m is not None and track.directions not in ("both", m) for m in (entering, leaving)
            ):
                self._finding("DIRECTION_NOT_PERMITTED", train_id, pos)

            # Length and platform (§9.1).
            if is_stop and stock.length_m > track.usable_length_m:
                self._finding(
                    "TRAIN_TOO_LONG",
                    train_id,
                    pos,
                    deficit=stock.length_m - track.usable_length_m,
                    unit="m",
                )
            if el.activity == "passenger":
                if track.platform is None:
                    self._finding("PLATFORM_REQUIRED", train_id, pos)
                elif stock.length_m > track.platform.length_m:
                    self._finding(
                        "PLATFORM_TOO_SHORT",
                        train_id,
                        pos,
                        deficit=stock.length_m - track.platform.length_m,
                        unit="m",
                    )

            # OUTSIDE_HORIZON on stored event times (§9.1).
            for event, value in (("arr", el.arr), ("dep", el.dep)):
                if value is not None and not (horizon.start <= value < horizon.end):
                    self._finding("OUTSIDE_HORIZON", train_id, pos, event=event)

            arr = info.t_in[i]
            dep = info.t_out[i]

            # MIN_DWELL on every stop, with effective times (§9.3, §7.3).
            if is_stop:
                self._precedence("MIN_DWELL", train_id, pos, arr, dep, el.min_dwell_s)

            # MIN_REVERSAL on every stop except first and last; a pass cannot
            # reverse at all (§4.4, §9.1, §9.3).
            if not is_first and not is_last:
                entry, exit_ = info.entry_end[i], info.exit_end[i]
                if not is_stop:
                    if entry is not None and entry == exit_:
                        self._finding("PASS_REVERSAL", train_id, pos)
                elif entry is None or exit_ is None or entry == exit_:
                    self._precedence("MIN_REVERSAL", train_id, pos, arr, dep, stock.min_reversal_s)

            # INVALID_INTERVAL for a call that is not a turnback endpoint (§9.2).
            if not tb_endpoint and dep < arr:
                self._finding("INVALID_INTERVAL", train_id, pos, deficit=arr - dep)

            # Station-track visit (§5.1, §5.2); the merged turnback visit (§7.2)
            # is the inbound train's last call, so the outbound train's first call
            # produces no visit of its own when the tracks match.
            if is_first and train_id in self.outbound_of:
                tb = self.s.turnbacks[self.outbound_of[train_id]]
                inbound_last = self.s.trains[tb.inbound].path[-1]
                assert isinstance(inbound_last, CallElement)
                if inbound_last.track == el.track:
                    continue
            self.visits.append(
                _linear_visit(
                    train_id,
                    pos,
                    "station_track",
                    el.track,
                    arr,
                    dep,
                    track.approach_s,
                    track.release_s,
                    valid=dep >= arr,
                    orientation=None,
                )
            )

        # Zone visits for each connection passage (§5.1, §5.2).
        for i in range(n - 1):
            conn_id = info.passages[i]
            if conn_id is None:
                continue  # UNCHECKED_CONNECTION: no zone visits (§10)
            conn: Connection = self.infra.connections[conn_id]
            t = info.t_out[i]  # passage time = time element i is left (§4.3)
            assert t == info.t_in[i + 1]
            for zone_id in conn.zones:
                self.visits.append(
                    _Visit(
                        train=train_id,
                        position=_passage_position(i),
                        resource_kind="zone",
                        resource_id=zone_id,
                        t_in=t,
                        t_out=t,
                        start=t - conn.approach_s,
                        end=t + conn.release_s,
                        orientation=None,
                    )
                )

    def _section_element(self, train_id: str, info: _TrainInfo, i: int, el: SectionElement) -> None:
        """Section traversal rules (§4.4, §9.1, §9.2, §10) and its visit (§5)."""
        pos = _element_position(i)
        sec = self.infra.sections[el.section]
        orient = info.orientation[i]
        if orient == CONTRADICTORY:
            self._finding("INVALID_SECTION_TRAVERSAL", train_id, pos)
        elif orient == UNKNOWN:
            self.coverage.append(
                {"code": "UNCHECKED_DIRECTION", "train": train_id, "position": pos}
            )
        elif sec.directions not in ("both", orient):
            self._finding("DIRECTION_NOT_PERMITTED", train_id, pos)

        t_in = info.t_in[i]
        t_out = info.t_out[i]
        valid = t_out > t_in
        if not valid:
            self._finding("INVALID_INTERVAL", train_id, pos, deficit=t_in - t_out + 1)
        self.visits.append(
            _linear_visit(
                train_id,
                pos,
                "section",
                el.section,
                t_in,
                t_out,
                sec.approach_s,
                sec.release_s,
                valid=valid,
                orientation=orient,
            )
        )

    # --- §7 turnbacks ---------------------------------------------------------------

    def _turnback(self, tb_id: str) -> None:
        tb = self.s.turnbacks[tb_id]
        inbound = self.info[tb.inbound]
        outbound = self.info[tb.outbound]
        last_index = len(inbound.train.path) - 1
        pos = _element_position(last_index)
        i_last = inbound.train.path[last_index]
        o_first = outbound.train.path[0]
        assert isinstance(i_last, CallElement)
        assert isinstance(o_first, CallElement)
        i_arr = _required(i_last.arr)
        o_dep = _required(o_first.dep)
        stock = inbound.stock  # identical stock types (structure.turnback_stock)

        same_track = i_last.track == o_first.track
        if not same_track:
            self._finding("TURNBACK_TRACK_MISMATCH", tb.inbound, pos, ref=tb_id)

        # Reversal of the consist (§7.3).
        entry = inbound.entry_end[last_index]
        exit_ = outbound.exit_end[0]
        reverses = (not same_track) or entry is None or exit_ is None or entry == exit_
        required = (
            max(stock.min_turnaround_s, stock.min_reversal_s)
            if reverses
            else stock.min_turnaround_s
        )
        self._precedence("MIN_TURNAROUND", tb.inbound, pos, i_arr, o_dep, required, ref=tb_id)

        if o_dep < i_arr:
            self._finding("INVALID_INTERVAL", tb.inbound, pos, ref=tb_id, deficit=i_arr - o_dep)

    # --- §8 disruptions ----------------------------------------------------------------

    def _closures_and_delays(self) -> None:
        for d_id in sorted(self.s.disruptions):
            d = self.s.disruptions[d_id]
            if isinstance(d, Closure):
                for v in self.visits:
                    if (
                        v.resource_kind == d.resource.kind
                        and v.resource_id == d.resource.id
                        and _intersects(v.start, v.end, d.window.start, d.window.end)
                    ):
                        self._finding("CLOSED_RESOURCE", v.train, v.position, ref=d_id)
            elif isinstance(d, Delay):
                train = self.s.trains[d.train]
                for i, el in enumerate(train.path):
                    if isinstance(el, CallElement) and el.id == d.call:
                        stored = _required(el.arr if d.event == "arr" else el.dep)
                        self._precedence(
                            "BEFORE_RELEASE",
                            d.train,
                            _element_position(i),
                            0,
                            stored,
                            d.not_before,
                            event=d.event,
                            ref=d_id,
                        )

    # --- §6 pair rule ------------------------------------------------------------------

    def _number_occurrences(self) -> None:
        """Occurrence numbers: the n-th visit of a train to a resource, in position order (§6.6)."""
        by_train: dict[str, list[_Visit]] = {}
        for v in self.visits:
            by_train.setdefault(v.train, []).append(v)
        numbered: list[_Visit] = []
        for train_id in sorted(by_train):
            own = sorted(by_train[train_id], key=lambda v: position_order(v.position))
            count: dict[tuple[str, str], int] = {}
            for v in own:
                resource = (v.resource_kind, v.resource_id)
                count[resource] = count.get(resource, 0) + 1
                numbered.append(replace(v, occurrence=count[resource]))
        self.visits = numbered

    def _conflicts(self) -> list[dict[str, Any]]:
        by_resource: dict[tuple[str, str], list[_Visit]] = {}
        for v in self.visits:
            by_resource.setdefault((v.resource_kind, v.resource_id), []).append(v)

        out: list[dict[str, Any]] = []
        for kind, rid in sorted(by_resource):
            vs = by_resource[(kind, rid)]
            for x in range(len(vs)):
                for y in range(x + 1, len(vs)):
                    record = self._pair(kind, rid, vs[x], vs[y])
                    if record is not None:
                        out.append(record)
        return out

    def _gap(self, kind: str, rid: str, p: _Visit, q: _Visit) -> int:
        """``gap(p, q)`` (§6.1)."""
        if kind != "section":
            return 0
        known = (AB, BA)
        if p.orientation not in known or q.orientation not in known:
            return self.infra.sections[rid].reversal_s
        if p.orientation != q.orientation:
            return self.infra.sections[rid].reversal_s
        return 0

    def _classify(self, kind: str, rid: str, p: _Visit, q: _Visit) -> str:
        """Conflict kind: first applicable row of §6.4."""
        if self._find(p.train) == self._find(q.train):
            return "SELF_REOCCUPATION"
        if kind == "section":
            known = (AB, BA)
            both_known = p.orientation in known and q.orientation in known
            if both_known and p.orientation != q.orientation:
                return "OPPOSING_MOVEMENT"
            if both_known and (p.t_in - q.t_in) * (p.t_out - q.t_out) < 0:
                return "INVALID_OVERTAKING"
            return "HEADWAY"
        if kind == "station_track":
            if self.infra.station_tracks[rid].platform is not None:
                return "PLATFORM_OCCUPATION"
            return "TRACK_OCCUPATION"
        return "ROUTE_CONFLICT"

    def _pair(self, kind: str, rid: str, p: _Visit, q: _Visit) -> dict[str, Any] | None:
        """Evaluate one pair of distinct visits on one resource (§6.1–§6.6)."""
        gap = self._gap(kind, rid, p, q)
        clear = p.end + gap <= q.start or q.end + gap <= p.start
        if clear:
            return None
        first, second = sorted((p, q), key=lambda v: (v.start, v.train, position_order(v.position)))
        deficit = first.end + gap - second.start
        assert deficit > 0
        a, b = sorted((p, q), key=lambda v: (v.train, v.occurrence))
        key = f"{kind}/{rid}/{a.train}#{a.occurrence}/{b.train}#{b.occurrence}"
        return {
            "key": key,
            "kind": self._classify(kind, rid, p, q),
            "resource": {"kind": kind, "id": rid},
            "first": {
                "train": first.train,
                "position": first.position,
                "occurrence": first.occurrence,
            },
            "first_interval": [first.start, first.end],
            "second": {
                "train": second.train,
                "position": second.position,
                "occurrence": second.occurrence,
            },
            "second_interval": [second.start, second.end],
            "gap_s": gap,
            "deficit_s": deficit,
        }

    # --- §11, §13 -----------------------------------------------------------------------

    def run(self) -> dict[str, Any]:
        train_ids = sorted(self.s.trains)
        for t in train_ids:
            self.info[t] = self._analyse_train(t)
        for t in train_ids:
            self._train_rules_and_visits(t)
        for tb_id in sorted(self.s.turnbacks):
            self._turnback(tb_id)
        self._number_occurrences()
        self._closures_and_delays()
        conflicts = self._conflicts()

        identities = [
            (f["code"], f["train"], f["position"], f["event"], f["ref"]) for f in self.findings
        ]
        assert len(identities) == len(set(identities)), "duplicate finding identity"
        keys = [c["key"] for c in conflicts]
        assert len(keys) == len(set(keys)), "duplicate conflict key"

        conflicts.sort(key=lambda c: str(c["key"]))
        findings = sorted(self.findings, key=_finding_sort_key)
        coverage = sorted(
            self.coverage,
            key=lambda c: (c["code"], c["train"], position_order(c["position"])),
        )
        if coverage:
            verdict = "INCOMPLETE"
        elif conflicts or findings:
            verdict = "CONFLICTED"
        else:
            verdict = "FEASIBLE"
        return {
            "verdict": verdict,
            "conflicts": conflicts,
            "findings": findings,
            "coverage": coverage,
        }


def _section_orientation(entry: str | None, exit_: str | None) -> str:
    """Orientation of a section traversal from its entry and exit ends (§4.4 table)."""
    if entry is not None and exit_ is not None:
        if entry == exit_:
            return CONTRADICTORY
        return AB if entry == "a" else BA
    if entry is not None:
        return AB if entry == "a" else BA
    if exit_ is not None:
        return AB if exit_ == "b" else BA
    return UNKNOWN


def _track_entering(entry: str | None) -> str | None:
    """Entering movement at a station track: ``ab`` via end a, ``ba`` via end b (§4.4)."""
    if entry is None:
        return None
    return AB if entry == "a" else BA


def _track_leaving(exit_: str | None) -> str | None:
    """Leaving movement at a station track: ``ab`` via end b, ``ba`` via end a (§4.4)."""
    if exit_ is None:
        return None
    return AB if exit_ == "b" else BA


def _linear_visit(
    train: str,
    position: str,
    kind: str,
    rid: str,
    t_in: int,
    t_out: int,
    approach: int,
    release: int,
    *,
    valid: bool,
    orientation: str | None,
) -> _Visit:
    """Blocking interval of a linear element, or its envelope when timing is invalid (§5.2)."""
    if valid:
        start, end = t_in - approach, t_out + release
    else:
        start, end = min(t_in, t_out) - approach, max(t_in, t_out) + release
    return _Visit(
        train=train,
        position=position,
        resource_kind=kind,
        resource_id=rid,
        t_in=t_in,
        t_out=t_out,
        start=start,
        end=end,
        orientation=orientation,
    )


def check(scenario: Scenario) -> dict[str, Any]:
    """The core result object of rules.md §13 for a validated scenario."""
    return _Checker(scenario).run()
