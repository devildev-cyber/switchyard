"""The local HTTP API (docs/architecture.md §6).

Request bodies are read raw and parsed by the same strict parser as scenario
documents, so the API accepts exactly what the CLI accepts. Every edit,
preview, undo and redo goes through the store, which runs the one edit
pipeline. A commit and the validation of the committed revision are
reported separately: once the store has committed, nothing that happens
afterwards can turn the response into an error.
"""

from __future__ import annotations

import secrets
import threading
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.routing import Match
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from switchyard import __version__
from switchyard.api import schemas
from switchyard.compare import compare
from switchyard.edit import (
    EditRejected,
    EditRequest,
    OptionError,
    RevisionRequest,
    path_options,
    track_options,
)
from switchyard.engine import RULES_VERSION, Report, validate
from switchyard.engine.views import UnknownView, time_distance
from switchyard.engine.views import occupation as occupation_view_of
from switchyard.exchange import RetimeRejected, report_html, retime_batch, timetable_csv
from switchyard.model import (
    InvalidDocument,
    Issue,
    Scenario,
    document_bytes,
    document_hash,
    document_pretty_bytes,
    parse_model,
    validate_data,
)
from switchyard.model.canonical import MAX_DOCUMENT_BYTES, sha256_hex
from switchyard.model.schema import FORMAT_VERSION, ResourceKind
from switchyard.store import (
    NoOpEdit,
    NothingToRedo,
    NothingToUndo,
    RevisionNotFound,
    ScenarioNotFound,
    StaleRevision,
    Store,
    StoreCorrupt,
)
from switchyard.store.store import SCHEMA_VERSION
from switchyard.synth import generate_regional

TOKEN_HEADER = "X-Switchyard-Token"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
MAX_BODY_BYTES = MAX_DOCUMENT_BYTES + 64 * 1024
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PROBLEM = "application/problem+json"
PAGE_POLICY = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
# An exported report needs nothing but its inline styles.
REPORT_POLICY = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"


def _printable(value: Any) -> Any:
    """Text that UTF-8 can encode. Problems may quote rejected input, such as a lone
    surrogate, which is shown as its escape sequence instead."""
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, list):
        return [_printable(v) for v in value]
    if isinstance(value, dict):
        return {k: _printable(v) for k, v in value.items()}
    return value


class ApiProblem(Exception):
    """An error response in RFC 9457 form."""

    def __init__(
        self,
        status: int,
        slug: str,
        title: str,
        detail: str,
        *,
        errors: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(detail)
        self.status, self.slug, self.title, self.detail = status, slug, title, detail
        self.errors = errors or []
        self.headers = headers
        self.extra = extra

    def response(self) -> JSONResponse:
        body = {
            "type": f"urn:switchyard:problem:{self.slug}",
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "errors": self.errors,
            **self.extra,
        }
        return JSONResponse(
            _printable(body), status_code=self.status, media_type=PROBLEM, headers=self.headers
        )


def _issues(issues: list[Issue] | tuple[Issue, ...], prefix: str = "") -> list[dict[str, Any]]:
    return [
        {
            "code": i.code,
            "pointer": None if i.pointer is None else prefix + i.pointer,
            "parameter": None,
            "message": i.message,
        }
        for i in issues
    ]


# --- local security --------------------------------------------------------------------


def _host_name(host: str) -> str:
    if host.startswith("["):
        return host[: host.find("]") + 1]
    return host.rsplit(":", 1)[0] if ":" in host else host


class LocalGuard:
    """Admit only loopback requests that carry the launch token.

    - The ``Host`` must be a loopback name, which defeats DNS rebinding.
    - Every request except for the page and its assets must carry the token
      in ``X-Switchyard-Token``.
      A cross-origin page cannot send that header without a CORS preflight,
      and the server answers no preflight.
    - Writes must be ``application/json``, which a plain HTML form cannot send.
    """

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app, self.token = app, token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # no websockets
        headers = Headers(scope=scope)
        problem = self._check(scope, headers)
        if problem is not None:
            await problem.response()(scope, receive, send)
            return

        async def secured(message: Message) -> None:
            if message["type"] == "http.response.start":
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                ]
                names = {k.lower() for k, _ in message.get("headers", [])}
                if b"cache-control" not in names:
                    extra.append((b"cache-control", b"no-store"))
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, secured)

    def _check(self, scope: Scope, headers: Headers) -> ApiProblem | None:
        if _host_name(headers.get("host", "")) not in LOOPBACK_HOSTS:
            return ApiProblem(
                421, "host-not-allowed", "Host not allowed", "this server answers loopback only"
            )
        path: str = scope["path"]
        if scope["method"] in ("GET", "HEAD") and (path == "/" or path.startswith("/assets/")):
            return None  # the page, which carries the token, and its assets
        offered = headers.get(TOKEN_HEADER.lower(), "")
        if not self.token or not secrets.compare_digest(offered.encode(), self.token.encode()):
            return ApiProblem(
                401, "token-required", "Token required", f"missing or wrong {TOKEN_HEADER}"
            )
        if scope["method"] in WRITE_METHODS:
            media = headers.get("content-type", "").split(";")[0].strip().lower()
            if media != "application/json":
                return ApiProblem(
                    415, "json-required", "JSON required", "write requests must be application/json"
                )
            length = headers.get("content-length")
            if length is not None and length.isdigit() and int(length) > MAX_BODY_BYTES:
                return ApiProblem(413, "too-large", "Request too large", "the body is too large")
        return None


