"""The scenario store: revisions, atomic edits, undo and redo, branches, concurrency."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
import zlib
from pathlib import Path
from typing import Any

import pytest

from builders import encode, minimal
from switchyard.edit import EditRejected, EditRequest
from switchyard.model import document_data, document_hash, parse_model, validate_data
from switchyard.store import (
    NoOpEdit,
    NothingToRedo,
    NothingToUndo,
    RevisionNotFound,
    ScenarioNotFound,
    StaleRevision,
    Store,
    StoreCorrupt,
    StoreError,
)
from switchyard.store import store as store_module

ROOT = Path(__file__).parent.parent


def request(base_rev: int, *operations: dict[str, Any], label: str = "edit") -> EditRequest:
    body = {"base_rev": base_rev, "label": label, "operations": list(operations)}
    return parse_model(json.dumps(body).encode(), EditRequest)


def shift(delta: int, train: str = "T1") -> dict[str, Any]:
    return {"op": "shift", "train": train, "from_call": "c1", "from_event": "arr", "delta_s": delta}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "store dir.sqlite3", clock=lambda: "2026-01-01T00:00:00+00:00")


@pytest.fixture
def sid(store: Store) -> int:
    return store.create_scenario(validate_data(minimal()), "Minimal").scenario_id


def _times(store: Store, sid: int, rev: int | None = None) -> int:
    _, document = store.document(sid, rev)
    arr = document.trains["T1"].path[0].arr  # type: ignore[union-attr]
    assert isinstance(arr, int)
    return arr


def _counts(path: Path) -> tuple[int, int]:
    with sqlite3.connect(path) as cx:
        return (
            cx.execute("SELECT count(*) FROM revisions").fetchone()[0],
            cx.execute("SELECT count(*) FROM blobs").fetchone()[0],
        )


# --- revisions -----------------------------------------------------------------------


def test_documents_round_trip_by_hash(store: Store, sid: int) -> None:
    rev, document = store.document(sid)
    assert rev == 1
    assert document_hash(document) == document_hash(validate_data(minimal()))
    info = store.scenario(sid)
    assert info["head_hash"] == document_hash(document)
    assert info["undo"] == {"available": False, "target_rev": None}


def test_commit_appends_a_revision_and_records_the_batch(store: Store, sid: int) -> None:
    commit = store.commit_edit(sid, request(1, shift(60), label="late"))
    assert (commit.rev, commit.kind) == (2, "edit")
    assert _times(store, sid) == 3060
    assert _times(store, sid, 1) == 3000  # revisions are immutable
    history = store.revisions(sid)
    assert [(r["rev"], r["kind"], r["summary"], r["operations"]) for r in history] == [
        (1, "import", "Minimal", None),
        (2, "edit", "late", 1),
    ]
    assert store.batch(sid, 2) == {"label": "late", "operations": [shift(60)]}


def test_preview_runs_the_same_pipeline_without_writing(store: Store, sid: int) -> None:
    before = _counts(store.path)
    preview = store.preview_edit(sid, request(1, shift(60)))
    assert preview.base_rev == 1
    assert document_data(preview.result)["trains"]["T1"]["path"][0]["arr"] == 3060
    assert _counts(store.path) == before
    with pytest.raises(EditRejected):
        store.preview_edit(sid, request(1, {"op": "remove_turnback", "id": "X"}))
    with pytest.raises(NoOpEdit):
        store.preview_edit(sid, request(1, shift(0)))


def test_stale_requests_are_rejected_with_the_current_head(store: Store, sid: int) -> None:
    store.commit_edit(sid, request(1, shift(60)))
    for action in (
        lambda: store.commit_edit(sid, request(1, shift(30))),
        lambda: store.preview_edit(sid, request(1, shift(30))),
        lambda: store.undo(sid, 1),
        lambda: store.redo(sid, 1),
    ):
        with pytest.raises(StaleRevision) as info:
            action()
        assert info.value.head_rev == 2
    assert store.head(sid) == 2


def test_rejected_and_no_op_batches_write_nothing(store: Store, sid: int) -> None:
    before = _counts(store.path)
    with pytest.raises(EditRejected):
        store.commit_edit(
            sid,
            request(1, shift(60), {"op": "set_track", "train": "T1", "call": "c1", "track": "X"}),
        )
    with pytest.raises(NoOpEdit):
        store.commit_edit(sid, request(1, shift(60), shift(-60)))
    assert _counts(store.path) == before
    assert store.head(sid) == 1


def test_identical_documents_share_one_blob(store: Store, sid: int) -> None:
    store.commit_edit(sid, request(1, shift(60)))
    store.commit_edit(sid, request(2, shift(-60)))
    assert _counts(store.path) == (3, 2)


def test_unknown_scenarios_and_revisions(store: Store, sid: int) -> None:
    with pytest.raises(ScenarioNotFound):
        store.document(99)
    with pytest.raises(RevisionNotFound):
        store.document(sid, 5)
    with pytest.raises(ScenarioNotFound):
        store.commit_edit(99, request(1, shift(60)))


def test_rename_creates_no_revision(store: Store, sid: int) -> None:
    store.rename(sid, "Renamed", "with a description")
    info = store.scenario(sid)
    assert (info["name"], info["description"], info["head_rev"]) == (
        "Renamed",
        "with a description",
        1,
    )


# --- undo and redo -------------------------------------------------------------------


def test_undo_and_redo(store: Store, sid: int) -> None:
    store.commit_edit(sid, request(1, shift(60)))  # rev 2: 3060
    store.commit_edit(sid, request(2, shift(60)))  # rev 3: 3120
    assert store.undo(sid, 3).rev == 4
    assert _times(store, sid) == 3060
    assert store.undo(sid, 4).rev == 5
    assert _times(store, sid) == 3000
    with pytest.raises(NothingToUndo):
        store.undo(sid, 5)
    assert store.redo(sid, 5).rev == 6
    assert _times(store, sid) == 3060
    info = store.scenario(sid)
    assert info["undo"]["target_rev"] == 2
    assert info["redo"]["target_rev"] == 3
    # A new edit clears the redo stack.
    store.commit_edit(sid, request(6, shift(-30)))  # rev 7: 3030
    with pytest.raises(NothingToRedo):
        store.redo(sid, 7)
    store.undo(sid, 7)
    assert _times(store, sid) == 3060
    assert [r["kind"] for r in store.revisions(sid)] == [
        "import",
        "edit",
        "edit",
        "undo",
        "undo",
        "redo",
        "edit",
        "undo",
    ]


def test_undo_and_redo_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "store.sqlite3"
    first = Store(path)
    sid = first.create_scenario(validate_data(minimal()), "Minimal").scenario_id
    first.commit_edit(sid, request(1, shift(60)))
    first.commit_edit(sid, request(2, shift(60)))
    first.undo(sid, 3)
    del first
    second = Store(path)
    info = second.scenario(sid)
    assert (info["undo"]["target_rev"], info["redo"]["target_rev"]) == (2, 3)
    second.redo(sid, 4)
    assert _times(second, sid) == 3120
    second.undo(sid, 5)
    second.undo(sid, 6)
    assert _times(second, sid) == 3000


# --- branches ------------------------------------------------------------------------


def test_branches_are_isolated(store: Store, sid: int) -> None:
    store.commit_edit(sid, request(1, shift(60)))
    branch = store.branch(sid, 1, "What if")
    assert (branch.rev, branch.kind) == (1, "branch")
    bid = branch.scenario_id
    assert _times(store, bid) == 3000
    assert store.scenario(bid)["origin"] == {"scenario_id": sid, "rev": 1}
    # The branch starts with an empty undo history ...
    with pytest.raises(NothingToUndo):
        store.undo(bid, 1)
    # ... and edits on either side never reach the other.
    store.commit_edit(bid, request(1, shift(-120)))
    store.commit_edit(sid, request(2, shift(600)))
    assert _times(store, bid) == 2880
    assert _times(store, sid) == 3660
    store.undo(bid, 2)
    assert _times(store, sid) == 3660
    assert [s["id"] for s in store.list_scenarios()] == [sid, bid]


# --- concurrency and failures ----------------------------------------------------------


def test_concurrent_commits_from_threads_have_exactly_one_winner(store: Store, sid: int) -> None:
    outcomes: list[str] = []
    barrier = threading.Barrier(8)

    def attempt(n: int) -> None:
        own = Store(store.path)
        barrier.wait()
        try:
            own.commit_edit(sid, request(1, shift(10 * (n + 1))))
            outcomes.append("ok")
        except StaleRevision as exc:
            outcomes.append(f"stale@{exc.head_rev}")

    threads = [threading.Thread(target=attempt, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["ok"] + ["stale@2"] * 7
    assert store.head(sid) == 2


def _cli(*args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "switchyard", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=ROOT,
    )


def test_concurrent_commits_from_cli_processes(store: Store, sid: int, tmp_path: Path) -> None:
    batches = []
    for n in range(4):
        path = tmp_path / f"batch {n}.json"
        body = {"base_rev": 1, "label": f"edit {n}", "operations": [shift(10 * (n + 1))]}
        path.write_text(json.dumps(body))
        batches.append(path)
    processes = [_cli("db", str(store.path), "edit", str(sid), str(b)) for b in batches]
    codes = sorted(p.wait(timeout=120) for p in processes)
    assert codes == [0, 6, 6, 6]
    assert store.head(sid) == 2


def test_failed_transaction_leaves_no_trace(
    store: Store, sid: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _counts(store.path)
    original = Store._append

    def failing(self: Store, *args: Any, **kwargs: Any) -> Any:
        original(self, *args, **kwargs)  # revision and blob written ...
        raise RuntimeError("disk full")  # ... then the transaction fails

    monkeypatch.setattr(Store, "_append", failing)
    with pytest.raises(RuntimeError):
        store.commit_edit(sid, request(1, shift(60)))
    monkeypatch.undo()
    assert _counts(store.path) == before
    assert store.head(sid) == 1
    assert store.commit_edit(sid, request(1, shift(60))).rev == 2


def test_a_process_dying_mid_transaction_leaves_no_trace(store: Store, sid: int) -> None:
    before = _counts(store.path)
    script = f"""
