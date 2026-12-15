// Convenient names for generated API types.
import type {
  Bar,
  CallElement,
  CallMark,
  Comparison,
  ConflictItem,
  CoverageEntry,
  FindingItem,
  History,
  OccupationRow,
  OccupationView,
  PathOption,
  PreviewResult,
  Problem,
  Revision,
  Scenario,
  ScenarioInfo,
  SectionElement,
  TimeDistanceView,
  TrackOption,
  TrainLine,
  ValidationReport,
} from "./types";

export type {
  Bar,
  CallElement,
  CallMark,
  Comparison,
  ConflictItem,
  CoverageEntry,
  FindingItem,
  History,
  OccupationRow,
  OccupationView,
  PathOption,
  PreviewResult,
  Problem,
  Revision,
  Scenario,
  ScenarioInfo,
  SectionElement,
  TimeDistanceView,
  TrackOption,
  TrainLine,
  ValidationReport,
};

export type ResourceKind = "section" | "station_track" | "zone";
export type Verdict = ValidationReport["verdict"];
export type Disruption = Scenario["disruptions"][string];
export type Train = Scenario["trains"][string];
export type PathElement = Train["path"][number];

export function isCall(element: PathElement): element is CallElement {
  return element.kind === "call";
}
