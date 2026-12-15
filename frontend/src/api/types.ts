// Generated from openapi.json by scripts/gen_api.py. Do not edit.

/** Join two trains by a turnback, eliding the two endpoint events. */
export interface AddTurnback {
  op: "add_turnback";
  id: string;
  inbound: string;
  outbound: string;
}

export interface Bar {
  train: string;
  position: string;
  /** The call, for a visit to a station track */
  call: string | null;
  occurrence: number;
  services: string[];
  core: number[];
  blocking: number[];
}

export interface Block {
  train: string;
  position: string;
  services: string[];
  resource: Resource;
  core: number[];
  blocking: number[];
  chainage: number[];
}

/** Branch from ``rev`` of the scenario, or from its head when ``rev`` is null. */
export interface BranchRequest {
  rev?: number | null;
  name: string;
  description?: string;
}

export interface CallAdded {
  train: string;
  call: string;
  added: true;
}

export interface CallChanged {
  train: string;
  call: string;
  arr_delta_s: number | null;
  dep_delta_s: number | null;
  track: string[] | null;
  activity: ("passenger" | "operational" | "pass")[] | null;
}

export interface CallElement {
  kind: "call";
  id: string;
  track: string;
  activity: "passenger" | "operational" | "pass";
  arr: number | null;
  dep: number | null;
  min_dwell_s: number;
}

/** A call at a corridor location: stored times (null where elided) and derived ones. */
export interface CallMark {
  call: string;
  position: string;
  activity: "passenger" | "operational" | "pass";
  track: string;
  location: string;
  chainage: number;
  arr: number | null;
  dep: number | null;
  t_in: number;
  t_out: number;
}

export interface CallRemoved {
  train: string;
  call: string;
  removed: true;
}

export interface Closure {
  kind: "closure";
  resource: ResourceRef;
  window: Window;
}

export interface Commit {
  scenario_id: number;
  rev: number;
  kind: "create" | "import" | "branch" | "edit" | "undo" | "redo";
  document_hash: string;
}

/** A committed revision, then the outcome of validating it, reported separately. */
export interface CommitResult {
  committed: Commit;
  validation: ValidationOk | ValidationFailed;
}

export interface ComparedEnd {
  document_hash: string;
  verdict: "FEASIBLE" | "CONFLICTED" | "INCOMPLETE";
}

export interface Comparison {
  a: ComparedEnd;
  b: ComparedEnd;
  trains: TrainChanges;
  calls: (CallChanged | CallAdded | CallRemoved)[];
  destination_delay: DestinationDelay;
  passenger_arrival_delay: PassengerArrivalDelay;
  conflicts: ConflictChanges;
  findings: FindingCounts;
  infrastructure: Record<string, EntityChanges>;
  stock_types: EntityChanges;
  turnbacks: EntityChanges;
  disruptions: EntityChanges;
}

export interface ConflictChanges {
  resolved: ConflictRef[];
  introduced: ConflictRef[];
  persisting: PersistingConflict[];
}

export interface ConflictItem {
  key: string;
  kind: string;
  resource: Resource;
  first: ConflictSide;
  first_interval: number[];
  second: ConflictSide;
  second_interval: number[];
  gap_s: number;
  deficit_s: number;
  message: string;
}

export interface ConflictMark {
  key: string;
  kind: string;
  resource: Resource;
  trains: string[];
  window: number[];
}

export interface ConflictRef {
  key: string;
  kind: string;
}

export interface ConflictSide {
  train: string;
  position: string;
  occurrence: number;
  /** Both trains of a merged turnback occupation */
  services: string[];
}

export interface Connection {
  location: string;
  ends: ElementEnd[];
  zones: string[];
  approach_s: number;
  release_s: number;
}

export interface Corridor {
  name: string;
  points: CorridorPoint[];
}

export interface CorridorConflict {
  key: string;
  kind: string;
  resource: Resource;
  trains: string[];
  window: number[];
  chainage: number[];
}

export interface CorridorPoint {
  location: string;
  chainage_m: number;
}

export interface CorridorPointView {
  location: string;
  name: string;
  chainage_m: number;
}

export interface CorridorView {
  id: string;
  name: string;
  points: CorridorPointView[];
}

export interface CoverageEntry {
  code: "UNCHECKED_CONNECTION" | "UNCHECKED_DIRECTION";
  train: string;
  position: string;
  message: string;
}

