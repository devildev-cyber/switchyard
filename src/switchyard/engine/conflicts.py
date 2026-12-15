"""Conflict detection and classification (docs/rules.md §6).

Visits are bucketed by resource and swept in order of blocking start. A visit
leaves the active set once ``end + max_gap ≤ start`` of the current visit: no
later visit can then conflict with it, because later visits start no earlier
and every pair gap on the resource is at most ``max_gap``. Every remaining
active visit is compared with the exact pair rule.
"""

from __future__ import annotations

from collections.abc import Iterable

from switchyard.engine.compile import Visit
from switchyard.engine.result import Conflict, Side, position_order
from switchyard.model.schema import Infrastructure


def pair_gap(p: Visit, q: Visit, infra: Infrastructure) -> int:
    """§6.1: the extra separation required between two visits on one resource."""
    if p.resource_kind != "section":
        return 0
    known = ("ab", "ba")
    if p.orientation in known and q.orientation == p.orientation:
        return 0
    return infra.sections[p.resource_id].reversal_s


def classify(p: Visit, q: Visit, infra: Infrastructure) -> str:
    """§6.4: the kind of a conflicting pair, first applicable row."""
    if p.chain == q.chain:
        return "SELF_REOCCUPATION"
    if p.resource_kind == "section":
        known = ("ab", "ba")
        if p.orientation in known and q.orientation in known:
            if p.orientation != q.orientation:
                return "OPPOSING_MOVEMENT"
            if (p.t_in - q.t_in) * (p.t_out - q.t_out) < 0:
                return "INVALID_OVERTAKING"
        return "HEADWAY"
    if p.resource_kind == "station_track":
        if infra.station_tracks[p.resource_id].platform is not None:
            return "PLATFORM_OCCUPATION"
        return "TRACK_OCCUPATION"
    return "ROUTE_CONFLICT"


def detect_conflicts(visits: Iterable[Visit], infra: Infrastructure) -> list[Conflict]:
    buckets: dict[tuple[str, str], list[Visit]] = {}
    for visit in visits:
        buckets.setdefault((visit.resource_kind, visit.resource_id), []).append(visit)

    conflicts: list[Conflict] = []
    for (kind, rid), bucket in buckets.items():
        max_gap = infra.sections[rid].reversal_s if kind == "section" else 0
        bucket.sort(key=_scheduled_order)
        active: list[Visit] = []
        for visit in bucket:
            active = [a for a in active if a.end + max_gap > visit.start]
            for other in active:
                gap = pair_gap(other, visit, infra)
                # `other` starts no later than `visit`, so the pair is clear
                # exactly when other.end + gap <= visit.start (§6.1).
                if other.end + gap > visit.start:
                    conflicts.append(_conflict(other, visit, gap, infra))
            active.append(visit)
    return conflicts


def _scheduled_order(visit: Visit) -> tuple[int, str, int]:
    """§6.5: (B.start, train, position order)."""
    return (visit.start, visit.id.train, position_order(visit.id.position))


def _conflict(first: Visit, second: Visit, gap: int, infra: Infrastructure) -> Conflict:
    return Conflict(
        kind=classify(first, second, infra),
        resource_kind=first.resource_kind,
        resource_id=first.resource_id,
        first=Side(first.id.train, first.id.position, first.occurrence),
        first_interval=(first.start, first.end),
        second=Side(second.id.train, second.id.position, second.occurrence),
        second_interval=(second.start, second.end),
        gap_s=gap,
        deficit_s=first.end + gap - second.start,
    )
