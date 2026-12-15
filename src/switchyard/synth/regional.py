"""The synthetic "regional" network and its baseline timetable.

Topology (west to east)::

    Kingsbridge ── Ashby Box ── Millbrook ── Harwell Jn ── Kestrel Box ── Easton
    (terminus,     (block post)  (2 platforms) (flat        (block post)   (terminus,
     4 platforms                               junction)                    2 platforms)
     + freight road)                              │
                                                  └── Coldwater Loop ── Fenwick ── Ravensmoor
                                                      (passing loop)   (loop with  (terminus,
                                                                        platforms)  2 platforms
                                                                                    + quarry siding)

The main line is double track, divided into block sections at the block
posts. The branch is single track with passing loops. Branch trains to and
from Ravensmoor cross the eastbound main line on the flat junction at
Harwell.

Services (operating day 05:00 to about 01:00):

* 2E / 2K: main-line stopping trains every 30 minutes each way (EMU),
  turning back at both termini. The last eastbound and westbound trains run
  after midnight.
* 2R / 2K5x: hourly branch trains each way (DMU), crossing at Fenwick.
* 6R / 6K: two freight round trips (450 m), crossing branch trains at
  Coldwater Loop. They are too long to stop at Fenwick, so they pass it.

The seed varies section lengths within ±5 %. The timetable is computed from
the resulting minimum running times, with crossings, junction slots and
platform turns placed so that the baseline is free of conflicts.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from switchyard.engine.running_time import ceil_div, minimum_traversal_s
from switchyard.engine.timing import proportional_boundaries
from switchyard.model.document import validate_data
from switchyard.model.schema import (
    FORMAT_NAME,
    FORMAT_VERSION,
    Scenario,
    Section,
    StockType,
)
from switchyard.synth.prng import SplitMix64

HOUR = 3600
MINUTE = 60
HORIZON = (4 * HOUR, 28 * HOUR)

SUPPLEMENT_PERCENT = 5
TIME_GRID_S = 30
PLATFORM_GAP_S = 180  # minimum gap between successive occupations of a terminal track
PREPARATION_S = {"EMU4": 600, "DMU2": 600, "FRT": 1800}
STABLING_RELEASE_S = 600

# --- infrastructure ---------------------------------------------------------

_LOCATIONS: dict[str, tuple[str, str]] = {
    "KGB": ("Kingsbridge", "station"),
    "ASH": ("Ashby Box", "block_post"),
    "MLB": ("Millbrook", "station"),
    "HWJ": ("Harwell Junction", "junction"),
    "KST": ("Kestrel Box", "block_post"),
    "EST": ("Easton", "station"),
    "CDW": ("Coldwater Loop", "loop"),
    "FNW": ("Fenwick", "station"),
    "RVM": ("Ravensmoor", "station"),
}

# (from, to, base length m, line speed km/h); main line pairs are double track.
_MAIN = [
    ("KGB", "ASH", 4200, 100),
    ("ASH", "MLB", 3900, 120),
    ("MLB", "HWJ", 5100, 120),
    ("HWJ", "KST", 4600, 120),
    ("KST", "EST", 4400, 120),
]
_BRANCH = [
    ("HWJ", "CDW", 6200, 80),
    ("CDW", "FNW", 5300, 80),
    ("FNW", "RVM", 6800, 80),
]

SECTION_MARGINS = {"approach_s": 30, "release_s": 15, "reversal_s": 60}
TRACK_MARGINS = {"approach_s": 30, "release_s": 30}
CONNECTION_MARGINS = {"approach_s": 30, "release_s": 20}

_STOCK: dict[str, dict[str, Any]] = {
    "EMU4": {
        "name": "Four-car electric multiple unit",
        "length_m": 92,
        "max_speed_kmh": 160,
        "accel_s": 35,
        "brake_s": 25,
        "min_reversal_s": 180,
        "min_turnaround_s": 300,
    },
    "DMU2": {
        "name": "Two-car diesel multiple unit",
        "length_m": 46,
        "max_speed_kmh": 120,
        "accel_s": 30,
        "brake_s": 20,
        "min_reversal_s": 180,
        "min_turnaround_s": 300,
    },
    "FRT": {
        "name": "Aggregates freight, 450 m",
        "length_m": 450,
        "max_speed_kmh": 75,
        "accel_s": 120,
        "brake_s": 60,
        "min_reversal_s": 600,
        "min_turnaround_s": 1200,
    },
}


def _main_id(a: str, b: str, track: str) -> str:
    return f"{a}-{b}.{track}"


def _branch_id(a: str, b: str) -> str:
    return f"{a}-{b}"


class _InfraBuilder:
    def __init__(self) -> None:
        self.locations: dict[str, Any] = {}
        self.tracks: dict[str, Any] = {}
        self.sections: dict[str, Any] = {}
        self.zones: dict[str, Any] = {}
        self.connections: dict[str, Any] = {}
        self.corridors: dict[str, Any] = {}
        self._route_counter: dict[str, int] = {}

    def track(self, tid: str, location: str, usable: int, platform: int | None, label: str) -> None:
        self.tracks[tid] = {
            "location": location,
            "label": label,
            "usable_length_m": usable,
            "platform": None if platform is None else {"label": label, "length_m": platform},
            "directions": "both",
            **TRACK_MARGINS,
        }

    def zone(self, location: str, name: str, label: str) -> str:
        zid = f"{location}.{name}"
        self.zones[zid] = {"location": location, "label": label}
        return zid

    def connect(
        self,
        location: str,
        first: tuple[str, str, str],
        second: tuple[str, str, str],
        zones: Sequence[str] = (),
    ) -> None:
        n = self._route_counter.get(location, 0) + 1
        self._route_counter[location] = n
        ends = sorted(
            [
                {"kind": first[0], "id": first[1], "end": first[2]},
                {"kind": second[0], "id": second[1], "end": second[2]},
            ],
            key=lambda e: (e["kind"], e["id"], e["end"]),
        )
        self.connections[f"{location}.r{n:02d}"] = {
            "location": location,
            "ends": ends,
            "zones": sorted(zones),
            **CONNECTION_MARGINS,
        }


def _sec(sid: str, end: str) -> tuple[str, str, str]:
    return ("section", sid, end)


def _trk(tid: str, end: str) -> tuple[str, str, str]:
    return ("station_track", tid, end)


def _terminus_throat(
    b: _InfraBuilder,
    loc: str,
    arrive: tuple[str, str, str],
    depart: tuple[str, str, str],
    north: Sequence[str],
    south: Sequence[str],
    track_end: str,
) -> None:
    """Throat with an arrival and a departure line and a crossover between them.

    Moves between the arrival line and north tracks are parallel to moves
    between south tracks and the departure line; crossing moves conflict.
    """
    a = b.zone(loc, "A", f"{loc} arrival line turnout")
    d = b.zone(loc, "D", f"{loc} departure line turnout")
    x = b.zone(loc, "X", f"{loc} crossover")
    ln = b.zone(loc, "LN", f"{loc} north ladder")
    ls = b.zone(loc, "LS", f"{loc} south ladder")
    for t in north:
        b.connect(loc, arrive, _trk(t, track_end), [a, ln])
        b.connect(loc, _trk(t, track_end), depart, [ln, x, d])
    for t in south:
        b.connect(loc, arrive, _trk(t, track_end), [a, x, ls])
        b.connect(loc, _trk(t, track_end), depart, [ls, d])


def _through_throat(
    b: _InfraBuilder,
    loc: str,
    side: str,
    east_line: tuple[str, str, str],
    west_line: tuple[str, str, str],
    east_track: tuple[str, str, str],
    west_track: tuple[str, str, str],
) -> None:
    """One end of a double-track station: straight routes plus a crossover."""
    e = b.zone(loc, f"{side}E", f"{loc} {side} eastbound turnout")
    w = b.zone(loc, f"{side}W", f"{loc} {side} westbound turnout")
    x = b.zone(loc, f"{side}X", f"{loc} {side} crossover")
    b.connect(loc, east_line, east_track, [e])
    b.connect(loc, west_line, west_track, [w])
    b.connect(loc, east_line, west_track, [e, w, x])
    b.connect(loc, west_line, east_track, [e, w, x])


def _loop_throat(
    b: _InfraBuilder, loc: str, side: str, line: tuple[str, str, str], tracks: Sequence[str]
) -> None:
    turnout = b.zone(loc, side, f"{loc} {side.lower()} turnout")
    end = "a" if side == "W" else "b"
    for t in tracks:
        b.connect(loc, line, _trk(t, end), [turnout])


def _build_infrastructure(rng: SplitMix64) -> dict[str, Any]:
    b = _InfraBuilder()
    lengths: dict[tuple[str, str], int] = {}
    for a, z, base, _ in [*_MAIN, *_BRANCH]:
        delta = base * 5 // 100
        lengths[(a, z)] = base + rng.randint(-delta, delta)

    for a, z, _, speed in _MAIN:
        for track, directions, label in (("E", "ab", "eastbound"), ("W", "ba", "westbound")):
            b.sections[_main_id(a, z, track)] = {
                "label": f"{_LOCATIONS[a][0]} – {_LOCATIONS[z][0]} {label}",
                "a": a,
                "b": z,
                "length_m": lengths[(a, z)],
                "line_speed_kmh": speed,
                "directions": directions,
                **SECTION_MARGINS,
            }
    for a, z, _, speed in _BRANCH:
        b.sections[_branch_id(a, z)] = {
            "label": f"{_LOCATIONS[a][0]} – {_LOCATIONS[z][0]}",
            "a": a,
            "b": z,
            "length_m": lengths[(a, z)],
            "line_speed_kmh": speed,
            "directions": "both",
            **SECTION_MARGINS,
        }

    # Kingsbridge: terminus, platforms 1-4 and a freight road, buffers at end a.
    for n in range(1, 5):
        b.track(f"KGB.{n}", "KGB", 260, 240, f"Platform {n}")
    b.track("KGB.S1", "KGB", 600, None, "Freight road")
    _terminus_throat(
        b,
        "KGB",
        arrive=_sec("KGB-ASH.W", "a"),
        depart=_sec("KGB-ASH.E", "a"),
        north=["KGB.1", "KGB.2"],
        south=["KGB.3", "KGB.4", "KGB.S1"],
        track_end="b",
    )

    # Block posts.
    for post, before, after in (
        ("ASH", ("KGB", "ASH"), ("ASH", "MLB")),
        ("KST", ("HWJ", "KST"), ("KST", "EST")),
    ):
        for track in ("E", "W"):
            b.connect(post, _sec(_main_id(*before, track), "b"), _sec(_main_id(*after, track), "a"))

    # Millbrook: two platform tracks with crossovers at both ends.
    b.track("MLB.1", "MLB", 230, 200, "Platform 1")
    b.track("MLB.2", "MLB", 230, 200, "Platform 2")
    _through_throat(
        b,
        "MLB",
        "W",
        east_line=_sec("ASH-MLB.E", "b"),
        west_line=_sec("ASH-MLB.W", "b"),
        east_track=_trk("MLB.1", "a"),
        west_track=_trk("MLB.2", "a"),
    )
    _through_throat(
        b,
        "MLB",
        "E",
        east_line=_sec("MLB-HWJ.E", "a"),
        west_line=_sec("MLB-HWJ.W", "a"),
        east_track=_trk("MLB.1", "b"),
        west_track=_trk("MLB.2", "b"),
    )

    # Harwell Junction: the branch leaves the eastbound line; westbound branch
    # trains cross the eastbound main line on a diamond.
    et = b.zone("HWJ", "ET", "Harwell eastbound turnout")
    dm = b.zone("HWJ", "DM", "Harwell diamond")
    bt = b.zone("HWJ", "BT", "Harwell branch turnout")
    wt = b.zone("HWJ", "WT", "Harwell westbound turnout")
    b.connect("HWJ", _sec("MLB-HWJ.E", "b"), _sec("HWJ-KST.E", "a"), [et, dm])
    b.connect("HWJ", _sec("MLB-HWJ.E", "b"), _sec("HWJ-CDW", "a"), [et, bt])
    b.connect("HWJ", _sec("HWJ-CDW", "a"), _sec("MLB-HWJ.W", "b"), [bt, dm, wt])
    b.connect("HWJ", _sec("HWJ-KST.W", "a"), _sec("MLB-HWJ.W", "b"), [wt])

    # Easton: terminus, buffers at end b.
    b.track("EST.1", "EST", 260, 240, "Platform 1")
    b.track("EST.2", "EST", 260, 240, "Platform 2")
    _terminus_throat(
        b,
        "EST",
        arrive=_sec("KST-EST.E", "b"),
        depart=_sec("KST-EST.W", "b"),
        north=["EST.1"],
        south=["EST.2"],
        track_end="a",
    )

    # Coldwater Loop and Fenwick: two-track loops on the single-track branch.
    b.track("CDW.1", "CDW", 650, None, "Main")
    b.track("CDW.2", "CDW", 650, None, "Loop")
    b.track("FNW.1", "FNW", 300, 120, "Platform 1")
    b.track("FNW.2", "FNW", 300, 120, "Platform 2")
    for loc, west, east in (("CDW", "HWJ-CDW", "CDW-FNW"), ("FNW", "CDW-FNW", "FNW-RVM")):
        tracks = [f"{loc}.1", f"{loc}.2"]
        _loop_throat(b, loc, "W", _sec(west, "b"), tracks)
        _loop_throat(b, loc, "E", _sec(east, "a"), tracks)

    # Ravensmoor: terminus with two platforms and a quarry siding, buffers at end b.
    b.track("RVM.1", "RVM", 180, 150, "Platform 1")
    b.track("RVM.2", "RVM", 180, 150, "Platform 2")
    b.track("RVM.Q", "RVM", 600, None, "Quarry siding")
    _loop_throat(b, "RVM", "W", _sec("FNW-RVM", "b"), ["RVM.1", "RVM.2", "RVM.Q"])

    # Corridors and schematic positions.
    chainage = {"KGB": 0}
    for a, z, _, _ in [*_MAIN, *_BRANCH]:
        chainage[z] = chainage[a] + lengths[(a, z)]
    for code, (name, kind) in _LOCATIONS.items():
        on_branch = code in {"CDW", "FNW", "RVM"}
        b.locations[code] = {
            "name": name,
            "kind": kind,
            "schematic": {"x": chainage[code] // 20, "y": 300 if on_branch else 0},
        }
    b.corridors["main"] = {
        "name": "Kingsbridge – Easton",
        "points": [
            {"location": c, "chainage_m": chainage[c]}
            for c in ("KGB", "ASH", "MLB", "HWJ", "KST", "EST")
        ],
    }
    b.corridors["branch"] = {
        "name": "Kingsbridge – Ravensmoor",
        "points": [
            {"location": c, "chainage_m": chainage[c]}
            for c in ("KGB", "ASH", "MLB", "HWJ", "CDW", "FNW", "RVM")
        ],
    }
    return {
        "locations": b.locations,
        "station_tracks": b.tracks,
        "sections": b.sections,
        "zones": b.zones,
        "connections": b.connections,
        "corridors": b.corridors,
    }


# --- timetable ----------------------------------------------------------------


@dataclass(frozen=True)
class _Stop:
    station: str
    track: str | None  # None at a terminus until a track is assigned
    activity: str
    dwell_s: int = 0
    min_dwell_s: int = 0


@dataclass(frozen=True)
class _Route:
    stops: tuple[_Stop, ...]
    legs: tuple[tuple[str, ...], ...]  # sections between consecutive stops


def _passenger(station: str, track: str | None) -> _Stop:
    return _Stop(station, track, "passenger", dwell_s=60, min_dwell_s=30)


def _passing(station: str, track: str) -> _Stop:
    return _Stop(station, track, "pass")


def _operational(station: str, track: str | None) -> _Stop:
    return _Stop(station, track, "operational", min_dwell_s=60)


def _main_secs(track: str, *pairs: tuple[str, str]) -> tuple[str, ...]:
    return tuple(_main_id(a, z, track) for a, z in pairs)


_ROUTE_2E = _Route(
    stops=(_passenger("KGB", None), _passenger("MLB", "MLB.1"), _passenger("EST", None)),
    legs=(
        _main_secs("E", ("KGB", "ASH"), ("ASH", "MLB")),
        _main_secs("E", ("MLB", "HWJ"), ("HWJ", "KST"), ("KST", "EST")),
    ),
)
_ROUTE_2K = _Route(
    stops=(_passenger("EST", None), _passenger("MLB", "MLB.2"), _passenger("KGB", None)),
    legs=(
        _main_secs("W", ("KST", "EST"), ("HWJ", "KST"), ("MLB", "HWJ")),
        _main_secs("W", ("ASH", "MLB"), ("KGB", "ASH")),
    ),
)
_ROUTE_2R = _Route(
    stops=(
        _passenger("KGB", None),
        _passenger("MLB", "MLB.1"),
        _passing("CDW", "CDW.1"),
        _passenger("FNW", "FNW.1"),
        _passenger("RVM", None),
    ),
    legs=(
        _main_secs("E", ("KGB", "ASH"), ("ASH", "MLB")),
        (_main_id("MLB", "HWJ", "E"), "HWJ-CDW"),
        ("CDW-FNW",),
        ("FNW-RVM",),
    ),
)
_ROUTE_2K_BRANCH = _Route(
    stops=(
        _passenger("RVM", None),
        _passenger("FNW", "FNW.2"),
        _passing("CDW", "CDW.1"),
        _passenger("MLB", "MLB.2"),
        _passenger("KGB", None),
    ),
    legs=(
        ("FNW-RVM",),
        ("CDW-FNW",),
        ("HWJ-CDW", _main_id("MLB", "HWJ", "W")),
        _main_secs("W", ("ASH", "MLB"), ("KGB", "ASH")),
    ),
)
_ROUTE_6R = _Route(
    stops=(
        _operational("KGB", "KGB.S1"),
        _passing("MLB", "MLB.1"),
        _operational("CDW", "CDW.2"),
        _passing("FNW", "FNW.1"),
        _operational("RVM", "RVM.Q"),
    ),
    legs=(
        _main_secs("E", ("KGB", "ASH"), ("ASH", "MLB")),
        (_main_id("MLB", "HWJ", "E"), "HWJ-CDW"),
        ("CDW-FNW",),
        ("FNW-RVM",),
    ),
)
_ROUTE_6K = _Route(
    stops=(
        _operational("RVM", "RVM.Q"),
        _passing("FNW", "FNW.2"),
        _passing("CDW", "CDW.1"),
        _passing("MLB", "MLB.2"),
        _operational("KGB", "KGB.S1"),
    ),
    legs=(
        ("FNW-RVM",),
        ("CDW-FNW",),
        ("HWJ-CDW", _main_id("MLB", "HWJ", "W")),
        _main_secs("W", ("ASH", "MLB"), ("KGB", "ASH")),
    ),
)


def _round_up(value: int, grid: int = TIME_GRID_S) -> int:
    return ceil_div(value, grid) * grid


@dataclass
class _Run:
    """A scheduled train before terminal tracks and turnbacks are settled."""

    headcode: str
    category: str
    stock: str
    group: str
    route: _Route
    times: list[list[int | None]]  # [arr, dep] per stop
    tracks: list[str | None] = field(default_factory=list)

    @property
    def departure(self) -> int:
        dep = self.times[0][1]
        assert dep is not None
        return dep

    @property
    def arrival(self) -> int:
        arr = self.times[-1][0]
        assert arr is not None
        return arr

    @property
    def train_id(self) -> str:
        hours, rest = divmod(self.departure, HOUR)
        return f"{self.headcode}-{hours:02d}{rest // MINUTE:02d}"


class _Timetabler:
    def __init__(self, sections: dict[str, Section], stock: dict[str, StockType]) -> None:
        self.sections = sections
        self.stock = stock

    def _weights(self, route: _Route, leg: int, stock: str) -> list[int]:
        stops, sections = route.stops, route.legs[leg]
        starts = stops[leg].activity != "pass"
        ends = stops[leg + 1].activity != "pass"
        last = len(sections) - 1
        return [
            minimum_traversal_s(
                self.sections[sid],
                self.stock[stock],
                starts_from_stop=starts and i == 0,
                ends_at_stop=ends and i == last,
            )
            for i, sid in enumerate(sections)
        ]

    def leg_time(self, route: _Route, leg: int, stock: str) -> int:
        minimum = sum(self._weights(route, leg, stock))
        return _round_up(ceil_div(minimum * (100 + SUPPLEMENT_PERCENT), 100))

    def schedule(
        self, route: _Route, stock: str, departure: int, holds: dict[int, int] | None = None
    ) -> list[list[int | None]]:
        """Times [arr, dep] per stop. ``holds`` gives earliest departures by stop index."""
        holds = holds or {}
        times: list[list[int | None]] = [[None, departure]]
        dep = departure
        for leg in range(len(route.legs)):
            arr = dep + self.leg_time(route, leg, stock)
            stop = route.stops[leg + 1]
            if leg + 1 == len(route.legs):
                times.append([arr, None])
                break
            dep = arr if stop.activity == "pass" else arr + stop.dwell_s
            dep = max(dep, holds.get(leg + 1, dep))
            times.append([arr, dep])
        return times

    def offset(self, route: _Route, stock: str, stop: int, event: int) -> int:
        """Time of an event (0 = arr, 1 = dep) relative to departure, without holds."""
        value = self.schedule(route, stock, 0)[stop][event]
        assert value is not None
        return value

    def boundary_time(
        self, route: _Route, stock: str, times: list[list[int | None]], leg: int, after: int
    ) -> int:
        """Derived time at the boundary after the ``after``-th section of a leg."""
        dep, arr = times[leg][1], times[leg + 1][0]
        assert dep is not None
        assert arr is not None
        return proportional_boundaries(dep, arr, self._weights(route, leg, stock))[after]


def _earliest_behind(tt: _Timetabler, leader: _Run, route: _Route, stock: str, legs: int) -> int:
    """Earliest departure on ``route`` that follows ``leader`` with block clearance.

    Covers the first ``legs`` legs of ``route``, which must not contain holds:
    every shared section must be entered only after the leader has released
    it, and every shared station track only after the leader has left it.
    """
    probe = tt.schedule(route, stock, 0)
    exits: dict[str, int] = {}
    for leg, sections in enumerate(leader.route.legs):
        for k, sid in enumerate(sections):
            exits[sid] = tt.boundary_time(leader.route, leader.stock, leader.times, leg, k + 1)
    departures = {
        stop.track: dep
        for stop, (_, dep) in zip(leader.route.stops, leader.times, strict=True)
        if stop.track is not None and dep is not None
    }
    section_gap = SECTION_MARGINS["release_s"] + SECTION_MARGINS["approach_s"]
    track_gap = TRACK_MARGINS["release_s"] + TRACK_MARGINS["approach_s"]
    earliest = 0
    for leg in range(legs):
        for k, sid in enumerate(route.legs[leg]):
            if sid in exits:
                entry = tt.boundary_time(route, stock, probe, leg, k)
                earliest = max(earliest, exits[sid] + section_gap - entry)
        track = route.stops[leg + 1].track
        arrival = probe[leg + 1][0]
        if track in departures and arrival is not None:
            earliest = max(earliest, departures[track] + track_gap - arrival)
    return earliest


def _hhmm(hour: int, minute: int = 0) -> int:
    return hour * HOUR + minute * MINUTE


def _build_runs(tt: _Timetabler) -> list[_Run]:
    runs: list[_Run] = []

    def add(
        headcode: str, category: str, stock: str, group: str, route: _Route, times: Any
    ) -> _Run:
        run = _Run(headcode, category, stock, group, route, times)
        runs.append(run)
        return run

    # Main line, every 30 minutes each way, plus a late eastbound train.
    eastbound_deps = [_hhmm(h, m) for h in range(5, 24) for m in (0, 30)] + [_hhmm(23, 48)]
    westbound_deps = [_hhmm(h, m) for h in range(5, 25) for m in (0, 30)]
    main_e = {
        d: add("2E", "passenger", "EMU4", "main", _ROUTE_2E, tt.schedule(_ROUTE_2E, "EMU4", d))
        for d in eastbound_deps
    }
    main_w = {
        d: add("2K", "passenger", "EMU4", "main", _ROUTE_2K, tt.schedule(_ROUTE_2K, "EMU4", d))
        for d in westbound_deps
    }

    # Branch: hourly 2R; westbound trains cross the 2R of the same hour at Fenwick.
    branch_e: dict[int, _Run] = {}
    branch_w: dict[int, _Run] = {}
    for h in range(5, 25):
        pattern = tt.schedule(_ROUTE_2R, "DMU2", _hhmm(h, 15))
        if h < 24:
            branch_e[h] = add("2R", "passenger", "DMU2", "branch", _ROUTE_2R, pattern)
        arr_e = pattern[3][0]
        assert arr_e is not None
        arrive_fnw = arr_e - 90
        departure = arrive_fnw - tt.offset(_ROUTE_2K_BRANCH, "DMU2", 1, 0)
        times = tt.schedule(_ROUTE_2K_BRANCH, "DMU2", departure, holds={1: arr_e + 150})
        branch_w[h] = add("2K", "passenger", "DMU2", "branch", _ROUTE_2K_BRANCH, times)

    # Freight to Ravensmoor: follow the 2R of the same hour out of Kingsbridge
    # and wait in Coldwater Loop while the westbound branch train passes.
    for h in (9, 13):
        crossing = branch_w[h].times[2][0]
        assert crossing is not None
        arrive_cdw = crossing - 150
        departure = (arrive_cdw - tt.offset(_ROUTE_6R, "FRT", 2, 0)) // TIME_GRID_S * TIME_GRID_S
        # On some seeds the 2R has not cleared the first block by then. The
        # freight then leaves the moment it has: rounding that up to the time
        # grid could make it reach the loop too late for the crossing.
        departure = max(departure, _earliest_behind(tt, branch_e[h], _ROUTE_6R, "FRT", legs=2))
        times = tt.schedule(_ROUTE_6R, "FRT", departure, holds={2: _round_up(crossing + 150)})
        add("6R", "freight", "FRT", "freight", _ROUTE_6R, times)

    # Freight from Ravensmoor: join the westbound main line behind the 2K and
    # after the 2E has crossed the diamond at Harwell.
    for h in (11, 15):
        k = main_w[_hhmm(h)]
        e = main_e[_hhmm(h)]
        k_harwell = tt.boundary_time(_ROUTE_2K, "EMU4", k.times, 0, 2)
        k_millbrook = k.times[1][0]
        e_harwell = tt.boundary_time(_ROUTE_2E, "EMU4", e.times, 1, 1)
        assert k_millbrook is not None
        target = max(k_harwell + 300, k_millbrook + 120, e_harwell + 150)
        probe = tt.schedule(_ROUTE_6K, "FRT", 0)
        offset = tt.boundary_time(_ROUTE_6K, "FRT", probe, 2, 1)
        times = tt.schedule(_ROUTE_6K, "FRT", _round_up(target - offset))
        add("6K", "freight", "FRT", "freight", _ROUTE_6K, times)

    for run in runs:
        run.tracks = [stop.track for stop in run.route.stops]
    return runs


_TERMINAL_TRACKS = {
    ("main", "KGB"): ["KGB.1", "KGB.2"],
    ("main", "EST"): ["EST.1", "EST.2"],
    ("branch", "KGB"): ["KGB.3", "KGB.4"],
    ("branch", "RVM"): ["RVM.1", "RVM.2"],
    ("freight", "KGB"): ["KGB.S1"],
    ("freight", "RVM"): ["RVM.Q"],
}


def _settle_terminals(runs: list[_Run], stock: dict[str, StockType]) -> list[tuple[_Run, _Run]]:
    """Pair arrivals with departures (turnbacks) and assign terminal tracks.

    Arrivals are matched first-in, first-out with the earliest departure that
    respects the minimum turnaround plus a two-minute buffer. Unmatched
    departures start from a prepared train; unmatched arrivals are stabled.
    Each occupation takes the track that has been free for longest, so
    occupations never overlap and platforms are used in rotation.
    """
    turnbacks: list[tuple[_Run, _Run]] = []
    for (group, station), tracks in sorted(_TERMINAL_TRACKS.items()):
        arrivals = sorted(
            (r for r in runs if r.group == group and r.route.stops[-1].station == station),
            key=lambda r: r.arrival,
        )
        departures = sorted(
            (r for r in runs if r.group == group and r.route.stops[0].station == station),
            key=lambda r: r.departure,
        )
        unmatched = list(arrivals)
        occupations: list[tuple[int, int, list[tuple[_Run, int]]]] = []
        for dep_run in departures:
            turn = stock[dep_run.stock].min_turnaround_s + 120
            match = next((a for a in unmatched if a.arrival + turn <= dep_run.departure), None)
            if match is None:
                start = dep_run.departure - PREPARATION_S[dep_run.stock]
                dep_run.times[0][0] = start
                occupations.append((start, dep_run.departure, [(dep_run, 0)]))
            else:
                unmatched.remove(match)
                turnbacks.append((match, dep_run))
                occupations.append((match.arrival, dep_run.departure, [(match, -1), (dep_run, 0)]))
        for arr_run in unmatched:
            release = arr_run.arrival + STABLING_RELEASE_S
            arr_run.times[-1][1] = release
            occupations.append((arr_run.arrival, release, [(arr_run, -1)]))

        free_from = dict.fromkeys(tracks, -(10**9))
        for start, end, users in sorted(occupations, key=lambda o: (o[0], o[1])):
            free = [t for t in tracks if free_from[t] + PLATFORM_GAP_S <= start]
            # The track free for longest; ties go to the earlier track in the list.
            track = min(free, key=lambda t: (free_from[t], tracks.index(t)), default=None)
            if track is None:
                raise RuntimeError(f"no free track at {station} for {group} at {start}")
            free_from[track] = end
            for run, index in users:
                run.tracks[index] = track
    return turnbacks


def _train_data(run: _Run, inbound: bool) -> dict[str, Any]:
    path: list[dict[str, Any]] = []
    for i, stop in enumerate(run.route.stops):
        if i > 0:
            path.extend({"kind": "section", "section": sid} for sid in run.route.legs[i - 1])
        arr, dep = run.times[i]
        if i == len(run.route.stops) - 1 and inbound:
            dep = None
        path.append(
            {
                "kind": "call",
                "id": f"c{i + 1}",
                "track": run.tracks[i],
                "activity": stop.activity,
                "arr": arr,
                "dep": dep,
                "min_dwell_s": stop.min_dwell_s,
            }
        )
    return {"headcode": run.headcode, "category": run.category, "stock": run.stock, "path": path}


def _number_headcodes(runs: list[_Run]) -> None:
    counters: dict[str, int] = {"2E": 0, "2K": 0, "2K-branch": 50, "2R": 0, "6R": 0, "6K": 0}
    for run in sorted(runs, key=lambda r: (r.departure, r.headcode, r.group)):
        key = "2K-branch" if run.headcode == "2K" and run.group == "branch" else run.headcode
        counters[key] += 1
        run.headcode = f"{run.headcode}{counters[key]:02d}"


def generate_regional(seed: int = 1) -> Scenario:
    """Generate the regional scenario for ``seed``. Deterministic for every seed."""
    rng = SplitMix64(seed)
    infrastructure = _build_infrastructure(rng)
    sections = {sid: Section.model_validate(s) for sid, s in infrastructure["sections"].items()}
    stock = {sid: StockType.model_validate(s) for sid, s in _STOCK.items()}

    runs = _build_runs(_Timetabler(sections, stock))
    turnback_pairs = _settle_terminals(runs, stock)
    _number_headcodes(runs)

    inbound_runs = {id(inbound) for inbound, _ in turnback_pairs}
    trains = {run.train_id: _train_data(run, id(run) in inbound_runs) for run in runs}
    turnbacks = {
        f"TB.{inbound.train_id}": {"inbound": inbound.train_id, "outbound": outbound.train_id}
        for inbound, outbound in turnback_pairs
    }
    data = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "horizon": {"start": HORIZON[0], "end": HORIZON[1]},
        "infrastructure": infrastructure,
        "stock_types": _STOCK,
        "trains": trains,
        "turnbacks": turnbacks,
        "disruptions": {},
    }
    return validate_data(data)
