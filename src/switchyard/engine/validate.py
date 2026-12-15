"""Operational validation of a scenario (docs/rules.md §4–§13)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from switchyard import __version__
from switchyard.engine.compile import Compiled, compile_scenario
from switchyard.engine.conflicts import detect_conflicts
from switchyard.engine.messages import conflict_message, coverage_message, finding_message
from switchyard.engine.result import Result
from switchyard.engine.rules import evaluate_trains
from switchyard.model import Scenario, document_hash

# Version of docs/rules.md the engine implements. Changes whenever a rule
# change can alter a result for some document.
RULES_VERSION = 3


@dataclass(frozen=True, slots=True)
class Report:
    """A validation result with the identity of what produced it."""

    document_hash: str
    result: Result
    compiled: Compiled

    def to_json(self) -> dict[str, Any]:
        """The full report: the §13 core plus metadata and, per item, a message and
        the services it concerns (both trains of a merged turnback occupation)."""
        core = self.result.to_json()
        infra = self.compiled.scenario.infrastructure
        shared = self.shared_occupations()
        for item, conflict in zip(core["conflicts"], self.result.conflicts, strict=True):
            item["message"] = conflict_message(conflict, infra)
            for side in (item["first"], item["second"]):
                side["services"] = _services(shared, side["train"], side["position"])
        for item, finding in zip(core["findings"], self.result.findings, strict=True):
            item["message"] = finding_message(finding)
            item["services"] = (
                _services(shared, finding.train, finding.position)
                if finding.train is not None and finding.position is not None
                else []
            )
        for item, coverage in zip(core["coverage"], self.result.coverage, strict=True):
            item["message"] = coverage_message(coverage)
        return {
            "document_hash": self.document_hash,
            "engine_version": __version__,
            "rules_version": RULES_VERSION,
            **core,
        }

    def shared_occupations(self) -> dict[tuple[str, str], str]:
        """Merged turnback visits: (inbound train, position) → outbound train (§7.2)."""
        return {
            (v.id.train, v.id.position): v.continuation
            for v in self.compiled.visits
            if v.continuation is not None
        }


def _services(shared: dict[tuple[str, str], str], train: str, position: str) -> list[str]:
    """The trains served by an occupation: one, or both trains of a turnback."""
    continuation = shared.get((train, position))
    return [train] if continuation is None else [train, continuation]


def validate(scenario: Scenario) -> Report:
    """Validate a structurally valid scenario against the operational rules."""
    compiled = compile_scenario(scenario)
    findings, coverage = evaluate_trains(compiled)
    conflicts = detect_conflicts(compiled.visits, scenario.infrastructure)
    return Report(
        document_hash=document_hash(scenario),
        result=Result.build(conflicts, findings, coverage),
        compiled=compiled,
    )
