# Switchyard architecture

Switchyard is an offline workbench for railway operations planners. A planner
can:

- load a railway scenario;
- introduce a disruption;
- inspect conflicts;
- manually retime trains, reassign platforms and change paths;
- revalidate the result;
- compare it with other revisions;
- save or export it.

The railway rules are defined in [rules.md](rules.md). The scenario document
format is defined in [scenario-format.md](scenario-format.md).

---

## 1. Components

```
┌───────────────────────── browser (React + TypeScript) ─────────────────────────┐
│  diagrams · occupation charts · schematic · conflict inspector · compare view  │
└──────────────────────────────────── HTTP (localhost) ──────────────────────────┘
┌──────────── switchyard.api (FastAPI) ────────────┐
│  thin adapter: requests → engine / store         │
└───────────────────────┬──────────────────────────┘
┌──────── switchyard.store ────────┐   ┌──────── switchyard.cli ────────┐
│ SQLite: scenarios, revisions,    │   │ command line over documents    │
│ content-addressed blobs          │   └───────────────┬────────────────┘
└───────────────┬──────────────────┘                   │
┌───────────────┴─────────────── domain ───────────────┴─────────────────────────┐
│ switchyard.model   document schema, strict parsing, canonical JSON, structure  │
│ switchyard.engine  derived times, visits, rule evaluation, conflict detection  │
│ switchyard.verify  independent reference checker (imports model only)          │
│ switchyard.synth   deterministic synthetic regional networks                   │
│ switchyard.edit    edit batches, track and route alternatives                  │
│ switchyard.compare comparison of two documents and their results               │
│ switchyard.exchange timetable CSV, HTML reports, CSV retime import             │
└────────────────────────────────────────────────────────────────────────────────┘
```

### Layering

Layering is enforced by a test that inspects imports.

- `model` imports only the standard library and pydantic.
- `engine` and `synth` may import `model`.
- `verify` may import **only** `model` and the standard library. It must stay
  an independent implementation of [rules.md](rules.md).
- `edit` and `compare` may import `model` and `engine`.
- `exchange` may import `model`, `engine` and `compare`, and only the
  standard library besides.
- `store` may import `model`, `engine` and `edit`.
- `api` may import every package except `verify`, plus FastAPI, Starlette
  and uvicorn. `cli` may import anything.
- Nothing in the domain imports `store`, `api` or `cli`.

The domain layer is usable and testable without the server or the browser.
Railway rules exist only in `engine` and, independently, in `verify`. The
frontend never decides whether something conflicts.

---

## 2. Domain model

### 2.1 Entities and identity

| Entity | Identity | Purpose |
|---|---|---|
| Location | id | station, halt, loop, junction or block post |
| Station track | id | occupied resource at a location; optional platform attribute |
| Section | id | block section of open line; unit of exclusive line occupation |
| Conflict zone | id | turnout or crossing area at a location |
| Connection | id | joins two element ends and claims zones (a route) |
| Corridor | id | ordered location axis for time-distance diagrams |
| Stock type | id | train characteristics; identical on both sides of a turnback |
| Train | id | a service with a path of calls and sections |
| Call | (train id, call id) | timing point at a station track |
| Turnback | id | the same consist forms the outbound train |
| Disruption | id | closure, speed restriction or delay (release time) |

- Ids are unique within their entity kind. References are typed.
- Ids are immutable.
- A train's headcode is an attribute, not an identity.
- Call ids stay stable across edits. New calls get fresh ids.
- Revisions are compared, and disruptions refer to calls, by
  `(train id, call id)`, never by list position.

### 2.2 Structural versus operational validity

A document passes four layers in order:

1. **JSON:** strict parsing.
2. **Format:** format name and version.
3. **Schema:** strict pydantic models.
4. **Structure:** referential and shape invariants.

A failure at any layer rejects the document as a whole.

Everything else is **operational**: conflicts, timing, paths, platforms,
closures and the horizon. Operational findings never prevent saving. A planner
can save a timetable that contains conflicts while repairing it.

### 2.3 Time

