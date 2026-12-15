"""The local HTTP API: security, strict parsing, edits, history, views and problems."""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from builders import encode, minimal, with_turnback
from corpus import JSON_REJECTIONS, STRING_REJECTIONS
from switchyard.api import TOKEN_HEADER, create_app, openapi_document
from switchyard.api import schemas as s
from switchyard.api.typescript import (
    UnsupportedSchema,
    openapi_text,
    ts_type,
    typescript_declarations,
)
from switchyard.model.schema import Scenario
from switchyard.store import Store
from switchyard.store import store as store_module

ROOT = Path(__file__).parent.parent
TOKEN = "test-token-0123456789abcdef"
API = ROOT / "frontend" / "src" / "api"


def check[M: BaseModel](response: httpx.Response, model: type[M], status: int = 200) -> M:
    """The response has the status and matches the documented model exactly."""
    assert response.status_code == status, response.text
    return model.model_validate_json(response.content)


def problem(response: httpx.Response, status: int, slug: str) -> s.Problem:
    assert response.headers["content-type"] == "application/problem+json"
    body = check(response, s.Problem, status)
    assert body.type == f"urn:switchyard:problem:{slug}"
    return body


def shift(delta: int, train: str = "T1") -> dict[str, Any]:
    return {"op": "shift", "train": train, "from_call": "c1", "from_event": "arr", "delta_s": delta}


def request_for(base_rev: int) -> Any:
    from switchyard.edit import EditRequest
    from switchyard.model import parse_model

    return parse_model(json.dumps(edit(base_rev, shift(60))).encode(), EditRequest)


def edit(base_rev: int, *operations: dict[str, Any], label: str = "edit") -> dict[str, Any]:
    return {"base_rev": base_rev, "label": label, "operations": list(operations)}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "api.sqlite3")


def make_client(store: Store, **headers: str) -> TestClient:
    app = create_app(store, token=TOKEN)
    return TestClient(
        app,
        base_url="http://127.0.0.1:8765",
        headers={TOKEN_HEADER: TOKEN, **headers},
        raise_server_exceptions=False,
    )


@pytest.fixture
def client(store: Store) -> Iterator[TestClient]:
    with make_client(store) as c:
        yield c


def create(client: TestClient, document: dict[str, Any] | None = None, name: str = "S") -> int:
    source = {"kind": "document", "document": document if document is not None else minimal()}
    response = client.post("/api/scenarios", json={"name": name, "source": source})
    return check(response, s.Commit, 201).scenario_id


# --- local security --------------------------------------------------------------------


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.nip.io", "192.168.1.5:8765", ""])
def test_non_loopback_hosts_are_refused(client: TestClient, host: str) -> None:
    response = client.get("/api/scenarios", headers={"Host": host})
    problem(response, 421, "host-not-allowed")
    problem(client.get("/", headers={"Host": host}), 421, "host-not-allowed")


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765", "localhost"])
def test_loopback_hosts_are_served(client: TestClient, host: str) -> None:
    assert client.get("/api/scenarios", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN + "x"])
def test_api_requires_the_launch_token(store: Store, token: str | None) -> None:
    with TestClient(create_app(store, token=TOKEN), base_url="http://127.0.0.1") as c:
        headers = {} if token is None else {TOKEN_HEADER: token}
        problem(c.get("/api/scenarios", headers=headers), 401, "token-required")
        problem(c.post("/api/scenarios", headers=headers, json={}), 401, "token-required")


def test_a_served_app_needs_a_real_token(store: Store) -> None:
    with pytest.raises(ValueError, match="token"):
        create_app(store, token="")


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/x-www-form-urlencoded"])
def test_writes_must_be_json(client: TestClient, content_type: str | None) -> None:
    headers = {} if content_type is None else {"Content-Type": content_type}
    body = json.dumps(
        {"name": "S", "source": {"kind": "sample", "generator": "regional", "seed": 1}}
    )
    response = client.post("/api/scenarios", content=body, headers=headers)
    problem(response, 415, "json-required")
    assert client.get("/api/scenarios").json() == []


