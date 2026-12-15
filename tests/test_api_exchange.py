"""Export downloads and the CSV retime endpoint of the local API."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from builders import minimal
from switchyard.api import TOKEN_HEADER, create_app
from switchyard.api import schemas as s
from switchyard.edit import EditRequest
from switchyard.exchange import timetable_csv
from switchyard.model import parse_model, validate_data
from switchyard.store import Store

TOKEN = "test-token-0123456789abcdef"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "exchange.sqlite3")


@pytest.fixture
def client(store: Store) -> Iterator[TestClient]:
    app = create_app(store, token=TOKEN)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8765",
        headers={TOKEN_HEADER: TOKEN},
        raise_server_exceptions=False,
    ) as c:
        yield c


def conflicted() -> dict[str, Any]:
    data = minimal()
    data["trains"]["T3"] = copy.deepcopy(data["trains"]["T1"])
    return data


def create(client: TestClient, document: dict[str, Any], name: str = "Minimal") -> int:
    source = {"kind": "document", "document": document}
    response = client.post("/api/scenarios", json={"name": name, "source": source})
    assert response.status_code == 201, response.text
    sid: int = response.json()["scenario_id"]
    return sid


def shift_t3(client: TestClient, sid: int, base_rev: int, delta: int) -> None:
    operation = {
        "op": "shift",
        "train": "T3",
        "from_call": "c1",
        "from_event": "arr",
        "delta_s": delta,
    }
    body = {"base_rev": base_rev, "label": "move T3", "operations": [operation]}
    assert client.post(f"/api/scenarios/{sid}/edits", json=body).status_code == 201


def problem(response: Any, status: int, slug: str) -> s.Problem:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body = s.Problem.model_validate_json(response.content)
    assert body.type == f"urn:switchyard:problem:{slug}"
    return body


# --- exports -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ext", "media"),
    [
        ("json", "application/json"),
        ("csv", "text/csv; charset=utf-8"),
        ("html", "text/html; charset=utf-8"),
    ],
)
def test_exports_are_downloads(client: TestClient, ext: str, media: str) -> None:
    sid = create(client, conflicted())
    response = client.get(f"/api/scenarios/{sid}/revisions/1/export.{ext}")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == media
    assert response.headers["content-disposition"] == (
        f'attachment; filename="switchyard-{sid}-r1.{ext}"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_export_contents(client: TestClient) -> None:
    sid = create(client, conflicted())
    rev = f"/api/scenarios/{sid}/revisions/1"
    document = validate_data(conflicted())
    as_json = client.get(f"{rev}/export.json")
    assert json.loads(as_json.content) == conflicted()
    assert as_json.content.endswith(b"}\n")
    assert b'\n  "disruptions"' in as_json.content
    assert client.get(f"{rev}/export.csv").content == timetable_csv(document).encode("utf-8")
    report = client.get(f"{rev}/export.html")
    assert report.headers["content-security-policy"].startswith("default-src 'none'")
    html = report.text
    assert html.startswith("<!DOCTYPE html>")
    assert "<title>Minimal, revision 1</title>" in html
    assert "verdict-CONFLICTED" in html
    assert "Comparison" not in html


def test_html_export_with_a_comparison(client: TestClient) -> None:
    sid = create(client, conflicted())
    shift_t3(client, sid, 1, 900)
    other = create(client, minimal(), name="Other")
    path = f"/api/scenarios/{sid}/revisions/2/export.html"
    html = client.get(f"{path}?compare_scenario={sid}&compare_rev=1").text
    assert "Compared with Minimal, revision 1 (before)" in html
    assert "+900 s" in html
    across = client.get(f"{path}?compare_scenario={other}&compare_rev=1")
    assert "Compared with Other, revision 1 (before)" in across.text
    for query in (f"compare_scenario={sid}", "compare_rev=1"):
        issues = problem(client.get(f"{path}?{query}"), 422, "invalid-parameter").errors
        assert issues[0].parameter in ("compare_scenario", "compare_rev")
    problem(client.get(f"{path}?compare_scenario={sid}&compare_rev=0"), 422, "invalid-parameter")
    problem(client.get(f"{path}?compare_scenario={sid}&compare_rev=9"), 404, "not-found")


@pytest.mark.parametrize("ext", ["json", "csv", "html"])
def test_unknown_revisions_are_404(client: TestClient, ext: str) -> None:
    sid = create(client, minimal())
    for path in (
        f"/api/scenarios/{sid}/revisions/9/export.{ext}",
        f"/api/scenarios/99/revisions/1/export.{ext}",
    ):
        response = client.get(path)
        problem(response, 404, "not-found")
        assert response.headers["cache-control"] == "no-store"


# --- retime ----------------------------------------------------------------------------------


def retime(client: TestClient, sid: int, body: dict[str, Any]) -> Any:
    return client.post(f"/api/scenarios/{sid}/retime", json=body)


def edited_csv(client: TestClient, sid: int, rev: int) -> str:
    text = client.get(f"/api/scenarios/{sid}/revisions/{rev}/export.csv").text
    return text.replace("01:40:00,01:50:00", "01:41:00,01:52:00")


def test_retime_prepares_an_edit_request_without_committing(
    client: TestClient, store: Store
) -> None:
    sid = create(client, minimal())
    response = retime(
        client, sid, {"base_rev": 1, "label": "Later", "csv": edited_csv(client, sid, 1)}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body == {
        "base_rev": 1,
        "label": "Later",
        "operations": [{"op": "set_times", "train": "T2", "call": "c3", "arr": 6060, "dep": 6720}],
    }
    parse_model(response.content, EditRequest)
    assert store.head(sid) == 1
    commit = client.post(f"/api/scenarios/{sid}/edits", json=body)
    assert commit.status_code == 201, commit.text
    after = client.get(f"/api/scenarios/{sid}/revisions/2/export.csv").text
    assert after == edited_csv(client, sid, 1)


def test_retime_with_a_bom_and_line_breaks_inside_json(client: TestClient) -> None:
    sid = create(client, minimal())
    text = "\ufefftrain,call,arr,dep\r\nT1,c1,00:51:00,01:00:00\r\n"
    response = retime(client, sid, {"base_rev": 1, "label": "x", "csv": text})
    assert response.status_code == 200, response.text
    assert response.json()["operations"][0]["arr"] == 3060


def test_retime_on_a_stale_revision_is_409(client: TestClient) -> None:
    sid = create(client, conflicted())
    shift_t3(client, sid, 1, 900)
    response = retime(client, sid, {"base_rev": 1, "label": "x", "csv": edited_csv(client, sid, 1)})
    assert problem(response, 409, "stale-revision").head_rev == 2
    later = retime(client, sid, {"base_rev": 3, "label": "x", "csv": edited_csv(client, sid, 2)})
    assert problem(later, 409, "stale-revision").head_rev == 2
    problem(retime(client, 99, {"base_rev": 1, "label": "x", "csv": ""}), 404, "not-found")


def test_retime_rejections_point_at_rows(client: TestClient) -> None:
    sid = create(client, minimal())
    text = "train,call,arr,dep\nT9,c1,,\nT1,c1,25:61:00,\nT1,c2,01:05:00,01:06:00\nT1,c2,,\n"
    body = problem(
        retime(client, sid, {"base_rev": 1, "label": "x", "csv": text}), 422, "retime-rejected"
    )
    assert [(e.code, e.pointer) for e in body.errors] == [
        ("retime.unknown_train", "/rows/1/train"),
        ("retime.time", "/rows/2/arr"),
        ("retime.duplicate", "/rows/4/call"),
    ]
    header = retime(client, sid, {"base_rev": 1, "label": "x", "csv": "train,call\n"})
    assert {(e.code, e.pointer) for e in problem(header, 422, "retime-rejected").errors} == {
        ("retime.header", "/header")
    }
    same = client.get(f"/api/scenarios/{sid}/revisions/1/export.csv").text
    nothing = retime(client, sid, {"base_rev": 1, "label": "x", "csv": same})
    assert problem(nothing, 422, "retime-rejected").errors[0].code == "retime.no_changes"


@pytest.mark.parametrize(
    ("raw", "code", "pointer"),
    [
        (b'{"base_rev": 1, "label": "x"}', "schema.missing", "/csv"),
        (
            b'{"base_rev": 1, "label": "x", "csv": "", "extra": 1}',
            "schema.extra_forbidden",
            "/extra",
        ),
        (b'{"base_rev": "1", "label": "x", "csv": ""}', "schema.int_type", "/base_rev"),
        (b'{"base_rev": 0, "label": "x", "csv": ""}', "schema.greater_than_equal", "/base_rev"),
        (b'{"base_rev": 1, "label": "", "csv": ""}', "schema.string_too_short", "/label"),
        (b'{"base_rev": 1, "label": "x", "csv": "", "csv": ""}', "json.duplicate_key", None),
        (b'{"base_rev": 1.0, "label": "x", "csv": ""}', "json.float", None),
        (b'{"base_rev": 1, "label": "a\\nb", "csv": ""}', "json.string_control", "/label"),
        (b'{"base_rev": 1, "label": "x", "csv": "a\\u0000b"}', "json.string_control", "/csv"),
    ],
)
def test_retime_requests_are_parsed_strictly(
    client: TestClient, raw: bytes, code: str, pointer: str | None
) -> None:
    sid = create(client, minimal())
    response = client.post(
        f"/api/scenarios/{sid}/retime", content=raw, headers={"Content-Type": "application/json"}
    )
    errors = problem(response, 422, "invalid-request").errors
    assert (errors[0].code, errors[0].pointer) == (code, pointer)


def test_exports_and_retime_are_documented() -> None:
    from switchyard.api import openapi_document

    paths = openapi_document()["paths"]
    rev = "/api/scenarios/{scenario_id}/revisions/{rev}"
    for ext, media in (("json", "application/json"), ("csv", "text/csv"), ("html", "text/html")):
        content = paths[f"{rev}/export.{ext}"]["get"]["responses"]["200"]["content"]
        assert list(content) == [media]
    post = paths["/api/scenarios/{scenario_id}/retime"]["post"]
    assert post["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RetimeRequest"
    }
    assert post["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/EditRequest"
    }
