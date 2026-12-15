"""Request and response shapes of the local API.

Requests are parsed strictly from the raw body (``parse_model``), never by
the web framework. Responses are built by the domain packages as plain JSON;
these models describe them for the OpenAPI document and the generated
TypeScript types, and the tests check every response against them.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StringConstraints

from switchyard.edit import EditRequest, Operation, RevisionRequest
from switchyard.model.schema import (
    Activity,
    PathElement,
    ResourceKind,
    Text,
    TrainCategory,
)

Description = Annotated[str, StringConstraints(max_length=2000)]
Rev = Annotated[int, Field(ge=1)]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


# --- requests ------------------------------------------------------------------------


class DocumentSource(_Strict):
    """Import a scenario document. It is validated like ``switchyard check``."""

    kind: Literal["document"]
    document: dict[str, Any]


class SampleSource(_Strict):
    """Generate a deterministic synthetic scenario."""

    kind: Literal["sample"]
    generator: Literal["regional"]
    seed: Annotated[int, Field(ge=0, le=2**63 - 1)]


class CreateScenarioRequest(_Strict):
    name: Text
    description: Description = ""
    source: Annotated[DocumentSource | SampleSource, Field(discriminator="kind")]


class BranchRequest(_Strict):
    """Branch from ``rev`` of the scenario, or from its head when ``rev`` is null."""

    rev: Rev | None = None
    name: Text
    description: Description = ""


class RenameRequest(_Strict):
    name: Text
    description: Description = ""


class RetimeRequest(_Strict):
    """A timetable CSV to turn into an edit request based on ``base_rev``.

    ``csv`` may contain tabs and line breaks. Nothing is committed.
    """

    base_rev: Rev
    label: Text
    csv: str = Field(description="CSV text with at least train, call, arr and dep columns")


REQUEST_MODELS: tuple[type[BaseModel], ...] = (
    CreateScenarioRequest,
    BranchRequest,
    RenameRequest,
    EditRequest,
    RevisionRequest,
    RetimeRequest,
)


# --- responses: problems -------------------------------------------------------------


class ProblemIssue(_Strict):
    code: str
    pointer: str | None = Field(description="JSON Pointer into the request body")
    parameter: str | None = Field(description="Query or path parameter")
    message: str


class Problem(_Strict):
    """RFC 9457 problem details."""

    type: str
    title: str
    status: int
    detail: str
    errors: list[ProblemIssue]
    layer: Literal["operation", "document"] | None = Field(
        default=None, description="Edit rejections: where the batch failed"
    )
    head_rev: int | None = Field(default=None, description="Stale revisions: the current head")


# --- responses: scenarios and revisions ------------------------------------------------


class Meta(_Strict):
    engine_version: str
    rules_version: int
    format_version: int
    store_schema_version: int


class Origin(_Strict):
    scenario_id: int
    rev: int


class StackState(_Strict):
    available: bool
    target_rev: int | None


class ScenarioInfo(_Strict):
    id: int
    name: str
    description: str
    created_at: str
    origin: Origin | None
    head_rev: int
    head_hash: str
    undo: StackState
    redo: StackState


class Revision(_Strict):
    rev: int
    kind: Literal["create", "import", "branch", "edit", "undo", "redo"]
    target_rev: int | None
    summary: str
    created_at: str
    document_hash: str
    engine_version: str
    operations: int | None


class History(_Strict):
    scenario: ScenarioInfo
    revisions: list[Revision]


class RecordedBatch(_Strict):
    label: str
    operations: list[Operation]


class Commit(_Strict):
    scenario_id: int
    rev: int
    kind: Literal["create", "import", "branch", "edit", "undo", "redo"]
    document_hash: str


# --- responses: validation -----------------------------------------------------------


class Resource(_Strict):
    kind: ResourceKind
    id: str


class ConflictSide(_Strict):
    train: str
    position: str
    occurrence: int
    services: list[str] = Field(description="Both trains of a merged turnback occupation")


class ConflictItem(_Strict):
    key: str
    kind: str
    resource: Resource
    first: ConflictSide
    first_interval: list[int]
    second: ConflictSide
    second_interval: list[int]
    gap_s: int
    deficit_s: int
    message: str


class FindingItem(_Strict):
    code: str
    train: str | None
    position: str | None
    event: Literal["arr", "dep"] | None
    ref: str | None
    deficit: int | None
    unit: Literal["s", "m"] | None = Field(description="s for timing rules, m for lengths")
    message: str
    services: list[str]


class CoverageEntry(_Strict):
    code: Literal["UNCHECKED_CONNECTION", "UNCHECKED_DIRECTION"]
    train: str
    position: str
    message: str


class ValidationReport(_Strict):
    document_hash: str
    engine_version: str
    rules_version: int
    verdict: Literal["FEASIBLE", "CONFLICTED", "INCOMPLETE"]
    conflicts: list[ConflictItem]
    findings: list[FindingItem]
    coverage: list[CoverageEntry]


class ValidationOk(_Strict):
    status: Literal["ok"]
    report: ValidationReport


class ValidationFailed(_Strict):
    """Validation of a committed revision failed. The revision is still stored."""

    status: Literal["failed"]
    detail: str


class CommitResult(_Strict):
    """A committed revision, then the outcome of validating it, reported separately."""

    committed: Commit
    validation: Annotated[ValidationOk | ValidationFailed, Field(discriminator="status")]


# --- responses: comparison -----------------------------------------------------------


class ComparedEnd(_Strict):
    document_hash: str
    verdict: Literal["FEASIBLE", "CONFLICTED", "INCOMPLETE"]


class TrainChanges(_Strict):
    added: list[str]
    removed: list[str]
    path_changed: list[str]
    changed: list[str]


class CallChanged(_Strict):
    train: str
    call: str
    arr_delta_s: int | None
    dep_delta_s: int | None
    track: list[str] | None
    activity: list[Activity] | None


class CallAdded(_Strict):
    train: str
    call: str
    added: Literal[True]


class CallRemoved(_Strict):
    train: str
    call: str
    removed: Literal[True]


class TrainDelay(_Strict):
    train: str
    delta_s: int


class DestinationDelay(_Strict):
    per_train: list[TrainDelay]
    trains_delayed: int
    total_s: int
    max_s: int


class PassengerArrivalDelay(_Strict):
    calls_delayed: int
    total_s: int
    max_s: int


class ConflictRef(_Strict):
    key: str
    kind: str


class PersistingConflict(_Strict):
    key: str
    kind: str
    deficit_delta_s: int


class ConflictChanges(_Strict):
    resolved: list[ConflictRef]
    introduced: list[ConflictRef]
    persisting: list[PersistingConflict]


class FindingCounts(_Strict):
    a: dict[str, int]
    b: dict[str, int]


class EntityChanges(_Strict):
    added: list[str]
    removed: list[str]
    changed: list[str]


class Comparison(_Strict):
    a: ComparedEnd
    b: ComparedEnd
    trains: TrainChanges
    calls: list[CallChanged | CallAdded | CallRemoved]
    destination_delay: DestinationDelay
    passenger_arrival_delay: PassengerArrivalDelay
    conflicts: ConflictChanges
    findings: FindingCounts
    infrastructure: dict[str, EntityChanges]
    stock_types: EntityChanges
    turnbacks: EntityChanges
    disruptions: EntityChanges


# --- responses: views ----------------------------------------------------------------


class ConflictMark(_Strict):
    key: str
    kind: str
    resource: Resource
    trains: list[str]
    window: list[int]


class CorridorPointView(_Strict):
    location: str
    name: str
    chainage_m: int


class CorridorView(_Strict):
    id: str
    name: str
    points: list[CorridorPointView]


class CallMark(_Strict):
    """A call at a corridor location: stored times (null where elided) and derived ones."""

    call: str
    position: str
    activity: Activity
    track: str
    location: str
    chainage: int
    arr: int | None
    dep: int | None
    t_in: int
    t_out: int


class TrainLine(_Strict):
    train: str
    headcode: str
    category: TrainCategory
    runs: list[list[list[int]]] = Field(description="Polylines of [time, chainage] points")
    calls: list[CallMark]


class Block(_Strict):
    train: str
    position: str
    services: list[str]
    resource: Resource
    core: list[int]
    blocking: list[int]
    chainage: list[int]


class DisruptionMark(_Strict):
    id: str
    kind: Literal["closure", "speed_restriction"]
    resource: Resource
    window: list[int]
    chainage: list[int]


class CorridorConflict(ConflictMark):
    chainage: list[int]


class TimeDistanceView(_Strict):
    document_hash: str
    corridor: CorridorView
    horizon: list[int]
    trains: list[TrainLine]
    blocks: list[Block]
    disruptions: list[DisruptionMark]
    conflicts: list[CorridorConflict]


class Bar(_Strict):
    train: str
    position: str
    call: str | None = Field(description="The call, for a visit to a station track")
    occurrence: int
    services: list[str]
    core: list[int]
    blocking: list[int]


class OccupationRow(_Strict):
    kind: ResourceKind
    id: str
    label: str
    location: str | None
    bars: list[Bar]
    conflicts: list[ConflictMark]


class OccupationView(_Strict):
    document_hash: str
    horizon: list[int]
    rows: list[OccupationRow]


# --- responses: options and previews --------------------------------------------------


class TrackOption(_Strict):
    track: str
    label: str
    current: bool
    connected_before: bool
    connected_after: bool
    direction_permitted: bool
    length_ok: bool
    platform_ok: bool | None
    suitable: bool


class PathOption(_Strict):
    elements: list[PathElement]
    current: bool
    stops: list[str] = Field(description="Passenger stops on the way, kept at their stations")
    sections: int
    minimum_running_s: int
    available_s: int
    fits: bool
    via: list[str]


class PreviewResult(_Strict):
    """What an edit batch would produce, computed by the commit pipeline without writing."""

    base_rev: int
    document_hash: str
    validation: ValidationReport
    comparison: Comparison
    time_distance: TimeDistanceView | None = None
    occupation: OccupationView | None = None


class ScenarioList(RootModel[list[ScenarioInfo]]):
    pass


class TrackOptions(RootModel[list[TrackOption]]):
    pass


class PathOptions(RootModel[list[PathOption]]):
    pass