def test_no_cross_origin_access(client: TestClient) -> None:
    preflight = client.options(
        "/api/scenarios",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code >= 400
    response = client.get("/api/scenarios", headers={"Origin": "http://evil.example"})
    assert not any(h.lower().startswith("access-control-") for h in preflight.headers)
    assert not any(h.lower().startswith("access-control-") for h in response.headers)


def test_the_page_carries_the_token_and_a_policy(store: Store) -> None:
    with TestClient(create_app(store, token=TOKEN), base_url="http://localhost:8765") as c:
        page = c.get("/")
    assert page.status_code == 200
    assert f'<meta name="switchyard-token" content="{TOKEN}">' in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"


def test_the_page_serves_the_built_frontend(store: Store, tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><head><title>W</title></head><body></body></html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    with TestClient(create_app(store, token=TOKEN, frontend=dist), base_url="http://[::1]") as c:
        assert TOKEN in c.get("/").text
        assert c.get("/assets/app.js").text == "console.log(1)"


def test_oversized_bodies_are_refused(client: TestClient) -> None:
    response = client.post(
        "/api/scenarios",
        content=b"{}",
        headers={"Content-Type": "application/json", "Content-Length": str(10**9)},
    )
    problem(response, 413, "too-large")


def test_no_interactive_documentation_is_served(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json", "/api/openapi.json"):
        assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/api", "//api/scenarios", "/API/scenarios", "/docs", "/x"])
def test_everything_but_the_page_needs_the_token(store: Store, path: str) -> None:
    with TestClient(create_app(store, token=TOKEN), base_url="http://127.0.0.1") as c:
        problem(c.get(path), 401, "token-required")
        problem(c.post("/", json={}), 401, "token-required")


# --- scenarios and strict parsing ----------------------------------------------------------


def test_create_from_a_document_and_from_a_sample(client: TestClient) -> None:
    sid = create(client, name="Minimal")
    sample = client.post(
        "/api/scenarios",
        json={
            "name": "Regional",
            "description": "seed 7",
            "source": {"kind": "sample", "generator": "regional", "seed": 7},
        },
    )
    commit = check(sample, s.Commit, 201)
    assert commit.kind == "create"
    assert sample.headers["location"] == f"/api/scenarios/{commit.scenario_id}"
    listing = check(client.get("/api/scenarios"), s.ScenarioList).root
    assert [(i.id, i.name, i.head_rev) for i in listing] == [
        (sid, "Minimal", 1),
        (commit.scenario_id, "Regional", 1),
    ]
    renamed = client.patch(f"/api/scenarios/{sid}", json={"name": "Renamed"})
    assert check(renamed, s.ScenarioInfo).name == "Renamed"
    assert check(client.get("/api/meta"), s.Meta).rules_version >= 3


@pytest.mark.parametrize(
    ("body", "code", "pointer"),
    [
        (b'{"name": "S", "name": "T", "source": {}}', "json.duplicate_key", None),
        (
            b'{"name": "S", "source": {"kind": "sample", "generator": "regional", "seed": 1.0}}',
            "json.float",
            None,
        ),
        (
            b'{"name": "S", "source": {"kind": "sample", "generator": "regional", "seed": "1"}}',
            "schema.int_type",
            "/source/seed",
        ),
        (
            b'{"name": "S", "source": {"kind": "sample", "generator": "regional", "seed": true}}',
            "schema.int_type",
            "/source/seed",
        ),
        (
            b'{"name": "S", "extra": 1, "source": {"kind": "sample", "generator": "regional",'
            b' "seed": 1}}',
            "schema.extra_forbidden",
            "/extra",
        ),
        (b"[]", "json.syntax", ""),
        (b'{"name": ', "json.syntax", None),
    ],
)
def test_bodies_are_parsed_strictly_from_raw_json(
    client: TestClient, body: bytes, code: str, pointer: str | None
) -> None:
    response = client.post(
        "/api/scenarios", content=body, headers={"Content-Type": "application/json"}
    )
    issues = problem(response, 422, "invalid-request").errors
    assert (code, pointer) in {(i.code, i.pointer) for i in issues}, issues
    assert client.get("/api/scenarios").json() == []


@pytest.mark.parametrize(("body", "code"), JSON_REJECTIONS)
def test_the_malformed_json_corpus_is_rejected_by_the_api(
    client: TestClient, body: bytes, code: str
) -> None:
    sid = create(client)
    response = client.post(
        f"/api/scenarios/{sid}/edits", content=body, headers={"Content-Type": "application/json"}
    )
    assert problem(response, 422, "invalid-request").errors[0].code == code


@pytest.mark.parametrize(("body", "code", "pointer"), STRING_REJECTIONS)
def test_string_rules_apply_to_request_bodies(
    client: TestClient, body: bytes, code: str, pointer: str
) -> None:
    response = client.post(
        "/api/scenarios", content=body, headers={"Content-Type": "application/json"}
    )
    issues = problem(response, 422, "invalid-request").errors
    # A lone surrogate cannot be sent as UTF-8; problems show its escape sequence.
    shown = pointer.encode("utf-8", "backslashreplace").decode("utf-8")
    assert (code, shown) in {(i.code, i.pointer) for i in issues}


def test_document_errors_point_into_the_request(client: TestClient) -> None:
    document = minimal()
    document["trains"]["T1"]["path"][0]["track"] = "NOPE"
    response = client.post(
        "/api/scenarios", json={"name": "S", "source": {"kind": "document", "document": document}}
    )
    issues = problem(response, 422, "invalid-document").errors
    assert issues[0].pointer == "/source/document/trains/T1/path/0/track"


def test_documents_are_served_with_their_hash(client: TestClient) -> None:
    sid = create(client)
    response = client.get(f"/api/scenarios/{sid}/revisions/1/document")
    assert response.status_code == 200
    assert response.content == encode(minimal())
    Scenario.model_validate_json(response.content)
    etag = response.headers["etag"]
    assert etag == f'"{client.get(f"/api/scenarios/{sid}").json()["head_hash"]}"'


def test_no_response_is_cached_by_the_browser(store: Store, tmp_path: Path) -> None:
    """Another store served later on the same port reuses scenario and revision
    numbers, so a cached response could show the wrong scenario."""
    with make_client(store) as c:
        sid = create(c)
        c.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60)))
        rev = f"/api/scenarios/{sid}/revisions/1"
        paths = [
            "/",
            "/api/scenarios",
            f"/api/scenarios/{sid}",
            f"/api/scenarios/{sid}/revisions",
            f"{rev}/document",
            f"/api/scenarios/{sid}/revisions/2/batch",
            f"{rev}/validation",
            f"{rev}/views/time-distance?corridor=line",
            f"{rev}/views/occupation",
            f"{rev}/options/tracks?train=T1&call=c1",
            f"{rev}/options/paths?train=T1&from_call=c1&to_call=c3",
            f"/api/compare?a={sid}&a_rev=1&b={sid}&b_rev=2",
            "/api/scenarios/99",
        ]
        for path in paths:
            response = c.get(path)
            assert response.headers["cache-control"] == "no-store", path
        assert (
            c.post(f"/api/scenarios/{sid}/undo", json={"base_rev": 2}).headers["cache-control"]
            == "no-store"
        )


