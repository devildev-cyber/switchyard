"""SQLite store of immutable, content-addressed scenario revisions.

Every write runs in one ``BEGIN IMMEDIATE`` transaction, so it is atomic and
serialized with other writers, in this process or another. A request based
on a revision that is no longer the head is rejected inside that transaction,
so stale-edit detection cannot race.

Undo and redo state is not stored separately: it is derived from the
revision kinds, so it survives restarts by construction.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import zlib
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from switchyard import __version__
from switchyard.edit import EditBatch, EditRequest, apply_batch
from switchyard.engine import RULES_VERSION, validate
from switchyard.model import InvalidDocument, Scenario, document_bytes, parse_document
from switchyard.model.canonical import canonical_bytes, sha256_hex
from switchyard.model.schema import FORMAT_VERSION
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

SCHEMA_VERSION = 1
_DOCUMENT_CACHE_SIZE = 32

_SCHEMA = """
CREATE TABLE blobs (
    hash           TEXT    PRIMARY KEY,
    format_version INTEGER NOT NULL,
    raw_size       INTEGER NOT NULL,
    data           BLOB    NOT NULL
) STRICT;

CREATE TABLE scenarios (
    id              INTEGER PRIMARY KEY,
    name            TEXT    NOT NULL,
    description     TEXT    NOT NULL,
    created_at      TEXT    NOT NULL,
    origin_scenario INTEGER REFERENCES scenarios (id),
    origin_rev      INTEGER,
    head_rev        INTEGER NOT NULL,
    archived        INTEGER NOT NULL DEFAULT 0
) STRICT;

CREATE TABLE revisions (
    scenario_id    INTEGER NOT NULL REFERENCES scenarios (id),
    rev            INTEGER NOT NULL,
    blob_hash      TEXT    NOT NULL REFERENCES blobs (hash),
    kind           TEXT    NOT NULL
                   CHECK (kind IN ('create', 'import', 'branch', 'edit', 'undo', 'redo')),
    target_rev     INTEGER,
    batch          TEXT,
    summary        TEXT    NOT NULL,
    created_at     TEXT    NOT NULL,
    engine_version TEXT    NOT NULL,
    PRIMARY KEY (scenario_id, rev)
) STRICT;

CREATE TABLE validation_cache (
    blob_hash      TEXT    NOT NULL REFERENCES blobs (hash),
    engine_version TEXT    NOT NULL,
    rules_version  INTEGER NOT NULL,
    report         BLOB    NOT NULL,
    PRIMARY KEY (blob_hash, engine_version, rules_version)
) STRICT;
"""


@dataclass(frozen=True, slots=True)
class Commit:
    """A revision that has been written and is now the scenario's head."""

    scenario_id: int
    rev: int
    kind: str
    document_hash: str

    def to_json(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "rev": self.rev,
            "kind": self.kind,
            "document_hash": self.document_hash,
        }


@dataclass(frozen=True, slots=True)
class Preview:
    """The result an edit batch would have, computed without writing anything."""

    scenario_id: int
    base_rev: int
    base: Scenario
    result: Scenario


