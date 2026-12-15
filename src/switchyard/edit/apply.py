"""Pure application of edit batches (docs/edits.md).

``apply_batch`` never changes its input. It applies every operation, in
order, to a private plain-JSON copy of the document and validates the result
structurally. Any failure rejects the whole batch.
"""

from __future__ import annotations

from typing import Any

from switchyard.edit.schema import (
    AddTurnback,
    EditBatch,
    Operation,
    PutDisruption,
    RemoveDisruption,
    RemoveTurnback,
    ReplaceSegment,
    SetActivity,
    SetTimes,
    SetTrack,
    Shift,
)
from switchyard.model import InvalidDocument, Issue, Scenario, document_data, validate_data
from switchyard.model.issues import json_pointer
from switchyard.model.schema import TIME_MAX_S

Data = dict[str, Any]


class EditRejected(Exception):
    """A batch that cannot be applied. Nothing has been changed."""

    def __init__(self, issues: list[Issue], layer: str) -> None:
        self.issues = issues
        self.layer = layer  # "operation" or "document"
        first = issues[0]
        super().__init__(f"{first.code} at {first.pointer}: {first.message}")


class _OperationError(Exception):
    def __init__(self, code: str, field: str | None, message: str) -> None:
        self.code, self.field, self.message = code, field, message


def apply_batch(scenario: Scenario, batch: EditBatch) -> Scenario:
    """The scenario that results from ``batch``. Raises EditRejected."""
    data = document_data(scenario)
    for index, operation in enumerate(batch.operations):
        try:
            _APPLY[type(operation)](data, operation)
        except _OperationError as exc:
            pointer = json_pointer("operations", index, *([exc.field] if exc.field else []))
            raise EditRejected([Issue(exc.code, pointer, exc.message)], "operation") from None
    try:
        return validate_data(data)
    except InvalidDocument as exc:
        raise EditRejected(list(exc.issues), "document") from None


# --- lookups -----------------------------------------------------------------------


def _train(data: Data, train: str, field: str = "train") -> Data:
    trains: Data = data["trains"]
    if train not in trains:
        raise _OperationError("edit.unknown_train", field, f"no train {train!r}")
    result: Data = trains[train]
    return result


def _call_index(data: Data, train: str, call: str, field: str = "call") -> int:
    for index, element in enumerate(_train(data, train)["path"]):
        if element["kind"] == "call" and element["id"] == call:
            return index
    raise _OperationError("edit.unknown_call", field, f"train {train!r} has no call {call!r}")


def _check_time(value: int, field: str) -> int:
    if not 0 <= value <= TIME_MAX_S:
        raise _OperationError(
            "edit.time_range",
            field,
            f"the operation moves a time to {value}, outside 0–{TIME_MAX_S}",
        )
    return value


# --- operations ----------------------------------------------------------------------


def _set_times(data: Data, op: SetTimes) -> None:
    element = _train(data, op.train)["path"][_call_index(data, op.train, op.call)]
    element["arr"], element["dep"] = op.arr, op.dep


def _shift(data: Data, op: Shift) -> None:
    path = _train(data, op.train)["path"]
    start = _call_index(data, op.train, op.from_call, "from_call")
    for index in range(start, len(path)):
        element = path[index]
        if element["kind"] != "call":
            continue
        for event in ("arr", "dep"):
            if index == start and op.from_event == "dep" and event == "arr":
                continue
            if element[event] is not None:
                element[event] = _check_time(element[event] + op.delta_s, "delta_s")


def _location(data: Data, track: str) -> str | None:
    """The location of a station track, or None for an unknown track (a structural
    error that the document layer reports)."""
    tracks: Data = data["infrastructure"]["station_tracks"]
    return tracks[track]["location"] if track in tracks else None


