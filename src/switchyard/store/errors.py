"""Errors raised by the scenario store."""

from __future__ import annotations


class StoreError(Exception):
    """Base class of store errors."""


class ScenarioNotFound(StoreError):
    def __init__(self, scenario_id: int) -> None:
        super().__init__(f"no scenario {scenario_id}")
        self.scenario_id = scenario_id


class RevisionNotFound(StoreError):
    def __init__(self, scenario_id: int, rev: int) -> None:
        super().__init__(f"scenario {scenario_id} has no revision {rev}")
        self.scenario_id, self.rev = scenario_id, rev


class StaleRevision(StoreError):
    """The request was based on a revision that is no longer the head."""

    def __init__(self, scenario_id: int, base_rev: int, head_rev: int) -> None:
        super().__init__(
            f"scenario {scenario_id} is at revision {head_rev}, not {base_rev}; "
            "reload and prepare the change again"
        )
        self.scenario_id, self.base_rev, self.head_rev = scenario_id, base_rev, head_rev


class NoOpEdit(StoreError):
    """The batch would not change the document."""

    def __init__(self) -> None:
        super().__init__("the edit batch does not change the document")


class NothingToUndo(StoreError):
    def __init__(self) -> None:
        super().__init__("there is no edit to undo")


class NothingToRedo(StoreError):
    def __init__(self) -> None:
        super().__init__("there is no undone edit to redo")


class StoreCorrupt(StoreError):
    """Stored data failed an integrity check."""