def test_history_is_one_consistent_snapshot(
    client: TestClient, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = create(client)
    # An edit that lands between two separate reads would show an old head with
    # a newer history; the endpoint must not read the store twice.
    original = Store._revisions

    def edit_in_between(self: Store, cx: Any, scenario_id: int) -> list[dict[str, Any]]:
        Store(self.path).commit_edit(scenario_id, request_for(1))
        return original(self, cx, scenario_id)

    monkeypatch.setattr(Store, "_revisions", edit_in_between)
    history = check(client.get(f"/api/scenarios/{sid}/revisions"), s.History)
    monkeypatch.undo()
    # The edit committed during the read, which still saw one consistent state.
    assert history.scenario.head_rev == history.revisions[-1].rev == 1
    assert store.head(sid) == 2


def test_method_not_allowed_keeps_allow(client: TestClient) -> None:
    response = client.request("DELETE", "/api/scenarios", json={})
    problem(response, 405, "http")
    assert set(response.headers["allow"].replace(" ", "").split(",")) == {"GET", "POST"}


def test_unknown_things_are_404_problems(client: TestClient) -> None:
    sid = create(client)
    for path in (
        "/api/scenarios/99",
        f"/api/scenarios/{sid}/revisions/9/document",
        f"/api/scenarios/{sid}/revisions/1/batch",
        f"/api/scenarios/{sid}/revisions/1/views/time-distance?corridor=nope",
        f"/api/scenarios/{sid}/revisions/1/views/occupation?location=nope",
        "/api/nothing-here",
    ):
        problem(client.get(path), 404, "http" if path == "/api/nothing-here" else "not-found")


def test_invalid_parameters_are_problems(client: TestClient) -> None:
    sid = create(client)
    response = client.get(f"/api/scenarios/{sid}/revisions/1/views/occupation?kind=platform")
    issues = problem(response, 422, "invalid-parameter").errors
    assert issues[0].parameter == "kind"


# --- edits ---------------------------------------------------------------------------------


def test_commit_reports_the_revision_and_its_validation(client: TestClient) -> None:
    sid = create(client)
    response = client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60), label="late"))
    result = check(response, s.CommitResult, 201)
    assert (result.committed.rev, result.committed.kind) == (2, "edit")
    assert response.headers["location"] == f"/api/scenarios/{sid}/revisions/2"
    assert isinstance(result.validation, s.ValidationOk)
    assert result.validation.report.document_hash == result.committed.document_hash
    batch = check(client.get(f"/api/scenarios/{sid}/revisions/2/batch"), s.RecordedBatch)
    assert [op.model_dump(exclude_none=True) for op in batch.operations] == [shift(60)]


