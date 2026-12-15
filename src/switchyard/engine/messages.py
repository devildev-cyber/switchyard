"""Human-readable messages for validation results."""

from __future__ import annotations

from switchyard.engine.result import Conflict, CoverageItem, Finding
from switchyard.model.schema import Infrastructure
from switchyard.model.timefmt import format_time

_FINDING_TEXT = {
    "PATH_DISCONNECTED": "no connection joins these path elements",
    "INVALID_SECTION_TRAVERSAL": "section entered and left through the same end",
    "DIRECTION_NOT_PERMITTED": "traversal direction not permitted",
    "TRAIN_TOO_LONG": "train longer than the usable track length",
    "PLATFORM_REQUIRED": "passenger stop at a track without a platform",
    "PLATFORM_TOO_SHORT": "train longer than the platform",
    "TURNBACK_TRACK_MISMATCH": "turnback forms the outbound train on another track",
    "CLOSED_RESOURCE": "occupation during a closure",
    "OUTSIDE_HORIZON": "event outside the scenario horizon",
    "INVALID_INTERVAL": "element left before it is entered",
    "MIN_RUNNING_TIME": "running time below the minimum",
    "MIN_DWELL": "dwell below the minimum",
    "MIN_REVERSAL": "reversal time below the minimum",
    "MIN_TURNAROUND": "turnaround time below the minimum",
    "BEFORE_RELEASE": "event earlier than the delay allows",
}

_UNITS = {"TRAIN_TOO_LONG": "m", "PLATFORM_TOO_SHORT": "m"}


def finding_message(finding: Finding) -> str:
    text = _FINDING_TEXT.get(finding.code, finding.code)
    if finding.deficit_s is not None:
        unit = _UNITS.get(finding.code, "s")
        text += f" by {finding.deficit_s} {unit}"
    return text


def coverage_message(item: CoverageItem) -> str:
    if item.code == "UNCHECKED_CONNECTION":
        return "zones not checked: no connection joins these path elements"
    return "direction unknown: checked with the reversal margin against all other trains"


def conflict_message(conflict: Conflict, infra: Infrastructure) -> str:
    label = conflict.resource_id
    if conflict.resource_kind == "section":
        label = infra.sections[conflict.resource_id].label
    elif conflict.resource_kind == "station_track":
        track = infra.station_tracks[conflict.resource_id]
        label = f"{infra.locations[track.location].name} {track.label}"
    elif conflict.resource_kind == "zone":
        label = infra.zones[conflict.resource_id].label
    return (
        f"{conflict.kind.lower().replace('_', ' ')} on {label}: "
        f"{conflict.second.train} needs {conflict.deficit_s} s more after "
        f"{conflict.first.train} (blocked until "
        f"{format_time(conflict.first_interval[1] + conflict.gap_s)})"
    )