def _set_track(data: Data, op: SetTrack) -> None:
    element = _train(data, op.train)["path"][_call_index(data, op.train, op.call)]
    if element["activity"] == "passenger":
        old, new = _location(data, element["track"]), _location(data, op.track)
        if new is not None and new != old:
            raise _OperationError(
                "edit.stop_removed",
                "track",
                f"passenger stop {op.call!r} must stay at {old!r}; {op.track!r} is at {new!r}",
            )
    element["track"] = op.track


def _set_activity(data: Data, op: SetActivity) -> None:
    element = _train(data, op.train)["path"][_call_index(data, op.train, op.call)]
    if element["activity"] == "passenger" and op.activity != "passenger":
        raise _OperationError(
            "edit.stop_removed",
            "activity",
            f"passenger stop {op.call!r} cannot become {op.activity!r}; "
            "cancelling stops is not an edit",
        )
    element["activity"], element["min_dwell_s"] = op.activity, op.min_dwell_s


def _replace_segment(data: Data, op: ReplaceSegment) -> None:
    path = _train(data, op.train)["path"]
    start = _call_index(data, op.train, op.from_call, "from_call")
    end = _call_index(data, op.train, op.to_call, "to_call")
    if end <= start:
        raise _OperationError(
            "edit.call_order", "to_call", f"{op.to_call!r} does not follow {op.from_call!r}"
        )
    elements = [e.model_dump(mode="json") for e in op.elements]
    # Rerouting keeps every passenger stop between the two calls: same call id,
    # same location, still a passenger stop, in the same order.
    kept = {e["id"]: (i, e) for i, e in enumerate(elements) if e["kind"] == "call"}
    previous = -1
    for old in path[start + 1 : end]:
        if old["kind"] != "call" or old["activity"] != "passenger":
            continue
        index, new = kept.get(old["id"], (-1, None))
        place = _location(data, old["track"])
        if (
            new is None
            or new["activity"] != "passenger"
            or _location(data, new["track"]) not in (place, None)
            or index < previous
        ):
            raise _OperationError(
                "edit.stop_removed",
                "elements",
                f"the new route must keep passenger stop {old['id']!r} at {place!r}, in order",
            )
        previous = index
    path[start + 1 : end] = elements


def _add_turnback(data: Data, op: AddTurnback) -> None:
    if op.id in data["turnbacks"]:
        raise _OperationError("edit.duplicate_id", "id", f"turnback {op.id!r} exists")
    inbound = _train(data, op.inbound, "inbound")["path"]
    outbound = _train(data, op.outbound, "outbound")["path"]
    data["turnbacks"][op.id] = {"inbound": op.inbound, "outbound": op.outbound}
    # The outbound train's departure and the inbound train's arrival now
    # define both endpoint events (docs/rules.md §7.2).
    inbound[-1]["dep"] = None
    outbound[0]["arr"] = None


def _remove_turnback(data: Data, op: RemoveTurnback) -> None:
    if op.id not in data["turnbacks"]:
        raise _OperationError("edit.unknown_turnback", "id", f"no turnback {op.id!r}")
    turnback = data["turnbacks"].pop(op.id)
    last = data["trains"][turnback["inbound"]]["path"][-1]
    first = data["trains"][turnback["outbound"]]["path"][0]
    last["dep"], first["arr"] = first["dep"], last["arr"]


def _put_disruption(data: Data, op: PutDisruption) -> None:
    data["disruptions"][op.id] = op.disruption.model_dump(mode="json")


def _remove_disruption(data: Data, op: RemoveDisruption) -> None:
    if op.id not in data["disruptions"]:
        raise _OperationError("edit.unknown_disruption", "id", f"no disruption {op.id!r}")
    del data["disruptions"][op.id]


_APPLY: dict[type[Operation], Any] = {
    SetTimes: _set_times,
    Shift: _shift,
    SetTrack: _set_track,
    SetActivity: _set_activity,
    ReplaceSegment: _replace_segment,
    AddTurnback: _add_turnback,
    RemoveTurnback: _remove_turnback,
    PutDisruption: _put_disruption,
    RemoveDisruption: _remove_disruption,
}