export interface CreateScenarioRequest {
  name: string;
  description?: string;
  source: DocumentSource | SampleSource;
}

export interface Delay {
  kind: "delay";
  train: string;
  call: string;
  event: "arr" | "dep";
  not_before: number;
}

export interface DestinationDelay {
  per_train: TrainDelay[];
  trains_delayed: number;
  total_s: number;
  max_s: number;
}

export interface DisruptionMark {
  id: string;
  kind: "closure" | "speed_restriction";
  resource: Resource;
  window: number[];
  chainage: number[];
}

/** Import a scenario document. It is validated like ``switchyard check``. */
export interface DocumentSource {
  kind: "document";
  document: Record<string, unknown>;
}

/** An edit batch for a stored scenario, based on its head revision. */
export interface EditRequest {
  label: string;
  operations: (SetTimes | Shift | SetTrack | SetActivity | ReplaceSegment | AddTurnback | RemoveTurnback | PutDisruption | RemoveDisruption)[];
  base_rev: number;
}

export interface ElementEnd {
  kind: "section" | "station_track";
  id: string;
  end: "a" | "b";
}

export interface EntityChanges {
  added: string[];
  removed: string[];
  changed: string[];
}

export interface FindingCounts {
  a: Record<string, number>;
  b: Record<string, number>;
}

export interface FindingItem {
  code: string;
  train: string | null;
  position: string | null;
  event: "arr" | "dep" | null;
  ref: string | null;
  deficit: number | null;
  /** s for timing rules, m for lengths */
  unit: "s" | "m" | null;
  message: string;
  services: string[];
}

export interface History {
  scenario: ScenarioInfo;
  revisions: Revision[];
}

export interface Horizon {
  start: number;
  end: number;
}

export interface Infrastructure {
  locations: Record<string, Location>;
  station_tracks: Record<string, StationTrack>;
  sections: Record<string, Section>;
  zones: Record<string, Zone>;
  connections: Record<string, Connection>;
  corridors: Record<string, Corridor>;
}

export interface Location {
  name: string;
  kind: "station" | "halt" | "loop" | "junction" | "block_post";
  schematic: SchematicPoint;
}

export interface Meta {
  engine_version: string;
  rules_version: number;
  format_version: number;
  store_schema_version: number;
}

export interface OccupationRow {
  kind: "section" | "station_track" | "zone";
  id: string;
  label: string;
  location: string | null;
  bars: Bar[];
  conflicts: ConflictMark[];
}

export interface OccupationView {
  document_hash: string;
  horizon: number[];
  rows: OccupationRow[];
}

export interface Origin {
  scenario_id: number;
  rev: number;
}

export interface PassengerArrivalDelay {
  calls_delayed: number;
  total_s: number;
  max_s: number;
}

export interface PathOption {
  elements: (CallElement | SectionElement)[];
  current: boolean;
  /** Passenger stops on the way, kept at their stations */
  stops: string[];
  sections: number;
  minimum_running_s: number;
  available_s: number;
  fits: boolean;
  via: string[];
}

export type PathOptions = PathOption[];

export interface PersistingConflict {
  key: string;
  kind: string;
  deficit_delta_s: number;
}

export interface Platform {
  label: string;
  length_m: number;
}

/** What an edit batch would produce, computed by the commit pipeline without writing. */
export interface PreviewResult {
  base_rev: number;
  document_hash: string;
  validation: ValidationReport;
  comparison: Comparison;
  time_distance?: TimeDistanceView | null;
  occupation?: OccupationView | null;
}

/** RFC 9457 problem details. */
export interface Problem {
  type: string;
  title: string;
  status: number;
  detail: string;
  errors: ProblemIssue[];
  /** Edit rejections: where the batch failed */
  layer?: "operation" | "document" | null;
  /** Stale revisions: the current head */
  head_rev?: number | null;
}

export interface ProblemIssue {
  code: string;
  /** JSON Pointer into the request body */
  pointer: string | null;
  /** Query or path parameter */
  parameter: string | null;
  message: string;
}

/** Add a disruption, or replace the one with the same id. */
export interface PutDisruption {
  op: "put_disruption";
  id: string;
  disruption: Closure | SpeedRestriction | Delay;
}

export interface RecordedBatch {
  label: string;
  operations: (SetTimes | Shift | SetTrack | SetActivity | ReplaceSegment | AddTurnback | RemoveTurnback | PutDisruption | RemoveDisruption)[];
}

export interface RemoveDisruption {
  op: "remove_disruption";
  id: string;
}