Times are integer seconds since 00:00 nominal local time on the operating day,
and may exceed 86 400 for services after midnight. Every analysis has a finite
horizon of at most 72 hours. See [rules.md §1](rules.md#1-conventions).

---

## 3. Scenario documents

### 3.1 Canonical serialization

A scenario is one JSON document. Its canonical byte form:

- is UTF-8 with compact separators (`,` and `:`) and no insignificant
  whitespace;
- sorts object keys. All keys are ASCII, so code-point order and UTF-16 order
  coincide;
- contains integers only;
- escapes only `"` and `\`, because control characters are forbidden;
- has no trailing newline.

Entity collections are objects keyed by id. Ordered sequences, such as paths
and corridor points, are arrays. Sets are sorted arrays. Every field is
present, and absent values are `null`.

For this restricted subset, the canonical form is byte-identical to
RFC 8785 (JCS) output. Tests compare it with an independently written JCS
serializer, which sorts keys by UTF-16 code units and escapes strings as
ECMAScript does.

- The **document hash** is the SHA-256 of the canonical bytes.
- The indented form (`--pretty`) is for people. It parses to the same
  document and hash.

### 3.2 Strict parsing

Strict parsing operates on the **original bytes**. The standard JSON decoder is
configured to:

- reject duplicate keys;
- reject fractions and exponents;
- reject `NaN` and infinities;
- reject integers beyond ±(2⁵³ − 1).

A tree walk then rejects:

- unpaired surrogates;
- control characters;
- strings that are not in Unicode Normalization Form C.

Pydantic models run in strict mode with unknown fields forbidden, so a boolean
is never accepted as an integer.

**API boundary.** The HTTP API must pass the **raw request body** to this
parser for document imports and edit batches. The API must not let FastAPI's
default JSON decoding pre-parse the body. The API and CLI therefore accept
exactly the same inputs. A shared test corpus of malformed documents is run
through both entry points.

### 3.3 Ownership and immutability

A validated `Scenario` is deeply immutable:

- every model is frozen;
- every sequence (paths, connection ends and zones, corridor points) is a
  tuple;
- every id-keyed collection is a `FrozenDict`, a `dict` subclass that rejects
  all mutation.

The copy boundaries are explicit:

| Boundary | Rule |
|---|---|
| Into the model | `validate_data` and `parse_document` validate a private deep copy of their input. The caller's data is never modified and never retained. |
| Out of the model | `document_data` returns new plain JSON data owned by the caller. Changing it never affects the scenario. |
| Between components | A `Scenario` is shared by reference. No component copies it defensively, and none can change it. |
| Derived data | The engine compiles a scenario into its own private structures and never writes back. Results derived from a scenario may be cached by its document hash. |

An edit never changes a scenario in place. It produces new plain data from
`document_data`, applies its operations to that data and validates the result
into a new `Scenario`. Regression tests check that validation leaves its input
and the input's hash unchanged, that every container reachable from a
scenario is immutable, and that the engine does not change a scenario's hash.

### 3.4 Versioning

`format_version` identifies the document schema. A reader migrates older
versions on load, using pure functions from version *n* to *n + 1*. Writers
always produce the current version.

---

## 4. Engine

### 4.1 Pipeline

The engine runs these steps in order:

1. **Compile:**
   - resolve paths and orientations;
   - compute minimum running times;
   - derive proportional block times;
   - produce visits with blocking intervals;
   - produce per-train precedences.
2. **Evaluate per-train rules:**
   - path, direction, length and platform;
   - closures and horizon;
   - timing precedences.
3. **Detect conflicts:**
   - bucket visits by resource;
   - sort each bucket by `(B.start, B.end, train, position)`;
   - sweep with an active set, pruning visits whose `B.end + max gap` is at or
     before the current start;
   - apply the pair rule to every remaining candidate pair.
4. **Classify, compute deficits, build coverage and verdict.**

Every edit triggers a full revalidation. At regional scale (hundreds of trains)
this is fast enough for interactive use, and it avoids the class of defects
that incremental invalidation introduces. A benchmark test guards the time
budget.

### 4.2 Report

The validation report is deterministic and sorted. Its core is the result
object defined in [rules.md §13](rules.md#13-result-format):

- the verdict;
- conflicts, each identified by a key built from the resource, the two trains
  and their occurrence numbers on it, independent of times, path positions
  and scheduled order ([rules.md §6.6](rules.md#66-conflict-identity));
- per-train findings;
- coverage items.

The reference checker produces the same core object, and the two are compared
for equality. The engine's report adds the document hash, the engine and
rules versions and, for each item, a human-readable message and the services
it concerns: both trains of a merged turnback occupation.

`switchyard.engine.views` turns the compiled scenario and the result into
drawing geometry: train lines and blocking times along a corridor, and
occupation bars per resource (§7.2). The frontend only maps it to pixels.

---

## 5. Persistence

### 5.1 Storage model

SQLite holds immutable, content-addressed scenario revisions:

```
blobs(hash PK, format_version, raw_size, data)          -- zlib-compressed canonical JSON
scenarios(id PK, name, description, created_at,
          origin_scenario, origin_rev, head_rev, archived)
revisions(scenario_id, rev, blob_hash → blobs, kind, target_rev,
          batch, summary, created_at, engine_version,   PK(scenario_id, rev))
validation_cache(blob_hash, engine_version, rules_version,
                 report)                                -- derived, disposable
```

The `kind` column takes the values `create`, `import`, `branch`, `edit`, `undo`
and `redo`.

- All tables are `STRICT`.
- Connection settings: WAL journal, `foreign_keys=ON`, `synchronous=FULL`,
  and a busy timeout. Every write uses an explicit `BEGIN IMMEDIATE`.
- The schema is migrated using `PRAGMA user_version`.
- Documents are opaque blobs. They are never mirrored into relational tables
  or queried with JSON functions. Derived data is recomputed by the engine and
  only cached.
- Each revision records its edit batch so history can be displayed. The blob,
  not a replay of operations, is the source of truth.

### 5.2 Scenario isolation and branching

- Each scenario's document holds its own infrastructure, timetable and
  disruptions, by value. Nothing mutable is shared between scenarios.
  Identical content is stored once because blobs are content-addressed.
- Branching creates a new scenario whose first revision references the source
  revision's blob.
- Scenario names and descriptions live outside the document, so renaming does
  not create a revision.

### 5.3 Edits, atomicity and concurrency

An edit is a batch `{base_rev, label, operations[]}` of typed domain
operations, defined in [edits.md](edits.md):

- set call times;
- shift a train from a call onward;
- set a call's track;
- replace a path segment, for example with a suggested route;
- set a call's activity;
- add or remove a turnback;
- add, update or remove a disruption.

The batch is applied in one transaction:

```
BEGIN IMMEDIATE
  head ≠ base_rev                → ROLLBACK, 409 (current head returned)
  apply operations (pure)        → failure: ROLLBACK, 422 (operation index, pointer)
  structural validation          → failure: ROLLBACK, 422
  canonical bytes, hash, insert blob if new, insert revision head+1, advance head
COMMIT
```

- A batch is all-or-nothing. A batch whose result equals the head is rejected
  as a no-op.
- Operational validation runs **after** the commit and never affects
  acceptance.
- **Commit and validation are reported separately.** The response states the
  committed revision and hash, then either the validation report or a
  validation error. A failure during post-commit validation must never make
  the client believe that the edit was rolled back. Regression tests inject an
  engine failure after commit and check the response and the stored head.
- A preview endpoint runs the same pipeline without committing.

### 5.4 Undo and redo

History is append-only.

- An undo appends a revision that reuses the blob of the revision before the
  undone edit.
- A redo appends a revision that reuses the redone edit's blob.
- The undo and redo stacks are derived by replaying revision kinds:
  - `edit` pushes onto the undo stack and clears the redo stack;
  - `undo` moves one entry from undo to redo;
  - `redo` moves one entry back.

Revision numbers only increase, so stale-edit detection stays a single integer
comparison.

### 5.5 Comparison

Any two revisions can be compared, including revisions of different scenarios
([edits.md §5](edits.md#5-comparison)). Trains are matched by id and calls by
`(train id, call id)`. The comparison reports:

- per call: arrival and departure deltas, track changes and path changes;
- **destination delay**: the arrival delta at each train's last call,
  reported per train with total and maximum;
- **positive arrival delay at passenger stops**: the sum and maximum of
  positive arrival deltas over calls with activity `passenger`.

  These two delay measures are reported separately and never combined.
- conflicts resolved, introduced and persisting, matched by conflict key;
- the verdict of each revision;
- infrastructure and disruption differences by entity id.

---

## 6. Local API

`switchyard serve DB [--port 8765] [--no-browser]` serves the API and the built
workbench on `127.0.0.1` only. The store file is created if missing.

All paths below start with `/api`; `{s}` is a scenario id and `{r}` a revision.

| Endpoint | Purpose |
|---|---|
| `GET /meta` | Engine, rules, format and store schema versions |
| `GET /scenarios` | List scenarios with their heads, origins and undo and redo state |
| `POST /scenarios` | Create a scenario from a document or a synthetic sample. `201` |
| `GET /scenarios/{s}`, `PATCH /scenarios/{s}` | Read, or rename (no revision) |
| `POST /scenarios/{s}/branch` | Branch from a revision (`rev`, or the head when null). `201` |
| `GET /scenarios/{s}/revisions` | History, with the head and the undo and redo targets, read from one snapshot |
| `GET …/revisions/{r}/document` | Canonical document. The ETag is its hash |
| `GET …/revisions/{r}/batch` | The edit batch recorded with an edit revision |
| `GET …/revisions/{r}/validation` | Validation report (§4.2), cached by document hash |
| `GET …/revisions/{r}/views/time-distance?corridor=` | Train lines, blocking times, disruptions and conflicts along a corridor |
| `GET …/revisions/{r}/views/occupation?kind=&location=` | Occupation bars per resource, with margins and conflicts |
| `GET …/revisions/{r}/options/tracks?train=&call=` | Track alternatives for a call ([edits.md §4](edits.md#4-editing-alternatives)) |
| `GET …/revisions/{r}/options/paths?train=&from_call=&to_call=[&limit=]` | Route alternatives between two calls |
| `POST /scenarios/{s}/edits` | Commit an edit batch with `base_rev`. `201` |
| `POST /scenarios/{s}/edits:preview[?corridor=&occupation=&kind=&location=]` | Run the commit pipeline without writing |
| `POST /scenarios/{s}/undo`, `/redo` | Undo or redo, with `base_rev`. `201` |
| `GET /compare?a=&a_rev=&b=&b_rev=` | Comparison report of any two revisions |
| `GET …/revisions/{r}/export.json` | The document, indented, as a download |
| `GET …/revisions/{r}/export.csv` | Timetable CSV ([exchange.md §1](exchange.md#1-timetable-csv)) |
| `GET …/revisions/{r}/export.html[?compare_scenario=&compare_rev=]` | Printable HTML report, optionally with a comparison against another revision ([exchange.md §3](exchange.md#3-html-report)) |
| `POST /scenarios/{s}/retime` | Turn a timetable CSV into an edit request based on `base_rev`, without committing ([exchange.md §2](exchange.md#2-retime-import)) |

Exports are sent with `Content-Disposition: attachment;
filename="switchyard-{s}-r{r}.{ext}"`, as `application/json`,
`text/csv; charset=utf-8` or `text/html; charset=utf-8`.

**Caching.** Every response is sent with `Cache-Control: no-store`. A revision's
content never changes, but scenario ids and revision numbers belong to one
store file: another store served later on the same port reuses them. The
workbench caches by revision in memory instead (§7.1). Documents carry their
hash as the `ETag`.

**Request bodies** are read raw and parsed by the parser that reads scenario
documents, so the API accepts exactly what the command line accepts: duplicate
keys, floats, non-NFC strings and unknown fields are rejected, and no value is
coerced. A document imported through `POST /scenarios` is validated like
`switchyard check`; its error pointers start with `/source/document`. The one
exception is the `csv` string of a retime request, which may contain tabs and
line breaks.

**Commits.** Edits, undo and redo answer with the committed revision and then
the outcome of validating it, separately:

```json
{
  "committed": {"scenario_id": 1, "rev": 4, "kind": "edit", "document_hash": "…"},
  "validation": {"status": "ok", "report": {"verdict": "CONFLICTED", "…": "…"}}
}
```

If validation fails after the commit, the response is still `201`, with
`"validation": {"status": "failed", "detail": "…"}`. The revision is stored and
is the new head.

**Previews.** `edits:preview` runs the same pipeline as a commit and rejects
the same batches. It returns the resulting document hash, its validation
report, the comparison with the base revision and, with `?corridor=`, the
time-distance view of the result. With `?occupation=true` it also returns the
occupation view of the result, filtered by `kind` and `location` like
`views/occupation`, so the workbench draws every view of a draft from the
same computation.

**Problems.** Errors are RFC 9457 problem details (`application/problem+json`):

```json
{
  "type": "urn:switchyard:problem:edit-rejected",
  "title": "Edit rejected",
  "status": 422,
  "detail": "the batch was not applied: …",
  "errors": [{"code": "edit.unknown_call", "pointer": "/operations/1/call",
              "parameter": null, "message": "…"}],
  "layer": "operation"
}
```

| Status | Problem types |
|---|---|
| `401` | `token-required` |
| `404` | `not-found` (scenario, revision, corridor, location, batch) |
| `409` | `stale-revision` (with `head_rev`), `nothing-to-undo`, `nothing-to-redo` |
| `413` | `too-large` |
| `415` | `json-required` |
| `421` | `host-not-allowed` |
| `422` | `invalid-request`, `invalid-document`, `edit-rejected` (with `layer`), `no-op-edit`, `invalid-parameter`, `invalid-option-request`, `retime-rejected` (pointers locate CSV rows) |
| `500` | `store-corrupt`, `internal-error` |

**Types.** `scripts/gen_api.py` writes the OpenAPI document and the TypeScript
types generated from it to `frontend/src/api/`. A test fails if either is out
of date. The generator translates only the JSON Schema constructs the API's
models produce and fails on any other, rather than emit a looser type. The request schemas in the OpenAPI document describe the bodies; they
are not used to parse them.

**Local security.**

- The server binds to `127.0.0.1`.
- It rejects any `Host` that is not a loopback name (`127.0.0.1`,
  `localhost`, `[::1]`), which defeats DNS rebinding.
- Every request except for the page and its assets must carry
  `X-Switchyard-Token`, a random token created at each launch. The server
  embeds it in the page it serves. A cross-origin page cannot send this
  header without a CORS preflight, and the server sends no CORS headers.
- Writes must be `application/json`, which a plain HTML form cannot send.
- The page is served with a restrictive Content Security Policy and may not
  be framed. No interactive API documentation is served.

---

## 7. Frontend

The workbench is a React and TypeScript single-page application in
`frontend/`, built by Vite into `src/switchyard/web/dist` and served by the
local server with the launch token embedded in the page.

### 7.1 State

- **Server state** is managed by TanStack Query, in memory only.
  - Documents, reports, views, options and comparisons are keyed by
    `(scenario, rev)` and never refetched: a revision never changes within one
    launch of the server.
  - The scenario list and the history (which carries the head) are refetched
    after every write and when the window regains focus.
  - Nothing is kept in persistent browser caches (§6), because another store
    served later on the same port reuses scenario ids and revision numbers.
- **Workbench state** is one reducer (`state/workbench.ts`): the open
  scenario, the revision on display, the selection, the time window, the
  views and panels, and notices. Drafts, the revision each draft was started
  on, set-aside drafts and edit locks are kept **per scenario**, so switching
  scenarios never mixes them up.
- **The controller** (`state/controller.tsx`) owns every request that changes
  or previews the scenario.

### 7.2 Previews and commits

- **What is committed is what was previewed.** The request to commit
  (`base_rev`, label and operations) is computed once from the draft. The
  preview is keyed by that request and the views it returns. **Apply** is
  enabled only when the preview on display has exactly that key, and it sends
  that same request object.
- **Ordering.** Previews are debounced, cancelled with an `AbortController`
  when superseded, and numbered by `PreviewSequencer`. A response is accepted
  only if it is the latest issued and still matches the open scenario, the
  head and the draft. A result computed for another scenario or head is never
  displayed, even while the next preview is pending.
- **Views of a draft.** One preview returns the validation, the comparison
  with the head, the time–distance view and the occupation view of the
  result. All panels show the draft from that one computation.
- **Successive edits.** Retiming builds on the draft's own pending times for
  a call, not on the possibly older preview, so quick nudges are never lost.
  Consecutive shifts of the same event add up into one operation.
- **Stale edits.** A draft is tied to the head it was started on. If the head
  moves for any reason other than this window's own write (another window,
  the command line), the draft is **set aside**: it is not applied to a
  timetable the planner has not seen. A `409` on commit does the same. The
  planner can review the set-aside draft against the new head or drop it.
- **Uncertain outcomes.** A commit, undo or redo that fails with a server
  error or a network failure may or may not have been stored. The scenario is
  locked against further edits. The history is reloaded (with retries), and
  the revision after the base is compared with the request (`/batch`): the
  same operations and label mean it was stored, an absent revision means it
  was not, and anything else means the scenario changed elsewhere. Only then
  is editing unlocked.
- **Undo and redo** call the server and are disabled while a draft exists.
  The client keeps no history of its own.

### 7.3 Views and panels

All geometry comes from the engine; the frontend maps it to pixels.

| View or panel | Content and editing |
|---|---|
| Time–distance diagram | Time horizontal, chainage vertical. Train lines by category, blocking times (of the selected train, or all), closures and restrictions, conflict marks, the current lines of trains a draft changes, and an optional comparison overlay. Call handles retime by drag or keyboard; Shift or Alt shifts the train. Wheel zoom, drag to pan. |
| Occupation chart | Rows of station tracks (by station), sections or zones. Bars show the core occupation and the blocking margins. Dragging a platform visit to another track of the station reassigns it; the target rows are shaded by the track options (§6). |
| Network schematic | The infrastructure from the document's coordinates, parallel tracks side by side, one-way sections with arrows. Closures, restrictions, conflicts, unchecked places and the selected train's path are marked. Selecting a resource opens the disruption editor on it. |
| Issues | Conflicts, findings and coverage of the revision or draft, with conflicts the draft introduces tagged. Selecting one focuses the diagrams on it. |
| Train | The selected train's calls with editable times and tracks, delay injection, and route alternatives. |
| Disruptions | The scenario's disruptions, removal, and new closures, speed restrictions and delays. |
| History | Revisions newest first: view an older revision read-only, compare it with the latest, branch from it. |
| Compare | Any scenario and revision against the revision on display: verdicts, conflict changes, destination and passenger delay, per-train and per-call changes, entity changes, and a downloadable HTML comparison report. |

The top bar holds scenario selection and management, the revision and
verdict, undo and redo, exports (HTML report, CSV, JSON), and **Import
times**, which turns a timetable CSV into draft changes through
`POST …/retime`.

### 7.4 End-to-end workflow

`frontend/e2e/workflow.spec.ts` drives the installed application in a browser
(§10). It starts the server itself on a fresh store and covers:

1. creating the sample network (feasible);
2. injecting a five-minute delay with a shift, from the preview to the
   commit (conflicted);
3. inspecting the resulting single-line conflict in the issues panel, the
   diagram and the schematic;
4. previewing a platform reassignment by dragging in the occupation chart, then
   discarding it;
5. repairing by holding the opposing train with keyboard shifts in the
   time–distance diagram, and checking that the preview reports the conflict
   resolved and the result feasible before applying;
6. validating, then downloading the HTML report and CSV;
7. comparing with the first revision, then with a branched, unrepaired
   scenario;
8. undo and redo;
9. a stale edit: the scenario is changed through the API while a draft is
   open, the commit is refused, the draft is set aside, reviewed and applied;
10. stopping and restarting the server on the same store, reloading the page
    and finding the scenario, its history, its verdict and undo intact.

It also asserts that the page makes no request outside the local server and
logs no errors.

---

## 8. Command line

| Command | Purpose |
|---|---|
| `switchyard generate regional [--seed N] [-o FILE] [--pretty]` | Write a deterministic synthetic scenario |
| `switchyard check FILE [--json]` | Strict structural validation. Exit status: 0 valid, 1 invalid, 2 usage or file error. |
| `switchyard canonicalize FILE [-o FILE] [--pretty]` | Rewrite a document in canonical form and print its hash |
| `switchyard validate FILE [--json]` | Operational validation. Exit status: 0 feasible, 3 conflicted, 4 incomplete, 1 invalid document, 2 usage or file error. |
| `switchyard apply FILE BATCH [-o FILE] [--pretty]` | Apply an edit batch to a document file |
| `switchyard diff A B [--json]` | Compare two documents |
| `switchyard verify FILE` | Run the engine and the reference checker and compare their results. Exit status: 0 agreement, 5 disagreement, 1 invalid document, 2 usage or file error. |
| `switchyard export FILE --format csv\|html [-o FILE]` | Write the timetable CSV or the HTML report, which includes validation ([exchange.md](exchange.md)) |
| `switchyard retime FILE CSV [--label TEXT] [--base-rev N] [-o FILE]` | Turn an edited timetable CSV into an edit batch, or an edit request with `--base-rev`. A rejected CSV exits with status 1. |

Store commands work on a store file (§5), which is created if missing:

| Command | Purpose |
|---|---|
| `switchyard db DB import FILE --name NAME [--description TEXT]` | Create a scenario from a document |
| `switchyard db DB list` | List scenarios with their heads and origins |
| `switchyard db DB log ID` | Revision history and the undo and redo targets |
| `switchyard db DB show ID [--rev N] [-o FILE] [--pretty]` | Write a revision's document |
| `switchyard db DB edit ID BATCH` | Commit an edit batch (`base_rev` is part of the batch), then validate the new head |
| `switchyard db DB undo ID --base-rev N`, `redo ID --base-rev N` | Undo or redo |
| `switchyard db DB branch ID [--rev N] --name NAME [--description TEXT]` | Branch a scenario from a revision |
| `switchyard db DB validate ID [--rev N] [--json]` | Operational validation of a revision, with the exit status of `validate` |
| `switchyard db DB export ID [--rev N] --format json\|csv\|html [--compare-to ID@REV] [-o FILE]` | Write a revision as an indented document, timetable CSV or HTML report; `--compare-to` adds a comparison with another revision to the report |

A request whose `base_rev` is no longer the head exits with status 6 and
names the current head. A rejected batch exits with status 1. When `db edit`
commits but validation then fails, it says so and still exits 0: the revision
is stored.

`switchyard serve DB [--port N] [--no-browser]` runs the local server (§6).

---

## 9. Testing

| Layer | What is tested |
|---|---|
| Canonical JSON | Golden bytes, key order, agreement with an independent JCS serializer, every `json.*` rejection, round trips |
| Structure | One fixture per structural rule, with the error code and pointer |
| Rule boundaries | Each rule at its exact boundary, and one second either side |
| Railway scenarios | Hand-written micro-scenarios: crossings, head-on conflicts, overtaking, turnbacks, flat junctions, midnight, closures, restrictions, broken paths, platform checks, circular revisits |
| Differential | Disturbed hand-written and generated scenarios (Hypothesis): retimed, cloned and rerouted trains, removed connections and turnbacks, changed margins, directions and stock, disruptions. The engine must agree exactly with `switchyard.verify` |
| Metamorphic | See below |
| Persistence | See below |
| API | Contract tests, the shared malformed-document corpus through raw-body parsing, host, token and CORS checks, post-commit validation failure |
| Frontend | Unit tests for the draft model, request ordering, commit reconciliation, retiming, scales and time parsing; the Playwright workflow of §7.4 against the installed release |
| Determinism | Identical reports across processes and hash seeds; golden hashes of synthetic scenarios |
| Offline | Non-loopback sockets are blocked during tests; the built page and styles reference only local files; the release installs and the workflow runs with no network but loopback |

Metamorphic properties:

- shifting all times across midnight shifts the conflicts with them;
- renaming or reordering entities changes nothing else;
- adding a train never removes or changes another conflict or finding, and
  every new one involves the added train;
- increasing any margin never removes a conflict or changes its kind;
- an edit followed by its undo restores the hash.

Persistence properties:

- byte-identical round trips;
- stale revisions are rejected under concurrency;
- an interrupted transaction leaves no partial revision;
- branches are isolated from each other.

The reference checker re-implements path expansion, proportional timing,
visits, turnbacks and an all-pairs comparison directly from
[rules.md](rules.md). It shares only the document model with the engine. A
second, per-second occupancy-grid oracle checks interval boundaries on tiny
instances.

---

## 10. Dependencies and offline operation

### Python

- Python 3.12 is pinned, and `uv.lock` is committed.
- Runtime dependencies are added only when used:
  - `pydantic` from the document model onward;
  - `fastapi` and `uvicorn` (without `[standard]` extras) with the API.
- Development tools: `pytest`, `hypothesis`, `ruff`, `mypy`, and `httpx2`
  for the API tests.
- Prebuilt binary wheels, such as `pydantic-core`, are acceptable. No
  dependency is compiled at installation.

### Frontend

- Node is pinned in `scripts/install-node.sh`, which installs the official
  release into `.tools/node` after verifying its SHA-256.
- `package-lock.json` is committed and exact versions are recorded.
- Node is needed only to build and test the frontend.

### Packaging

- `npm run build` writes the workbench into `src/switchyard/web/dist`, which is
  not in Git but is included in the wheel.
- The installed application is a Python package that serves its own UI. It
  needs no network access, CDN or Node at runtime.
- `scripts/package.sh` builds the release in `dist/release/`: the wheel,
  a wheelhouse of the locked runtime dependencies as prebuilt wheels,
  `requirements.txt` with their hashes, `install.sh`, a README and
  `SHA256SUMS`, packed as `switchyard-VERSION-PLATFORM.tar.gz`.
- `install.sh` needs only Python 3.12: it creates a virtual environment and
  installs from the bundle with `pip --no-index --require-hashes`.
- The bundle is for the platform it was built on, because `pydantic-core` is a
  compiled wheel. `scripts/package.sh` is run on each target platform.
- No interpreter or browser binaries are kept in the repository.

### Offline verification

`scripts/e2e.sh` checks the release the way a planner receives it:

1. it builds the bundle and verifies its checksums;
2. in a new, empty `HOME` with a minimal environment, and inside a network
   namespace with only loopback (`unshare -rn`, where the system allows it),
   it installs the bundle into a fresh virtual environment;
3. it runs the Playwright workflow (§7.4) against that installation.

Screenshots go to `dist/screenshots/` and the test report to
`dist/test-results/`.

### Checks

`scripts/check.sh` runs every linter, type checker and test suite, and builds
the workbench. `scripts/check.sh e2e` runs §10's offline verification.

---

## 11. Development plan

| Milestone | Content |
|---|---|
| M0 | Repository, license, toolchains, locked dependencies, check script, documentation |
| M1 | Document model: strict parser, canonical JSON, schema, structural validation, time formatting, running-time function, deterministic synthetic regional network, `generate`, `check` and `canonicalize` |
| M2 | Deeply immutable documents. Engine: derived times, visits, per-train rules including disruptions, conflict detection, classification, coverage and verdict. The reference checker with differential, metamorphic and boundary suites. CLI `validate` and `verify`; benchmark script |
| M3 | Edit operations, track and path alternatives, comparison; CLI `apply`, `diff` |
| M4 | SQLite store: revisions, branching, undo and redo, optimistic concurrency, validation cache |
| M5 | Local API with raw-body strict parsing, previews, view geometry, security measures and generated types |
| M6 | Workbench UI: inspector, time-distance diagram, occupation chart, schematic, compare view, editing |
| M7 | CSV and HTML export, CSV retime import, packaged wheel, offline bundle, end-to-end workflows, user guide |

Version 0.1.0 contains M0 to M7.

---

## 12. Foundations for recovery optimization

These decisions serve the first release. They were also chosen so that later
work can build on them without changing the semantics.

| Later capability | Foundation already in place |
|---|---|
| Temporal constraint propagation, intermediate timing points | Timing rules are precedences between stable event identities ([rules.md §9.3](rules.md#93-precedences)). Proportional timing is isolated in one step (§4.1), so explicit intermediate timing points and controlled waiting can replace it. |
| CP-SAT recovery | Blocking intervals map to interval variables. The pair rule is a disjunction with a per-pair gap. Floor-based proportional timing is linear-encodable. Disruptions are constraints, not edits. |
| Plan verification | A generated plan is an edit batch. The reference checker is independent of the engine and runs from the CLI. |
| Rolling-stock circulation | Stock types and turnback chains |
| Passenger connections | Connections become precedences with minimum and maximum lags over call events |
| Rolling-horizon recovery | Explicit horizon, with out-of-horizon events still evaluated |

Not part of the first release:

- optimization or solvers;
- cancellations;
- temporary bidirectional working;
- joining and splitting;
- shared-platform sectors;
- infrastructure editing (infrastructure is imported);
- automatic layout of schematics.

---

## 13. Known limitations

- Feasibility is evaluated against proportional intermediate timing
  ([rules.md §4.3, §11](rules.md#11-verdict-and-meaning-of-feasibility)).
- Margins are per resource. A long train is not given a longer clearing time
  than a short one on the same resource.
- Nominal time is used without daylight-saving transitions.
- Two trains intentionally sharing one platform track are reported as a
  conflict. This covers joining, splitting and sectored platforms.
- Each scenario covers one operating horizon. Carrying trains in from an
  earlier horizon is not modelled.
- A conflict zone is local to one end of each element. A conflict area that
  spans both ends of one element cannot be represented
  ([rules.md §3](rules.md#3-infrastructure-model)).
- The launch token protects the API from web pages, not from other programs
  run by the same user, which can read the served page.
- The release has been built and verified on Linux x86-64. `install.sh` is a
  POSIX shell script; there is no installer for Windows, and bundles for
  other platforms must be built on them.
- The workbench is tested with Chromium. Other current browsers are expected
  to work but are not part of the automated tests.
- Track and route alternatives are computed against the latest revision, not
  against the draft, so they do not reflect other changes in the same draft.
- Typing a time in the Train panel changes only that call; moving the rest of
  the train is done with a shift.
- Platform reassignment by drag is limited to station tracks of the same
  station. Rerouting between stations uses route alternatives.
- The workbench learns of changes made elsewhere (another window, another
  server on the same store, the command line) when it next writes or when
  its window regains focus, not instantly. The open draft is then set aside.
- Conflict keys follow resource occurrences. A path edit that adds or removes
  an earlier visit of the same train to the same resource renumbers that
  resource's later occurrences, so a comparison across it may report a
  persisting conflict as resolved and introduced
  ([rules.md §6.6](rules.md#66-conflict-identity)).