def test_a_failed_validation_after_commit_does_not_hide_the_commit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = create(client)

    def broken(*_: Any) -> Any:
        raise RuntimeError("engine failure")

    monkeypatch.setattr(store_module, "validate", broken)
    response = client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60)))
    result = check(response, s.CommitResult, 201)
    assert result.committed.rev == 2
    assert isinstance(result.validation, s.ValidationFailed)
    assert "engine failure" in result.validation.detail
    assert client.get(f"/api/scenarios/{sid}").json()["head_rev"] == 2
    # The same holds for undo.
    response = client.post(f"/api/scenarios/{sid}/undo", json={"base_rev": 2})
    result = check(response, s.CommitResult, 201)
    assert (result.committed.rev, result.validation.status) == (3, "failed")
    monkeypatch.undo()
    report = check(client.get(f"/api/scenarios/{sid}/revisions/2/validation"), s.ValidationReport)
    assert report.verdict == "FEASIBLE"


def test_stale_edits_are_409_with_the_head(client: TestClient) -> None:
    sid = create(client)
    client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60)))
    for path, body in (
        ("edits", edit(1, shift(30))),
        ("edits:preview", edit(1, shift(30))),
        ("undo", {"base_rev": 1}),
        ("redo", {"base_rev": 1}),
    ):
        body_ = problem(
            client.post(f"/api/scenarios/{sid}/{path}", json=body), 409, "stale-revision"
        )
        assert body_.head_rev == 2


def test_invalid_batches_are_rejected_whole(client: TestClient, store: Store) -> None:
    sid = create(client)
    bad = {"op": "set_track", "train": "T1", "call": "c1", "track": "X"}
    response = client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60), bad))
    body = problem(response, 422, "edit-rejected")
    assert body.layer == "document"
    assert body.errors[0].pointer == "/trains/T1/path/0/track"
    response = client.post(
        f"/api/scenarios/{sid}/edits",
        json=edit(1, shift(60), {"op": "remove_turnback", "id": "TB9"}),
    )
    body = problem(response, 422, "edit-rejected")
    assert (body.layer, body.errors[0].pointer) == ("operation", "/operations/1/id")
    response = client.post(f"/api/scenarios/{sid}/edits", json=edit(1, {"op": "explode"}))
    problem(response, 422, "invalid-request")
    response = client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60), shift(-60)))
    problem(response, 422, "no-op-edit")
    response = client.post(f"/api/scenarios/{sid}/edits", json=edit(1))
    problem(response, 422, "invalid-request")
    assert store.head(sid) == 1
    assert len(store.revisions(sid)) == 1