def prepare_edit(base: Scenario, batch: EditBatch) -> Scenario:
    """The one edit pipeline shared by preview and commit.

    Applies the batch atomically and validates the result structurally
    (raises EditRejected), and rejects a batch that changes nothing.
    """
    result = apply_batch(base, batch)
    if document_bytes(result) == document_bytes(base):
        raise NoOpEdit
    return result


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    """A scenario store in one SQLite file. Safe to share between threads."""

    def __init__(
        self,
        path: str | Path,
        *,
        clock: Callable[[], str] = _now,
        busy_timeout_s: float = 30.0,
    ) -> None:
        self.path = Path(path)
        self._clock = clock
        self._busy_timeout_s = busy_timeout_s
        self._documents: OrderedDict[str, Scenario] = OrderedDict()
        self._lock = threading.Lock()
        self._migrate()

    # --- connections and transactions ------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        cx = sqlite3.connect(self.path, timeout=self._busy_timeout_s, isolation_level=None)
        try:
            cx.execute("PRAGMA foreign_keys = ON")
            cx.execute("PRAGMA synchronous = FULL")
            yield cx
        finally:
            cx.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One atomic write transaction; any exception rolls everything back."""
        with self._connect() as cx:
            cx.execute("BEGIN IMMEDIATE")
            try:
                yield cx
            except BaseException:
                cx.execute("ROLLBACK")
                raise
            cx.execute("COMMIT")

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        """A consistent read snapshot."""
        with self._connect() as cx:
            cx.execute("BEGIN")
            try:
                yield cx
            finally:
                cx.execute("ROLLBACK")

    def _migrate(self) -> None:
        with self._connect() as cx:
            cx.execute("PRAGMA journal_mode = WAL")
        with self._write() as cx:
            version = cx.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise StoreError(
                    f"{self.path} uses store schema {version}; this version reads "
                    f"up to {SCHEMA_VERSION}"
                )
            if version == 0:
                for statement in _SCHEMA.split(";"):
                    if statement.strip():
                        cx.execute(statement)
                cx.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # --- scenarios -------------------------------------------------------------------

    def create_scenario(
        self, document: Scenario, name: str, description: str = "", *, kind: str = "import"
    ) -> Commit:
        """Store a document as revision 1 of a new scenario."""
        if kind not in ("create", "import"):
            raise ValueError("kind must be 'create' or 'import'")
        now = self._clock()
        with self._write() as cx:
            cursor = cx.execute(
                "INSERT INTO scenarios (name, description, created_at, head_rev) "
                "VALUES (?, ?, ?, 0)",
                (name, description, now),
            )
            scenario_id = cursor.lastrowid
            assert scenario_id is not None
            digest = self._store_blob(cx, document)
            return self._append(cx, scenario_id, digest, kind, None, None, name)

    def branch(self, source_id: int, rev: int | None, name: str, description: str = "") -> Commit:
        """A new scenario whose first revision is the source revision's document."""
        now = self._clock()
        with self._write() as cx:
            rev = self._head(cx, source_id) if rev is None else rev
            digest = self._blob_hash(cx, source_id, rev)
            cursor = cx.execute(
                "INSERT INTO scenarios (name, description, created_at, origin_scenario, "
                "origin_rev, head_rev) VALUES (?, ?, ?, ?, ?, 0)",
                (name, description, now, source_id, rev),
            )
            scenario_id = cursor.lastrowid
            assert scenario_id is not None
            summary = f"branched from scenario {source_id} revision {rev}"
            return self._append(cx, scenario_id, digest, "branch", rev, None, summary)

    def rename(self, scenario_id: int, name: str, description: str) -> None:
        """Change a scenario's name and description; this creates no revision."""
        with self._write() as cx:
            self._head(cx, scenario_id)
            cx.execute(
                "UPDATE scenarios SET name = ?, description = ? WHERE id = ?",
                (name, description, scenario_id),
            )

    def list_scenarios(self) -> list[dict[str, Any]]:
        with self._read() as cx:
            ids = [row[0] for row in cx.execute("SELECT id FROM scenarios ORDER BY id")]
            return [self._scenario_info(cx, i) for i in ids]

    def scenario(self, scenario_id: int) -> dict[str, Any]:
        with self._read() as cx:
            return self._scenario_info(cx, scenario_id)

    def revisions(self, scenario_id: int) -> list[dict[str, Any]]:
        with self._read() as cx:
            self._head(cx, scenario_id)
            return self._revisions(cx, scenario_id)

    def history(self, scenario_id: int) -> dict[str, Any]:
        """The scenario and its revisions, read from one snapshot, so the head and
        the undo and redo state always match the listed revisions."""
        with self._read() as cx:
            return {
                "scenario": self._scenario_info(cx, scenario_id),
                "revisions": self._revisions(cx, scenario_id),
            }

    def _revisions(self, cx: sqlite3.Connection, scenario_id: int) -> list[dict[str, Any]]:
        rows = cx.execute(
            "SELECT rev, kind, target_rev, batch, summary, created_at, blob_hash, "
            "engine_version FROM revisions WHERE scenario_id = ? ORDER BY rev",
            (scenario_id,),
        ).fetchall()
        return [
            {
                "rev": rev,
                "kind": kind,
                "target_rev": target,
                "summary": summary,
                "created_at": created,
                "document_hash": digest,
                "engine_version": engine,
                "operations": None if batch is None else len(json.loads(batch)["operations"]),
            }
            for rev, kind, target, batch, summary, created, digest, engine in rows
        ]

    def batch(self, scenario_id: int, rev: int) -> dict[str, Any] | None:
        """The edit batch recorded with an edit revision."""
        with self._read() as cx:
            self._blob_hash(cx, scenario_id, rev)
            row = cx.execute(
                "SELECT batch FROM revisions WHERE scenario_id = ? AND rev = ?",
                (scenario_id, rev),
            ).fetchone()
        return None if row[0] is None else dict(json.loads(row[0]))

    # --- documents -------------------------------------------------------------------

    def document(self, scenario_id: int, rev: int | None = None) -> tuple[int, Scenario]:
        """A revision's document (the head when ``rev`` is None) with its revision number."""
        with self._read() as cx:
            rev = self._head(cx, scenario_id) if rev is None else rev
            return rev, self._load(cx, self._blob_hash(cx, scenario_id, rev))

    def head(self, scenario_id: int) -> int:
        with self._read() as cx:
            return self._head(cx, scenario_id)

    # --- edits, undo and redo ----------------------------------------------------------

    def preview_edit(self, scenario_id: int, request: EditRequest) -> Preview:
        """Run the edit pipeline against the head without writing anything."""
        with self._read() as cx:
            head = self._head(cx, scenario_id)
            if request.base_rev != head:
                raise StaleRevision(scenario_id, request.base_rev, head)
            base = self._load(cx, self._blob_hash(cx, scenario_id, head))
        return Preview(scenario_id, head, base, prepare_edit(base, request))

    def commit_edit(self, scenario_id: int, request: EditRequest) -> Commit:
        """Apply an edit batch and append the result as the new head, atomically."""
        with self._write() as cx:
            head = self._head(cx, scenario_id)
            if request.base_rev != head:
                raise StaleRevision(scenario_id, request.base_rev, head)
            base = self._load(cx, self._blob_hash(cx, scenario_id, head))
            result = prepare_edit(base, request)
            digest = self._store_blob(cx, result)
            batch = canonical_bytes(request.model_dump(mode="json", exclude={"base_rev"}))
            return self._append(
                cx, scenario_id, digest, "edit", None, batch.decode("utf-8"), request.label
            )

    def undo(self, scenario_id: int, base_rev: int) -> Commit:
        """Append a revision that restores the document from before the last edit."""
        with self._write() as cx:
            head = self._head(cx, scenario_id)
            if base_rev != head:
                raise StaleRevision(scenario_id, base_rev, head)
            undo, _ = self._stacks(cx, scenario_id)
            if not undo:
                raise NothingToUndo
            target = undo[-1]
            digest = self._blob_hash(cx, scenario_id, target - 1)
            summary = f"undo: {self._summary(cx, scenario_id, target)}"
            return self._append(cx, scenario_id, digest, "undo", target, None, summary)

    def redo(self, scenario_id: int, base_rev: int) -> Commit:
        """Append a revision that restores the document of the last undone edit."""
        with self._write() as cx:
            head = self._head(cx, scenario_id)
            if base_rev != head:
                raise StaleRevision(scenario_id, base_rev, head)
            _, redo = self._stacks(cx, scenario_id)
            if not redo:
                raise NothingToRedo
            target = redo[-1]
            digest = self._blob_hash(cx, scenario_id, target)
            summary = f"redo: {self._summary(cx, scenario_id, target)}"
            return self._append(cx, scenario_id, digest, "redo", target, None, summary)

    # --- validation --------------------------------------------------------------------

    def validation(self, scenario_id: int, rev: int) -> dict[str, Any]:
        """The validation report of a revision, cached by document hash."""
        with self._read() as cx:
            digest = self._blob_hash(cx, scenario_id, rev)
            row = cx.execute(
                "SELECT report FROM validation_cache WHERE blob_hash = ? "
                "AND engine_version = ? AND rules_version = ?",
                (digest, __version__, RULES_VERSION),
            ).fetchone()
            if row is not None:
                return dict(json.loads(zlib.decompress(row[0])))
            document = self._load(cx, digest)
        report = validate(document).to_json()
        with self._write() as cx:
            cx.execute(
                "INSERT OR IGNORE INTO validation_cache VALUES (?, ?, ?, ?)",
                (digest, __version__, RULES_VERSION, zlib.compress(canonical_bytes(report))),
            )
        return report

    # --- internals ---------------------------------------------------------------------

    def _head(self, cx: sqlite3.Connection, scenario_id: int) -> int:
        row = cx.execute("SELECT head_rev FROM scenarios WHERE id = ?", (scenario_id,)).fetchone()
        if row is None:
            raise ScenarioNotFound(scenario_id)
        return int(row[0])

    def _blob_hash(self, cx: sqlite3.Connection, scenario_id: int, rev: int) -> str:
        row = cx.execute(
            "SELECT blob_hash FROM revisions WHERE scenario_id = ? AND rev = ?",
            (scenario_id, rev),
        ).fetchone()
        if row is None:
            self._head(cx, scenario_id)
            raise RevisionNotFound(scenario_id, rev)
        return str(row[0])

    def _summary(self, cx: sqlite3.Connection, scenario_id: int, rev: int) -> str:
        row = cx.execute(
            "SELECT summary FROM revisions WHERE scenario_id = ? AND rev = ?", (scenario_id, rev)
        ).fetchone()
        return str(row[0])

    def _store_blob(self, cx: sqlite3.Connection, document: Scenario) -> str:
        data = document_bytes(document)
        digest = sha256_hex(data)
        cx.execute(
            "INSERT OR IGNORE INTO blobs VALUES (?, ?, ?, ?)",
            (digest, FORMAT_VERSION, len(data), zlib.compress(data, 6)),
        )
        self._remember(digest, document)
        return digest

    def _load(self, cx: sqlite3.Connection, digest: str) -> Scenario:
        with self._lock:
            cached = self._documents.get(digest)
            if cached is not None:
                self._documents.move_to_end(digest)
                return cached
        row = cx.execute("SELECT data FROM blobs WHERE hash = ?", (digest,)).fetchone()
        if row is None:
            raise StoreCorrupt(f"blob {digest} is missing")
        data = zlib.decompress(row[0])
        if sha256_hex(data) != digest:
            raise StoreCorrupt(f"blob {digest} does not match its hash")
        try:
            document = parse_document(data)
        except InvalidDocument as exc:
            raise StoreCorrupt(f"blob {digest} is not a valid document: {exc}") from None
        self._remember(digest, document)
        return document

    def _remember(self, digest: str, document: Scenario) -> None:
        # Documents are immutable, so one instance can be shared by all callers.
        with self._lock:
            self._documents[digest] = document
            self._documents.move_to_end(digest)
            while len(self._documents) > _DOCUMENT_CACHE_SIZE:
                self._documents.popitem(last=False)

    def _append(
        self,
        cx: sqlite3.Connection,
        scenario_id: int,
        digest: str,
        kind: str,
        target_rev: int | None,
        batch: str | None,
        summary: str,
    ) -> Commit:
        rev = self._head(cx, scenario_id) + 1
        cx.execute(
            "INSERT INTO revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scenario_id,
                rev,
                digest,
                kind,
                target_rev,
                batch,
                summary,
                self._clock(),
                __version__,
            ),
        )
        cx.execute("UPDATE scenarios SET head_rev = ? WHERE id = ?", (rev, scenario_id))
        return Commit(scenario_id, rev, kind, digest)

    def _stacks(self, cx: sqlite3.Connection, scenario_id: int) -> tuple[list[int], list[int]]:
        """Undo and redo stacks of edit revisions, replayed from the revision kinds."""
        undo: list[int] = []
        redo: list[int] = []
        for rev, kind in cx.execute(
            "SELECT rev, kind FROM revisions WHERE scenario_id = ? ORDER BY rev", (scenario_id,)
        ):
            if kind == "edit":
                undo.append(rev)
                redo.clear()
            elif kind == "undo":
                redo.append(undo.pop())
            elif kind == "redo":
                undo.append(redo.pop())
        return undo, redo

    def _scenario_info(self, cx: sqlite3.Connection, scenario_id: int) -> dict[str, Any]:
        row = cx.execute(
            "SELECT s.id, s.name, s.description, s.created_at, s.origin_scenario, s.origin_rev, "
            "s.head_rev, r.blob_hash FROM scenarios s JOIN revisions r "
            "ON r.scenario_id = s.id AND r.rev = s.head_rev WHERE s.id = ?",
            (scenario_id,),
        ).fetchone()
        if row is None:
            raise ScenarioNotFound(scenario_id)
        undo, redo = self._stacks(cx, scenario_id)
        sid, name, description, created, origin, origin_rev, head, digest = row
        return {
            "id": sid,
            "name": name,
            "description": description,
            "created_at": created,
            "origin": None if origin is None else {"scenario_id": origin, "rev": origin_rev},
            "head_rev": head,
            "head_hash": digest,
            "undo": {"available": bool(undo), "target_rev": undo[-1] if undo else None},
            "redo": {"available": bool(redo), "target_rev": redo[-1] if redo else None},
        }