/** Remove a turnback, restoring the elided events (docs/rules.md §7.4). */
export interface RemoveTurnback {
  op: "remove_turnback";
  id: string;
}

export interface RenameRequest {
  name: string;
  description?: string;
}

/** Replace the path elements strictly between two calls of a train. */
export interface ReplaceSegment {
  op: "replace_segment";
  train: string;
  from_call: string;
  to_call: string;
  elements: (CallElement | SectionElement)[];
}

export interface Resource {
  kind: "section" | "station_track" | "zone";
  id: string;
}

export interface ResourceRef {
  kind: "section" | "station_track" | "zone";
  id: string;
}

/**
 * A timetable CSV to turn into an edit request based on ``base_rev``.
 *
 * ``csv`` may contain tabs and line breaks. Nothing is committed.
 */
export interface RetimeRequest {
  base_rev: number;
  label: string;
  /** CSV text with at least train, call, arr and dep columns */
  csv: string;
}

export interface Revision {
  rev: number;
  kind: "create" | "import" | "branch" | "edit" | "undo" | "redo";
  target_rev: number | null;
  summary: string;
  created_at: string;
  document_hash: string;
  engine_version: string;
  operations: number | null;
}

/** Undo or redo, based on the scenario's head revision. */
export interface RevisionRequest {
  base_rev: number;
}

/** Generate a deterministic synthetic scenario. */
export interface SampleSource {
  kind: "sample";
  generator: "regional";
  seed: number;
}

export interface Scenario {
  format: "switchyard.scenario";
  format_version: 1;
  horizon: Horizon;
  infrastructure: Infrastructure;
  stock_types: Record<string, StockType>;
  trains: Record<string, Train>;
  turnbacks: Record<string, Turnback>;
  disruptions: Record<string, Closure | SpeedRestriction | Delay>;
}

export interface ScenarioInfo {
  id: number;
  name: string;
  description: string;
  created_at: string;
  origin: Origin | null;
  head_rev: number;
  head_hash: string;
  undo: StackState;
  redo: StackState;
}

export type ScenarioList = ScenarioInfo[];

export interface SchematicPoint {
  x: number;
  y: number;
}

export interface Section {
  label: string;
  a: string;
  b: string;
  length_m: number;
  line_speed_kmh: number;
  directions: "ab" | "ba" | "both";
  approach_s: number;
  release_s: number;
  reversal_s: number;
}

export interface SectionElement {
  kind: "section";
  section: string;
}

export interface SetActivity {
  op: "set_activity";
  train: string;
  call: string;
  activity: "passenger" | "operational" | "pass";
  min_dwell_s: number;
}

/** Set a call's stored arrival and departure exactly. */
export interface SetTimes {
  op: "set_times";
  train: string;
  call: string;
  arr: number | null;
  dep: number | null;
}

export interface SetTrack {
  op: "set_track";
  train: string;
  call: string;
  track: string;
}

/** Move one event of a call and every later stored event of the train. */
export interface Shift {
  op: "shift";
  train: string;
  from_call: string;
  from_event: "arr" | "dep";
  delta_s: number;
}

export interface SpeedRestriction {
  kind: "speed_restriction";
  section: string;
  window: Window;
  speed_kmh: number;
  extra_s: number;
}

export interface StackState {
  available: boolean;
  target_rev: number | null;
}

export interface StationTrack {
  location: string;
  label: string;
  usable_length_m: number;
  platform: Platform | null;
  directions: "ab" | "ba" | "both";
  approach_s: number;
  release_s: number;
}

export interface StockType {
  name: string;
  length_m: number;
  max_speed_kmh: number;
  accel_s: number;
  brake_s: number;
  min_reversal_s: number;
  min_turnaround_s: number;
}

export interface TimeDistanceView {
  document_hash: string;
  corridor: CorridorView;
  horizon: number[];
  trains: TrainLine[];
  blocks: Block[];
  disruptions: DisruptionMark[];
  conflicts: CorridorConflict[];
}

export interface TrackOption {
  track: string;
  label: string;
  current: boolean;
  connected_before: boolean;
  connected_after: boolean;
  direction_permitted: boolean;
  length_ok: boolean;
  platform_ok: boolean | null;
  suitable: boolean;
}

export type TrackOptions = TrackOption[];

export interface Train {
  headcode: string;
  category: "passenger" | "freight" | "empty";
  stock: string;
  path: (CallElement | SectionElement)[];
}