def test_preview_uses_the_commit_pipeline_and_writes_nothing(
    client: TestClient, store: Store
) -> None:
    sid = create(client)
    late = edit(1, shift(240, "T2"))
    response = client.post(f"/api/scenarios/{sid}/edits:preview?corridor=line", json=late)
    preview = check(response, s.PreviewResult)
    assert store.head(sid) == 1
    assert preview.base_rev == 1
    assert preview.comparison.destination_delay.total_s == 240
    assert preview.time_distance is not None
    assert preview.time_distance.document_hash == preview.document_hash
    committed = check(client.post(f"/api/scenarios/{sid}/edits", json=late), s.CommitResult, 201)
    assert committed.committed.document_hash == preview.document_hash
    assert isinstance(committed.validation, s.ValidationOk)
    assert committed.validation.report == preview.validation
    view = check(
        client.get(f"/api/scenarios/{sid}/revisions/2/views/occupation?kind=section"),
        s.OccupationView,
    )
    response = client.post(
        f"/api/scenarios/{sid}/edits:preview?occupation=true&kind=section",
        json=edit(1, shift(240, "T2")),
    )
    assert response.status_code == 409
    again = check(
        client.post(
            f"/api/scenarios/{sid}/edits:preview?occupation=true&kind=section",
            json=edit(2, shift(-240, "T2")),
        ),
        s.PreviewResult,
    )
    assert again.time_distance is None
    assert again.occupation is not None
    assert again.occupation.document_hash != view.document_hash
    # Rejections are the same as for commits.
    response = client.post(f"/api/scenarios/{sid}/edits:preview", json=edit(2, shift(0)))
    problem(response, 422, "no-op-edit")


# --- undo, redo and branches --------------------------------------------------------------


def test_undo_and_redo_survive_a_server_restart(store: Store) -> None:
    with make_client(store) as c:
        sid = create(c)
        c.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60)))
        c.post(f"/api/scenarios/{sid}/edits", json=edit(2, shift(60)))
        check(c.post(f"/api/scenarios/{sid}/undo", json={"base_rev": 3}), s.CommitResult, 201)
    with make_client(Store(store.path)) as c:
        info = check(c.get(f"/api/scenarios/{sid}/revisions"), s.History)
        assert (info.scenario.undo.target_rev, info.scenario.redo.target_rev) == (2, 3)
        assert [r.kind for r in info.revisions] == ["import", "edit", "edit", "undo"]
        redo = check(
            c.post(f"/api/scenarios/{sid}/redo", json={"base_rev": 4}), s.CommitResult, 201
        )
        third = c.get(f"/api/scenarios/{sid}/revisions/3/document").content
        assert c.get(f"/api/scenarios/{sid}/revisions/5/document").content == third
        assert redo.committed.document_hash == info.revisions[2].document_hash
        problem(c.post(f"/api/scenarios/{sid}/redo", json={"base_rev": 5}), 409, "nothing-to-redo")


def test_branches_are_isolated(client: TestClient) -> None:
    sid = create(client)
    client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(60)))
    branch = check(
        client.post(f"/api/scenarios/{sid}/branch", json={"rev": 1, "name": "What if"}),
        s.Commit,
        201,
    )
    bid = branch.scenario_id
    problem(client.post(f"/api/scenarios/{bid}/undo", json={"base_rev": 1}), 409, "nothing-to-undo")
    client.post(f"/api/scenarios/{bid}/edits", json=edit(1, shift(-120)))
    client.post(f"/api/scenarios/{sid}/edits", json=edit(2, shift(600)))
    arrivals = {}
    for scenario in (sid, bid):
        head = client.get(f"/api/scenarios/{scenario}").json()["head_rev"]
        document = client.get(f"/api/scenarios/{scenario}/revisions/{head}/document").json()
        arrivals[scenario] = document["trains"]["T1"]["path"][0]["arr"]
    assert arrivals == {sid: 3660, bid: 2880}
    info = check(client.get(f"/api/scenarios/{bid}"), s.ScenarioInfo)
    assert info.origin == s.Origin(scenario_id=sid, rev=1)


