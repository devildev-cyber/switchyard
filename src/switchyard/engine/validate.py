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
RULES_VERSION = 2


@dataclass(frozen=True, slots=True)
class Report:
    """A validation result with the identity of what produced it."""

    document_hash: str
    result: Result
    compiled: Compiled

    def to_json(self) -> dict[str, Any]:
        """The full report: §13 core plus metadata and a message per item."""
        core = self.result.to_json()
        infra = self.compiled.scenario.infrastructure
        for item, conflict in zip(core["conflicts"], self.result.conflicts, strict=True):
            item["message"] = conflict_message(conflict, infra)
        for item, finding in zip(core["findings"], self.result.findings, strict=True):
            item["message"] = finding_message(finding)
        for item, coverage in zip(core["coverage"], self.result.coverage, strict=True):
            item["message"] = coverage_message(coverage)
        return {
            "document_hash": self.document_hash,
            "engine_version": __version__,
            "rules_version": RULES_VERSION,
            **core,
        }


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