export interface TrainChanges {
  added: string[];
  removed: string[];
  path_changed: string[];
  changed: string[];
}

export interface TrainDelay {
  train: string;
  delta_s: number;
}

export interface TrainLine {
  train: string;
  headcode: string;
  category: "passenger" | "freight" | "empty";
  /** Polylines of [time, chainage] points */
  runs: number[][][];
  calls: CallMark[];
}

export interface Turnback {
  inbound: string;
  outbound: string;
}

/** Validation of a committed revision failed. The revision is still stored. */
export interface ValidationFailed {
  status: "failed";
  detail: string;
}

export interface ValidationOk {
  status: "ok";
  report: ValidationReport;
}

export interface ValidationReport {
  document_hash: string;
  engine_version: string;
  rules_version: number;
  verdict: "FEASIBLE" | "CONFLICTED" | "INCOMPLETE";
  conflicts: ConflictItem[];
  findings: FindingItem[];
  coverage: CoverageEntry[];
}

export interface Window {
  start: number;
  end: number;
}

export interface Zone {
  location: string;
  label: string;
}

/** Every endpoint: its parameters, request body, success status and response. */
export interface Endpoints {
  "GET /api/compare": {
    path: Record<string, never>;
    query: {
      a: number;
      a_rev: number;
      b: number;
      b_rev: number;
    };
    body: never;
    status: 200;
    response: Comparison;
  };
  "GET /api/meta": {
    path: Record<string, never>;
    query: Record<string, never>;
    body: never;
    status: 200;
    response: Meta;
  };
  "GET /api/scenarios": {
    path: Record<string, never>;
    query: Record<string, never>;
    body: never;
    status: 200;
    response: ScenarioList;
  };
  "POST /api/scenarios": {
    path: Record<string, never>;
    query: Record<string, never>;
    body: CreateScenarioRequest;
    status: 201;
    response: Commit;
  };
  "GET /api/scenarios/{scenario_id}": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: ScenarioInfo;
  };
  "PATCH /api/scenarios/{scenario_id}": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: RenameRequest;
    status: 200;
    response: ScenarioInfo;
  };
  "POST /api/scenarios/{scenario_id}/branch": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: BranchRequest;
    status: 201;
    response: Commit;
  };
  "POST /api/scenarios/{scenario_id}/edits": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: EditRequest;
    status: 201;
    response: CommitResult;
  };
  "POST /api/scenarios/{scenario_id}/edits:preview": {
    path: {
      scenario_id: number;
    };
    query: {
      corridor?: string | null;
      occupation?: boolean;
      kind?: "section" | "station_track" | "zone" | null;
      location?: string | null;
    };
    body: EditRequest;
    status: 200;
    response: PreviewResult;
  };
  "POST /api/scenarios/{scenario_id}/redo": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: RevisionRequest;
    status: 201;
    response: CommitResult;
  };
  "POST /api/scenarios/{scenario_id}/retime": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: RetimeRequest;
    status: 200;
    response: EditRequest;
  };
  "GET /api/scenarios/{scenario_id}/revisions": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: History;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/batch": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: RecordedBatch;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/document": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: Scenario;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/export.csv": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: unknown;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/export.html": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: {
      compare_scenario?: number | null;
      compare_rev?: number | null;
    };
    body: never;
    status: 200;
    response: unknown;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/export.json": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: Scenario;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/options/paths": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: {
      train: string;
      from_call: string;
      to_call: string;
      limit?: number;
    };
    body: never;
    status: 200;
    response: PathOptions;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/options/tracks": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: {
      train: string;
      call: string;
    };
    body: never;
    status: 200;
    response: TrackOptions;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/validation": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: Record<string, never>;
    body: never;
    status: 200;
    response: ValidationReport;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/views/occupation": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: {
      kind?: "section" | "station_track" | "zone" | null;
      location?: string | null;
    };
    body: never;
    status: 200;
    response: OccupationView;
  };
  "GET /api/scenarios/{scenario_id}/revisions/{rev}/views/time-distance": {
    path: {
      scenario_id: number;
      rev: number;
    };
    query: {
      corridor: string;
    };
    body: never;
    status: 200;
    response: TimeDistanceView;
  };
  "POST /api/scenarios/{scenario_id}/undo": {
    path: {
      scenario_id: number;
    };
    query: Record<string, never>;
    body: RevisionRequest;
    status: 201;
    response: CommitResult;
  };
}
