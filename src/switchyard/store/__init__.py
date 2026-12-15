"""Persistent scenario storage (docs/architecture.md §5)."""

from switchyard.store.errors import (
    NoOpEdit,
    NothingToRedo,
    NothingToUndo,
    RevisionNotFound,
    ScenarioNotFound,
    StaleRevision,
    StoreCorrupt,
    StoreError,
)
from switchyard.store.store import Commit, Preview, Store, prepare_edit

__all__ = [
    "Commit",
    "NoOpEdit",
    "NothingToRedo",
    "NothingToUndo",
    "Preview",
    "RevisionNotFound",
    "ScenarioNotFound",
    "StaleRevision",
    "Store",
    "StoreCorrupt",
    "StoreError",
    "prepare_edit",
]