import os, json
from switchyard.store import Store
from switchyard.edit import EditRequest
from switchyard.model import parse_model
original = Store._append
def dying(self, *args, **kwargs):
    original(self, *args, **kwargs)
    os._exit(9)  # no rollback, no commit: the process is gone
Store._append = dying
body = {{"base_rev": 1, "label": "x", "operations": [{json.dumps(shift(60))}]}}
Store({str(store.path)!r}).commit_edit({sid}, parse_model(json.dumps(body).encode(), EditRequest))
"""
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, check=False)
    assert result.returncode == 9
    reopened = Store(store.path)
    assert _counts(store.path) == before
    assert reopened.head(sid) == 1
    with sqlite3.connect(store.path) as cx:
        assert cx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


# --- validation cache and integrity ------------------------------------------------------


def test_validation_is_cached_by_document(
    store: Store, sid: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = store.validation(sid, 1)
    assert first["verdict"] == "FEASIBLE"

    def broken(*_: Any) -> Any:
        raise AssertionError("not cached")

    monkeypatch.setattr(store_module, "validate", broken)
    assert store.validation(sid, 1) == first
    # The same document in another scenario shares the cached report.
    branch = store.branch(sid, 1, "copy")
    assert store.validation(branch.scenario_id, 1) == first


def test_tampered_blobs_are_detected(store: Store, sid: int) -> None:
    digest = store.scenario(sid)["head_hash"]
    data = encode(minimal()).replace(b'"Alpha"', b'"Alpha2"')
    with sqlite3.connect(store.path) as cx:
        cx.execute("UPDATE blobs SET data = ? WHERE hash = ?", (zlib.compress(data), digest))
    fresh = Store(store.path)
    with pytest.raises(StoreCorrupt):
        fresh.document(sid)


def test_newer_store_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "future.sqlite3"
    Store(path)
    with sqlite3.connect(path) as cx:
        cx.execute("PRAGMA user_version = 99")
    with pytest.raises(StoreError, match="schema 99"):
        Store(path)


# --- command line ----------------------------------------------------------------------


def test_db_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from switchyard.cli import EXIT_CONFLICTED, EXIT_OK, EXIT_STALE, main

    db, doc, batch = tmp_path / "s.sqlite3", tmp_path / "doc.json", tmp_path / "edit.json"
    doc.write_bytes(encode(minimal()))
    assert main(["db", str(db), "import", str(doc), "--name", "Minimal"]) == EXIT_OK
    assert capsys.readouterr().out.startswith("scenario 1 revision 1 (import)")
    copy_t1 = {
        "op": "shift",
        "train": "T2",
        "from_call": "c1",
        "from_event": "arr",
        "delta_s": -1696,
    }
    batch.write_text(json.dumps({"base_rev": 1, "label": "head-on", "operations": [copy_t1]}))
    assert main(["db", str(db), "edit", "1", str(batch)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "scenario 1 revision 2 (edit)" in out
    assert "validation: CONFLICTED" in out
    assert main(["db", str(db), "edit", "1", str(batch)]) == EXIT_STALE
    assert main(["db", str(db), "validate", "1"]) == EXIT_CONFLICTED
    assert main(["db", str(db), "undo", "1", "--base-rev", "2"]) == EXIT_OK
    assert main(["db", str(db), "branch", "1", "--rev", "2", "--name", "Conflicted"]) == EXIT_OK
    capsys.readouterr()
    assert main(["db", str(db), "log", "1"]) == EXIT_OK
    log = capsys.readouterr().out
    assert "undo: -  redo: revision 2" in log
    assert main(["db", str(db), "list"]) == EXIT_OK
    assert "2  Conflicted  head 1  (from 1@2)" in capsys.readouterr().out
    out_file = tmp_path / "head.json"
    assert main(["db", str(db), "show", "1", "-o", str(out_file)]) == EXIT_OK
    assert out_file.read_bytes() == encode(minimal())


def test_db_edit_reports_a_commit_whose_validation_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from switchyard.cli import EXIT_OK, main

    db, batch = tmp_path / "s.sqlite3", tmp_path / "edit.json"
    sid = Store(db).create_scenario(validate_data(minimal()), "Minimal").scenario_id
    batch.write_text(json.dumps({"base_rev": 1, "label": "late", "operations": [shift(60)]}))

    def broken(*_: Any) -> Any:
        raise RuntimeError("engine failure")

    monkeypatch.setattr(store_module, "validate", broken)
    assert main(["db", str(db), "edit", str(sid), str(batch)]) == EXIT_OK
    captured = capsys.readouterr()
    assert "scenario 1 revision 2 (edit)" in captured.out
    assert "committed, but validation failed: engine failure" in captured.err
    assert Store(db).head(sid) == 2
