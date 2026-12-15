"""Validation results and their JSON form (docs/rules.md §13)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Verdict = Literal["FEASIBLE", "CONFLICTED", "INCOMPLETE"]
ResourceKind = Literal["section", "station_track", "zone"]
Unit = Literal["s", "m"]


def element_position(index: int) -> str:
    """Position of path element ``index``."""
    return str(index)


def passage_position(index: int) -> str:
    """Position of the connection passage between elements ``index`` and ``index + 1``."""
    return f"{index}:c"


def position_order(position: str) -> int:
    """Order of a position along its path: 2i for element i, 2i + 1 for passage i:c."""
    if position.endswith(":c"):
        return 2 * int(position[:-2]) + 1
    return 2 * int(position)


@dataclass(frozen=True, slots=True, order=True)
class VisitId:
    """Identity of a visit: a train and a position on its path (§5.1)."""

    train: str
    position: str

    def sort_key(self) -> tuple[str, int]:
        return (self.train, position_order(self.position))


@dataclass(frozen=True, slots=True)
class Side:
    """One visit of a conflicting pair: its identity and occurrence number (§6.6)."""

    train: str
    position: str
    occurrence: int

    def to_json(self) -> dict[str, Any]:
        return {"train": self.train, "position": self.position, "occurrence": self.occurrence}


@dataclass(frozen=True, slots=True)
class Conflict:
    """A pair of visits on one resource that violates the pair rule (§6)."""

    kind: str
    resource_kind: ResourceKind
    resource_id: str
    first: Side
    first_interval: tuple[int, int]
    second: Side
    second_interval: tuple[int, int]
    gap_s: int
    deficit_s: int

    @property
    def key(self) -> str:
        """Stable identity, independent of times, kind and scheduled order (§6.6)."""
        low, high = sorted((self.first, self.second), key=lambda s: (s.train, s.occurrence))
        return (
            f"{self.resource_kind}/{self.resource_id}/"
            f"{low.train}#{low.occurrence}/{high.train}#{high.occurrence}"
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "resource": {"kind": self.resource_kind, "id": self.resource_id},
            "first": self.first.to_json(),
            "first_interval": list(self.first_interval),
            "second": self.second.to_json(),
            "second_interval": list(self.second_interval),
            "gap_s": self.gap_s,
            "deficit_s": self.deficit_s,
        }


@dataclass(frozen=True, slots=True)
class Finding:
    """A per-train rule violation (§9)."""

    code: str
    train: str | None
    position: str | None
    event: Literal["arr", "dep"] | None = None
    ref: str | None = None
    deficit: int | None = None
    unit: Unit | None = None

    def __post_init__(self) -> None:
        if (self.deficit is None) != (self.unit is None):
            raise ValueError("a deficit needs a unit and a unit needs a deficit")

    def sort_key(self) -> tuple[Any, ...]:
        return (
            self.code,
            _nullable(self.train),
            -1 if self.position is None else position_order(self.position),
            _nullable(self.event),
            _nullable(self.ref),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "train": self.train,
            "position": self.position,
            "event": self.event,
            "ref": self.ref,
            "deficit": self.deficit,
            "unit": self.unit,
        }


@dataclass(frozen=True, slots=True)
class CoverageItem:
    """A part of a path that could not be fully evaluated (§10)."""

    code: Literal["UNCHECKED_CONNECTION", "UNCHECKED_DIRECTION"]
    train: str
    position: str

    def sort_key(self) -> tuple[str, str, int]:
        return (self.code, self.train, position_order(self.position))

    def to_json(self) -> dict[str, Any]:
        return {"code": self.code, "train": self.train, "position": self.position}


@dataclass(frozen=True, slots=True)
class Result:
    """The core validation result. Lists are sorted as §13 prescribes."""

    conflicts: tuple[Conflict, ...]
    findings: tuple[Finding, ...]
    coverage: tuple[CoverageItem, ...]

    @staticmethod
    def build(
        conflicts: list[Conflict], findings: list[Finding], coverage: list[CoverageItem]
    ) -> Result:
        return Result(
            conflicts=tuple(sorted(conflicts, key=lambda c: c.key)),
            findings=tuple(sorted(findings, key=Finding.sort_key)),
            coverage=tuple(sorted(coverage, key=CoverageItem.sort_key)),
        )

    @property
    def verdict(self) -> Verdict:
        """§11: incomplete takes precedence over conflicted."""
        if self.coverage:
            return "INCOMPLETE"
        if self.conflicts or self.findings:
            return "CONFLICTED"
        return "FEASIBLE"

    def to_json(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "conflicts": [c.to_json() for c in self.conflicts],
            "findings": [f.to_json() for f in self.findings],
            "coverage": [c.to_json() for c in self.coverage],
        }


def _nullable(value: str | None) -> tuple[bool, str]:
    """Sort key placing None before every string."""
    return (value is not None, value or "")
