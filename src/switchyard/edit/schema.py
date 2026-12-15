"""Strict schema of edit batches (docs/edits.md).

An edit batch is a list of typed domain operations applied atomically to one
scenario document. Like documents, batches are parsed strictly from their raw
bytes: unknown fields are rejected and no value is coerced.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from switchyard.model.schema import (
    Activity,
    Disruption,
    Duration,
    Id,
    PathElement,
    Text,
    Time,
)

MAX_OPERATIONS = 10_000
MAX_SHIFT_S = 86_400


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class SetTimes(_Strict):
    """Set a call's stored arrival and departure exactly."""

    op: Literal["set_times"]
    train: Id
    call: Id
    arr: Time | None
    dep: Time | None


class Shift(_Strict):
    """Move one event of a call and every later stored event of the train."""

    op: Literal["shift"]
    train: Id
    from_call: Id
    from_event: Literal["arr", "dep"]
    delta_s: Annotated[int, Field(ge=-MAX_SHIFT_S, le=MAX_SHIFT_S)]


class SetTrack(_Strict):
    op: Literal["set_track"]
    train: Id
    call: Id
    track: Id


class SetActivity(_Strict):
    op: Literal["set_activity"]
    train: Id
    call: Id
    activity: Activity
    min_dwell_s: Duration


class ReplaceSegment(_Strict):
    """Replace the path elements strictly between two calls of a train."""

    op: Literal["replace_segment"]
    train: Id
    from_call: Id
    to_call: Id
    elements: Annotated[tuple[PathElement, ...], Field(min_length=1, max_length=1_000)]


class AddTurnback(_Strict):
    """Join two trains by a turnback, eliding the two endpoint events."""

    op: Literal["add_turnback"]
    id: Id
    inbound: Id
    outbound: Id


class RemoveTurnback(_Strict):
    """Remove a turnback, restoring the elided events (docs/rules.md §7.4)."""

    op: Literal["remove_turnback"]
    id: Id


class PutDisruption(_Strict):
    """Add a disruption, or replace the one with the same id."""

    op: Literal["put_disruption"]
    id: Id
    disruption: Disruption


class RemoveDisruption(_Strict):
    op: Literal["remove_disruption"]
    id: Id


Operation = Annotated[
    SetTimes
    | Shift
    | SetTrack
    | SetActivity
    | ReplaceSegment
    | AddTurnback
    | RemoveTurnback
    | PutDisruption
    | RemoveDisruption,
    Field(discriminator="op"),
]


class EditBatch(_Strict):
    """Operations applied together, all or nothing."""

    label: Text
    operations: Annotated[tuple[Operation, ...], Field(min_length=1, max_length=MAX_OPERATIONS)]


class EditRequest(EditBatch):
    """An edit batch for a stored scenario, based on its head revision."""

    base_rev: Annotated[int, Field(ge=1)]


class RevisionRequest(_Strict):
    """Undo or redo, based on the scenario's head revision."""

    base_rev: Annotated[int, Field(ge=1)]
