"""Strict schema of a scenario document (format version 1).

Every field is required; optional values are an explicit null. Unknown
fields are rejected and no value is coerced. See docs/scenario-format.md.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

FORMAT_NAME = "switchyard.scenario"
FORMAT_VERSION = 1

ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
DAY_S = 86_400
TIME_MAX_S = 7 * DAY_S
HORIZON_MAX_SPAN_S = 3 * DAY_S

Id = Annotated[str, StringConstraints(pattern=ID_PATTERN)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Time = Annotated[int, Field(ge=0, le=TIME_MAX_S)]
Duration = Annotated[int, Field(ge=0, le=DAY_S)]
Margin = Annotated[int, Field(ge=0, le=3_600)]
LengthM = Annotated[int, Field(ge=1, le=1_000_000)]
SpeedKmh = Annotated[int, Field(ge=1, le=500)]
ChainageM = Annotated[int, Field(ge=0, le=10_000_000)]
Coordinate = Annotated[int, Field(ge=-1_000_000, le=1_000_000)]

Directions = Literal["ab", "ba", "both"]
End = Literal["a", "b"]
LocationKind = Literal["station", "halt", "loop", "junction", "block_post"]
ElementKind = Literal["section", "station_track"]
ResourceKind = Literal["section", "station_track", "zone"]
Activity = Literal["passenger", "operational", "pass"]
TrainCategory = Literal["passenger", "freight", "empty"]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


# --- infrastructure ---------------------------------------------------------


class SchematicPoint(_Strict):
    x: Coordinate
    y: Coordinate


class Location(_Strict):
    name: Text
    kind: LocationKind
    schematic: SchematicPoint


class Platform(_Strict):
    label: Text
    length_m: LengthM


class StationTrack(_Strict):
    location: Id
    label: Text
    usable_length_m: LengthM
    platform: Platform | None
    directions: Directions
    approach_s: Margin
    release_s: Margin


class Section(_Strict):
    label: Text
    a: Id
    b: Id
    length_m: LengthM
    line_speed_kmh: SpeedKmh
    directions: Directions
    approach_s: Margin
    release_s: Margin
    reversal_s: Margin


class Zone(_Strict):
    location: Id
    label: Text


class ElementEnd(_Strict):
    kind: ElementKind
    id: Id
    end: End

    def sort_key(self) -> tuple[str, str, str]:
        return (self.kind, self.id, self.end)


class Connection(_Strict):
    location: Id
    ends: Annotated[list[ElementEnd], Field(min_length=2, max_length=2)]
    zones: list[Id]
    approach_s: Margin
    release_s: Margin


class CorridorPoint(_Strict):
    location: Id
    chainage_m: ChainageM


class Corridor(_Strict):
    name: Text
    points: list[CorridorPoint]


class Infrastructure(_Strict):
    locations: dict[Id, Location]
    station_tracks: dict[Id, StationTrack]
    sections: dict[Id, Section]
    zones: dict[Id, Zone]
    connections: dict[Id, Connection]
    corridors: dict[Id, Corridor]


# --- rolling stock and services ----------------------------------------------


class StockType(_Strict):
    name: Text
    length_m: LengthM
    max_speed_kmh: SpeedKmh
    accel_s: Duration
    brake_s: Duration
    min_reversal_s: Duration
    min_turnaround_s: Duration


class CallElement(_Strict):
    kind: Literal["call"]
    id: Id
    track: Id
    activity: Activity
    arr: Time | None
    dep: Time | None
    min_dwell_s: Duration


class SectionElement(_Strict):
    kind: Literal["section"]
    section: Id


PathElement = Annotated[CallElement | SectionElement, Field(discriminator="kind")]


class Train(_Strict):
    headcode: Text
    category: TrainCategory
    stock: Id
    path: list[PathElement]

    def calls(self) -> list[tuple[int, CallElement]]:
        """Calls with their path positions, in path order."""
        return [(i, e) for i, e in enumerate(self.path) if isinstance(e, CallElement)]


class Turnback(_Strict):
    inbound: Id
    outbound: Id


# --- disruptions -------------------------------------------------------------


class Window(_Strict):
    start: Time
    end: Time


class ResourceRef(_Strict):
    kind: ResourceKind
    id: Id


class Closure(_Strict):
    kind: Literal["closure"]
    resource: ResourceRef
    window: Window


class SpeedRestriction(_Strict):
    kind: Literal["speed_restriction"]
    section: Id
    window: Window
    speed_kmh: SpeedKmh
    extra_s: Duration


class Delay(_Strict):
    kind: Literal["delay"]
    train: Id
    call: Id
    event: Literal["arr", "dep"]
    not_before: Time


Disruption = Annotated[Closure | SpeedRestriction | Delay, Field(discriminator="kind")]


# --- document ----------------------------------------------------------------


class Horizon(_Strict):
    start: Time
    end: Time


class Scenario(_Strict):
    format: Literal["switchyard.scenario"]
    format_version: Literal[1]
    horizon: Horizon
    infrastructure: Infrastructure
    stock_types: dict[Id, StockType]
    trains: dict[Id, Train]
    turnbacks: dict[Id, Turnback]
    disruptions: dict[Id, Disruption]