async def _body(request: Request) -> bytes:
    """The raw request body, read with a size limit."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise ApiProblem(413, "too-large", "Request too large", "the body is too large")
        chunks.append(chunk)
    return b"".join(chunks)


# --- reports -------------------------------------------------------------------------


class ReportCache:
    """Validation reports with their compiled form, by document hash, for views."""

    def __init__(self, size: int = 16) -> None:
        self._items: OrderedDict[str, Report] = OrderedDict()
        self._lock = threading.Lock()
        self._size = size

    def get(self, scenario: Scenario) -> Report:
        digest = document_hash(scenario)
        with self._lock:
            if digest in self._items:
                self._items.move_to_end(digest)
                return self._items[digest]
        report = validate(scenario)
        with self._lock:
            self._items[digest] = report
            while len(self._items) > self._size:
                self._items.popitem(last=False)
        return report


# --- application ---------------------------------------------------------------------


def _doc(model: type[BaseModel], status: int = 200) -> dict[int | str, dict[str, Any]]:
    return {status: {"model": model}, "default": {"model": schemas.Problem}}


def _download_doc(media: str, schema: dict[str, Any]) -> dict[int | str, dict[str, Any]]:
    return {
        200: {"description": "A file to save", "content": {media: {"schema": schema}}},
        "default": {"model": schemas.Problem},
    }


def _body_schema(model: type[BaseModel]) -> dict[str, Any]:
    ref = {"$ref": f"#/components/schemas/{model.__name__}"}
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": ref}}}}


def create_app(
    store: Store | None = None, *, token: str = "", frontend: Path | None = None
) -> FastAPI:
    """The application. ``store`` is None only to produce the OpenAPI document."""
    if store is not None and len(token) < 16:
        raise ValueError("a served application needs a token of at least 16 characters")
    app = FastAPI(
        title="Switchyard",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    reports = ReportCache()

    def the_store() -> Store:
        if store is None:
            raise RuntimeError("this application has no store")
        return store

    def revision(scenario_id: int, rev: int) -> Scenario:
        return the_store().document(scenario_id, rev)[1]

    def reply(content: Any, status: int = 200, **headers: str) -> JSONResponse:
        return JSONResponse(content, status_code=status, headers=headers or None)

    def commit_result(commit: Any) -> JSONResponse:
        """Report a commit, then its validation. Validation failures never become errors."""
        try:
            outcome = {
                "status": "ok",
                "report": the_store().validation(commit.scenario_id, commit.rev),
            }
        except Exception as exc:  # the revision is stored whatever happens here
            outcome = {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}
        location = f"/api/scenarios/{commit.scenario_id}/revisions/{commit.rev}"
        return reply({"committed": commit.to_json(), "validation": outcome}, 201, Location=location)

    # --- error handling ------------------------------------------------------------------

    @app.exception_handler(ApiProblem)
    async def _problem(_: Request, exc: ApiProblem) -> Response:
        return exc.response()

    @app.exception_handler(InvalidDocument)
    async def _invalid(_: Request, exc: InvalidDocument) -> Response:
        return ApiProblem(
            422, "invalid-request", "Invalid request", str(exc), errors=_issues(exc.issues)
        ).response()

    @app.exception_handler(EditRejected)
    async def _rejected(_: Request, exc: EditRejected) -> Response:
        return ApiProblem(
            422,
            "edit-rejected",
            "Edit rejected",
            f"the batch was not applied: {exc}",
            errors=_issues(exc.issues),
            layer=exc.layer,
        ).response()

    @app.exception_handler(RetimeRejected)
    async def _retime_rejected(_: Request, exc: RetimeRejected) -> Response:
        return ApiProblem(
            422,
            "retime-rejected",
            "Retime rejected",
            f"the CSV was not imported: {exc}",
            errors=_issues(exc.issues),
        ).response()

    @app.exception_handler(StaleRevision)
    async def _stale(_: Request, exc: StaleRevision) -> Response:
        return ApiProblem(
            409, "stale-revision", "Stale revision", str(exc), head_rev=exc.head_rev
        ).response()

    @app.exception_handler(NoOpEdit)
    async def _noop(_: Request, exc: NoOpEdit) -> Response:
        return ApiProblem(422, "no-op-edit", "Edit changes nothing", str(exc)).response()

    @app.exception_handler(NothingToUndo)
    @app.exception_handler(NothingToRedo)
    async def _history(_: Request, exc: Exception) -> Response:
        slug = "nothing-to-undo" if isinstance(exc, NothingToUndo) else "nothing-to-redo"
        return ApiProblem(409, slug, "Nothing to do", str(exc)).response()

    @app.exception_handler(ScenarioNotFound)
    @app.exception_handler(RevisionNotFound)
    @app.exception_handler(UnknownView)
    async def _not_found(_: Request, exc: Exception) -> Response:
        return ApiProblem(404, "not-found", "Not found", str(exc)).response()

    @app.exception_handler(OptionError)
    async def _option(_: Request, exc: OptionError) -> Response:
        return ApiProblem(
            422, "invalid-option-request", "Invalid option request", str(exc)
        ).response()

    @app.exception_handler(StoreCorrupt)
    async def _corrupt(_: Request, exc: StoreCorrupt) -> Response:
        return ApiProblem(500, "store-corrupt", "Store integrity failure", str(exc)).response()

    @app.exception_handler(RequestValidationError)
    async def _parameters(_: Request, exc: RequestValidationError) -> Response:
        errors = [
            {
                "code": f"parameter.{e['type']}",
                "pointer": None,
                "parameter": str(e["loc"][-1]) if e.get("loc") else None,
                "message": e["msg"],
            }
            for e in exc.errors()
        ]
        return ApiProblem(
            422, "invalid-parameter", "Invalid parameter", "a parameter is invalid", errors=errors
        ).response()

    @app.exception_handler(HTTPException)
    async def _http(request: Request, exc: HTTPException) -> Response:
        detail = str(exc.detail)
        headers = dict(exc.headers or {})
        if exc.status_code == 405:
            # Every method of every route for this path, not only the first route's.
            methods: set[str] = set()
            for route in app.router.routes:
                match, _ = route.matches(request.scope)
                if match != Match.NONE:
                    methods |= getattr(route, "methods", None) or set()
            headers["Allow"] = ", ".join(sorted(methods))
        return ApiProblem(exc.status_code, "http", detail, detail, headers=headers).response()

    @app.exception_handler(Exception)
    async def _internal(_: Request, exc: Exception) -> Response:
        return ApiProblem(
            500, "internal-error", "Internal error", f"{type(exc).__name__}: {exc}"
        ).response()

    # --- scenarios -----------------------------------------------------------------------

    sid_path = "/api/scenarios/{scenario_id}"
    rev_path = sid_path + "/revisions/{rev}"

    @app.get("/api/meta", responses=_doc(schemas.Meta))
    def meta() -> Response:
        return reply(
            {
                "engine_version": __version__,
                "rules_version": RULES_VERSION,
                "format_version": FORMAT_VERSION,
                "store_schema_version": SCHEMA_VERSION,
            }
        )

    @app.get("/api/scenarios", responses=_doc(schemas.ScenarioList))
    def list_scenarios() -> Response:
        return reply(the_store().list_scenarios())

    @app.post(
        "/api/scenarios",
        status_code=201,
        responses=_doc(schemas.Commit, 201),
        openapi_extra=_body_schema(schemas.CreateScenarioRequest),
    )
    async def create_scenario(request: Request) -> Response:
        create = parse_model(await _body(request), schemas.CreateScenarioRequest)
        source = create.source
        if isinstance(source, schemas.DocumentSource):
            try:
                document = validate_data(source.document)
            except InvalidDocument as exc:
                raise ApiProblem(
                    422,
                    "invalid-document",
                    "Invalid document",
                    str(exc),
                    errors=_issues(exc.issues, "/source/document"),
                ) from None
            kind = "import"
        else:
            document = await run_in_threadpool(generate_regional, source.seed)
            kind = "create"
        commit = await run_in_threadpool(
            the_store().create_scenario, document, create.name, create.description, kind=kind
        )
        return reply(commit.to_json(), 201, Location=f"/api/scenarios/{commit.scenario_id}")

    @app.get(sid_path, responses=_doc(schemas.ScenarioInfo))
    def scenario(scenario_id: int) -> Response:
        return reply(the_store().scenario(scenario_id))

    @app.patch(
        sid_path,
        responses=_doc(schemas.ScenarioInfo),
        openapi_extra=_body_schema(schemas.RenameRequest),
    )
    async def rename(scenario_id: int, request: Request) -> Response:
        body = parse_model(await _body(request), schemas.RenameRequest)
        await run_in_threadpool(the_store().rename, scenario_id, body.name, body.description)
        return reply(await run_in_threadpool(the_store().scenario, scenario_id))

    @app.post(
        sid_path + "/branch",
        status_code=201,
        responses=_doc(schemas.Commit, 201),
        openapi_extra=_body_schema(schemas.BranchRequest),
    )
    async def branch(scenario_id: int, request: Request) -> Response:
        body = parse_model(await _body(request), schemas.BranchRequest)
        commit = await run_in_threadpool(
            the_store().branch, scenario_id, body.rev, body.name, body.description
        )
        return reply(commit.to_json(), 201, Location=f"/api/scenarios/{commit.scenario_id}")

    @app.get(sid_path + "/revisions", responses=_doc(schemas.History))
    def history(scenario_id: int) -> Response:
        return reply(the_store().history(scenario_id))

    # --- revisions -----------------------------------------------------------------------

    @app.get(rev_path + "/document", responses=_doc(Scenario))
    def document(scenario_id: int, rev: int, request: Request) -> Response:
        data = document_bytes(revision(scenario_id, rev))
        etag = f'"{sha256_hex(data)}"'
        headers = {"ETag": etag}
        return Response(data, media_type="application/json", headers=headers)

    @app.get(rev_path + "/batch", responses=_doc(schemas.RecordedBatch))
    def recorded_batch(scenario_id: int, rev: int) -> Response:
        batch = the_store().batch(scenario_id, rev)
        if batch is None:
            raise ApiProblem(
                404, "not-found", "Not found", f"revision {rev} is not an edit and has no batch"
            )
        return reply(batch)

    @app.get(rev_path + "/validation", responses=_doc(schemas.ValidationReport))
    def validation(scenario_id: int, rev: int) -> Response:
        return reply(the_store().validation(scenario_id, rev))

    @app.get(rev_path + "/views/time-distance", responses=_doc(schemas.TimeDistanceView))
    def time_distance_view(scenario_id: int, rev: int, corridor: str) -> Response:
        report = reports.get(revision(scenario_id, rev))
        return reply(time_distance(report, corridor))

    @app.get(rev_path + "/views/occupation", responses=_doc(schemas.OccupationView))
    def occupation_view(
        scenario_id: int,
        rev: int,
        kind: Annotated[ResourceKind | None, Query()] = None,
        location: str | None = None,
    ) -> Response:
        report = reports.get(revision(scenario_id, rev))
        return reply(occupation_view_of(report, kind=kind, location=location))

    @app.get(rev_path + "/options/tracks", responses=_doc(schemas.TrackOptions))
    def tracks(scenario_id: int, rev: int, train: str, call: str) -> Response:
        return reply(track_options(revision(scenario_id, rev), train, call))

    @app.get(rev_path + "/options/paths", responses=_doc(schemas.PathOptions))
    def paths(
        scenario_id: int,
        rev: int,
        train: str,
        from_call: str,
        to_call: str,
        limit: Annotated[int, Query(ge=1, le=32)] = 8,
    ) -> Response:
        options = path_options(revision(scenario_id, rev), train, from_call, to_call, limit=limit)
        return reply(options)

    # --- exports -------------------------------------------------------------------------

    def download(data: bytes, media: str, scenario_id: int, rev: int, ext: str) -> Response:
        name = f"switchyard-{scenario_id}-r{rev}.{ext}"
        headers = {"Content-Disposition": f'attachment; filename="{name}"'}
        if ext == "html":
            headers["Content-Security-Policy"] = REPORT_POLICY
        return Response(data, media_type=media, headers=headers)

    @app.get(
        rev_path + "/export.json",
        response_class=Response,
        responses=_download_doc("application/json", {"$ref": "#/components/schemas/Scenario"}),
    )
    def export_json(scenario_id: int, rev: int) -> Response:
        data = document_pretty_bytes(revision(scenario_id, rev))
        return download(data, "application/json", scenario_id, rev, "json")

    @app.get(
        rev_path + "/export.csv",
        response_class=Response,
        responses=_download_doc("text/csv", {"type": "string"}),
    )
    def export_csv(scenario_id: int, rev: int) -> Response:
        data = timetable_csv(revision(scenario_id, rev)).encode("utf-8")
        return download(data, "text/csv; charset=utf-8", scenario_id, rev, "csv")

    @app.get(
        rev_path + "/export.html",
        response_class=Response,
        responses=_download_doc("text/html", {"type": "string"}),
    )
    def export_html(
        scenario_id: int,
        rev: int,
        compare_scenario: Annotated[
            int | None, Query(description="compare with this scenario (before)")
        ] = None,
        compare_rev: Annotated[int | None, Query(ge=1, description="and this revision")] = None,
    ) -> Response:
        if (compare_scenario is None) != (compare_rev is None):
            name = "compare_rev" if compare_rev is None else "compare_scenario"
            raise ApiProblem(
                422,
                "invalid-parameter",
                "Invalid parameter",
                "compare_scenario and compare_rev go together",
                errors=[
                    {
                        "code": "parameter.missing",
                        "pointer": None,
                        "parameter": name,
                        "message": "compare_scenario and compare_rev go together",
                    }
                ],
            )
        store_ = the_store()
        scenario = revision(scenario_id, rev)
        report = reports.get(scenario)
        comparison, baseline = None, None
        if compare_scenario is not None and compare_rev is not None:
            before = revision(compare_scenario, compare_rev)
            comparison = compare(
                before, scenario, result_a=reports.get(before).result, result_b=report.result
            )
            baseline = f"{store_.scenario(compare_scenario)['name']}, revision {compare_rev}"
        text = report_html(
            scenario,
            report.to_json(),
            comparison=comparison,
            baseline=baseline,
            title=f"{store_.scenario(scenario_id)['name']}, revision {rev}",
        )
        return download(text.encode("utf-8"), "text/html; charset=utf-8", scenario_id, rev, "html")

    # --- edits, undo and redo ------------------------------------------------------------

    @app.post(
        sid_path + "/edits",
        status_code=201,
        responses=_doc(schemas.CommitResult, 201),
        openapi_extra=_body_schema(EditRequest),
    )
    async def commit_edit(scenario_id: int, request: Request) -> Response:
        edit = parse_model(await _body(request), EditRequest)
        commit = await run_in_threadpool(the_store().commit_edit, scenario_id, edit)
        return await run_in_threadpool(commit_result, commit)

    @app.post(
        sid_path + "/edits:preview",
        responses=_doc(schemas.PreviewResult),
        openapi_extra=_body_schema(EditRequest),
    )
    async def preview_edit(
        scenario_id: int,
        request: Request,
        corridor: str | None = None,
        occupation: bool = False,
        kind: Annotated[ResourceKind | None, Query()] = None,
        location: str | None = None,
    ) -> Response:
        edit = parse_model(await _body(request), EditRequest)

        def run() -> dict[str, Any]:
            preview = the_store().preview_edit(scenario_id, edit)
            base, result = reports.get(preview.base), reports.get(preview.result)
            body: dict[str, Any] = {
                "base_rev": preview.base_rev,
                "document_hash": result.document_hash,
                "validation": result.to_json(),
                "comparison": compare(
                    preview.base,
                    preview.result,
                    result_a=base.result,
                    result_b=result.result,
                ),
            }
            if corridor is not None:
                body["time_distance"] = time_distance(result, corridor)
            if occupation:
                body["occupation"] = occupation_view_of(result, kind=kind, location=location)
            return body

        return reply(await run_in_threadpool(run))

    @app.post(
        sid_path + "/retime",
        responses=_doc(EditRequest),
        openapi_extra=_body_schema(schemas.RetimeRequest),
    )
    async def retime(scenario_id: int, request: Request) -> Response:
        body = parse_model(await _body(request), schemas.RetimeRequest, multiline=("/csv",))

        def run() -> dict[str, Any]:
            store_ = the_store()
            head = store_.head(scenario_id)
            if head != body.base_rev:
                raise StaleRevision(scenario_id, body.base_rev, head)
            batch = retime_batch(
                revision(scenario_id, body.base_rev), body.csv.encode("utf-8"), label=body.label
            )
            return {"base_rev": body.base_rev, **batch}

        return reply(await run_in_threadpool(run))

    def history_action(
        action: Callable[[Store], Callable[[int, int], Any]],
    ) -> Callable[..., Awaitable[Response]]:
        async def endpoint(scenario_id: int, request: Request) -> Response:
            body = parse_model(await _body(request), RevisionRequest)
            commit = await run_in_threadpool(action(the_store()), scenario_id, body.base_rev)
            return await run_in_threadpool(commit_result, commit)

        return endpoint

    for name, action in (("undo", lambda s: s.undo), ("redo", lambda s: s.redo)):
        app.post(
            f"{sid_path}/{name}",
            name=name,
            status_code=201,
            responses=_doc(schemas.CommitResult, 201),
            openapi_extra=_body_schema(RevisionRequest),
        )(history_action(action))

    # --- comparison ----------------------------------------------------------------------

    @app.get("/api/compare", responses=_doc(schemas.Comparison))
    def compare_revisions(
        a: Annotated[int, Query(description="scenario id")],
        a_rev: Annotated[int, Query(ge=1)],
        b: Annotated[int, Query(description="scenario id")],
        b_rev: Annotated[int, Query(ge=1)],
    ) -> Response:
        first, second = revision(a, a_rev), revision(b, b_rev)
        result = compare(
            first,
            second,
            result_a=reports.get(first).result,
            result_b=reports.get(second).result,
        )
        return reply(result)

    # --- the page ------------------------------------------------------------------------

    index = frontend / "index.html" if frontend is not None else None
    if frontend is not None and (frontend / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def page() -> Response:
        if index is not None and index.is_file():
            html = index.read_text(encoding="utf-8")
        else:
            html = (
                "<!doctype html><html lang=en><head><meta charset=utf-8>"
                "<title>Switchyard</title></head><body><p>The Switchyard API is running. "
                "The workbench has not been built: run <code>npm run build</code> in "
                "<code>frontend/</code>.</p></body></html>"
            )
        meta_tag = f'<meta name="switchyard-token" content="{token}">'
        html = html.replace("</head>", meta_tag + "</head>", 1)
        return HTMLResponse(html, headers={"Content-Security-Policy": PAGE_POLICY})

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            document_ = get_openapi(title=app.title, version=app.version, routes=app.routes)
            components = document_.setdefault("components", {}).setdefault("schemas", {})
            for model in schemas.REQUEST_MODELS:
                definitions = model.model_json_schema(ref_template="#/components/schemas/{model}")
                components.update(definitions.pop("$defs", {}))
                components[model.__name__] = definitions
            app.openapi_schema = document_
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    app.add_middleware(LocalGuard, token=token)
    return app


def openapi_document() -> dict[str, Any]:
    """The OpenAPI description of the API, from which the TypeScript types are generated."""
    return create_app().openapi()