# --- views, options and comparison ---------------------------------------------------------


def test_views(client: TestClient) -> None:
    sid = create(client, with_turnback(minimal()))
    base = f"/api/scenarios/{sid}/revisions/1"
    view = check(client.get(f"{base}/views/time-distance?corridor=line"), s.TimeDistanceView)
    lines = {t.train: t.runs for t in view.trains}
    assert lines["T1"][0][:3] == [[3000, 0], [3600, 0], [3900, 5000]]
    assert lines["T2"][0][-1] == [6600, 0]
    assert {b.resource.id for b in view.blocks} >= {"S1", "S2", "A.1", "B.1"}
    occupation = check(
        client.get(f"{base}/views/occupation?kind=station_track&location=B"), s.OccupationView
    )
    [row] = occupation.rows
    assert row.id == "B.1"
    # The merged turnback occupation serves both trains.
    assert [(b.train, b.services) for b in row.bars] == [("T1", ["T1", "T2"])]
    everything = check(client.get(f"{base}/views/occupation"), s.OccupationView)
    assert {r.kind for r in everything.rows} == {"section", "station_track", "zone"}


def test_view_conflicts_and_disruptions(client: TestClient) -> None:
    document = minimal()
    document["disruptions"]["X1"] = {
        "kind": "closure",
        "resource": {"kind": "section", "id": "S2"},
        "window": {"start": 0, "end": 1000},
    }
    document["trains"]["T2"]["path"][0]["dep"] = 3100
    document["trains"]["T2"]["path"][0]["arr"] = 3000
    document["trains"]["T2"]["path"][2].update(arr=3400, dep=3400)
    document["trains"]["T2"]["path"][4]["arr"] = 3700
    sid = create(client, document)
    view = check(
        client.get(f"/api/scenarios/{sid}/revisions/1/views/time-distance?corridor=line"),
        s.TimeDistanceView,
    )
    assert [(d.id, d.chainage) for d in view.disruptions] == [("X1", [5000, 10000])]
    report = client.get(f"/api/scenarios/{sid}/revisions/1/validation").json()
    on_corridor = {c["key"] for c in report["conflicts"]}
    assert on_corridor
    assert {c.key for c in view.conflicts} == on_corridor
    for mark in view.conflicts:
        assert mark.window[0] < mark.window[1]


def test_options(client: TestClient) -> None:
    sid = create(client)
    base = f"/api/scenarios/{sid}/revisions/1/options"
    tracks = check(client.get(f"{base}/tracks?train=T1&call=c1"), s.TrackOptions).root
    assert [(t.track, t.current) for t in tracks] == [("A.1", True), ("A.2", False)]
    paths = check(client.get(f"{base}/paths?train=T1&from_call=c1&to_call=c3"), s.PathOptions).root
    assert paths[0].current
    problem(client.get(f"{base}/tracks?train=T9&call=c1"), 422, "invalid-option-request")


def test_compare_is_deterministic_and_matches_the_cli(client: TestClient, tmp_path: Path) -> None:
    sid = create(client)
    client.post(f"/api/scenarios/{sid}/edits", json=edit(1, shift(120)))
    url = f"/api/compare?a={sid}&a_rev=1&b={sid}&b_rev=2"
    first, second = client.get(url), client.get(url)
    assert first.content == second.content
    comparison = check(first, s.Comparison)
    assert comparison.passenger_arrival_delay.calls_delayed == 3
    paths = []
    for rev in (1, 2):
        path = tmp_path / f"{rev}.json"
        path.write_bytes(client.get(f"/api/scenarios/{sid}/revisions/{rev}/document").content)
        paths.append(str(path))
    cli = subprocess.run(
        [sys.executable, "-m", "switchyard", "diff", *paths, "--json"],
        capture_output=True,
        check=False,
        cwd=ROOT,
    )
    assert json.loads(cli.stdout) == first.json()


# --- the OpenAPI document ------------------------------------------------------------------


