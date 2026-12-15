"""Timetable validation engine (docs/rules.md)."""

from switchyard.engine.result import Conflict, CoverageItem, Finding, Result, VisitId
from switchyard.engine.validate import RULES_VERSION, Report, validate

__all__ = [
    "RULES_VERSION",
    "Conflict",
    "CoverageItem",
    "Finding",
    "Report",
    "Result",
    "VisitId",
    "validate",
]