def test_the_committed_openapi_document_and_types_are_current() -> None:
    document = openapi_document()
    for path, text in (
        (API / "openapi.json", openapi_text(document)),
        (API / "types.ts", typescript_declarations(document)),
    ):
        assert path.read_text(encoding="utf-8") == text, "run: uv run python scripts/gen_api.py"


def test_request_bodies_are_documented_but_not_parsed_by_the_framework() -> None:
    document = openapi_document()
    body = document["paths"]["/api/scenarios/{scenario_id}/edits"]["post"]["requestBody"]
    assert body["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/EditRequest"
    }
    assert "EditRequest" in document["components"]["schemas"]


# --- a real server, edited concurrently from the API and the command line -------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[str, str, Path]]:
    db = tmp_path / "served.sqlite3"
    port = _free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "switchyard", "serve", str(db), "--port", str(port), "--no-browser"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(200):
            try:
                page = httpx.get(url + "/", timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.05)
        else:
            raise AssertionError("server did not start")
        match = re.search(r'name="switchyard-token" content="([^"]+)"', page.text)
        assert match is not None
        yield url, match.group(1), db
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.parametrize("api_delay_s", [0.0, 0.1, 0.15, 0.2, 0.3])
def test_concurrent_edits_from_the_api_and_the_cli(
    server: tuple[str, str, Path], tmp_path: Path, api_delay_s: float
) -> None:
    """Three CLI processes and four API requests all edit revision 1 at once.

    The CLI processes start first; the API requests follow after a delay, so
    that across the parameters either side can win. Exactly one edit commits.
    """
    url, token, db = server
    headers = {TOKEN_HEADER: token}
    created = httpx.post(
        url + "/api/scenarios",
        headers=headers,
        json={"name": "S", "source": {"kind": "document", "document": minimal()}},
    )
    sid = created.json()["scenario_id"]
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps(edit(1, shift(300), label="cli")))

    statuses: list[int] = []
    barrier = threading.Barrier(5)

    def api(n: int) -> None:
        barrier.wait()
        time.sleep(api_delay_s)
        response = httpx.post(
            f"{url}/api/scenarios/{sid}/edits",
            headers=headers,
            json=edit(1, shift(10 * (n + 1)), label=f"api {n}"),
            timeout=60,
        )
        statuses.append(response.status_code)

    threads = [threading.Thread(target=api, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    cli = [
        subprocess.Popen(
            [sys.executable, "-m", "switchyard", "db", str(db), "edit", str(sid), str(batch)],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(3)
    ]
    barrier.wait()
    codes = [p.wait(timeout=120) for p in cli]
    for thread in threads:
        thread.join()
    assert set(statuses) <= {201, 409}
    assert set(codes) <= {0, 6}
    assert statuses.count(201) + codes.count(0) == 1, (statuses, codes)
    history = httpx.get(f"{url}/api/scenarios/{sid}/revisions", headers=headers).json()
    assert [r["rev"] for r in history["revisions"]] == [1, 2]
    winner = history["revisions"][1]["summary"]
    assert (winner == "cli") if 0 in codes else winner.startswith("api ")


def test_typescript_unions_are_parenthesized_only_where_needed() -> None:
    nullable_list = {
        "anyOf": [
            {"type": "array", "items": {"enum": ["a", "b"]}},
            {"type": "null"},
        ]
    }
    assert ts_type(nullable_list) == '("a" | "b")[] | null'
    assert ts_type({"type": "array", "items": {"$ref": "#/x/Bar"}}) == "Bar[]"
    assert ts_type({"type": "object", "additionalProperties": {"type": "integer"}}) == (
        "Record<string, number>"
    )


@pytest.mark.parametrize(
    "schema",
    [
        {"allOf": [{"type": "string"}]},
        {"type": ["string", "null"]},
        {"type": "array"},
        {"type": "array", "prefixItems": [{"type": "string"}]},
        {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": True},
        {"not": {"type": "string"}},
        {"$ref": "#/x/A", "type": "object"},
    ],
)
def test_the_type_generator_refuses_what_it_cannot_translate(schema: dict[str, Any]) -> None:
    with pytest.raises(UnsupportedSchema):
        ts_type(schema)
