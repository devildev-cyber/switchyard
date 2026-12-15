# Switchyard

Switchyard is an offline railway timetable analysis and disruption recovery
workbench for operations planners. A planner can:

- load a railway scenario;
- introduce a disruption;
- inspect the conflicts it causes;
- repair the timetable by hand;
- check the result against explicitly modelled infrastructure constraints.

It models:

- stations, block sections, passing loops, platforms, junction routes and
  their conflict zones;
- train services with exact integer-second timing, including services that run
  past midnight;
- turnbacks, closures, speed restrictions and delays.

Switchyard is a planning tool. It is not signalling or train-control software
and does not certify safety.

## Status

Version 0.1.0 is the manual planning release:

- the browser workbench: time–distance diagram, occupation chart, network
  schematic, conflict inspector, retiming by drag or keyboard, platform
  reassignment, rerouting, disruption editing, scenario comparison and
  revision history, with every change previewed before it is saved;
- the scenario document model: strict parsing, canonical serialization,
  structural validation and deeply immutable documents;
- the validation engine: derived block times, occupations, per-train rules,
  disruptions, conflict detection and classification, validation coverage and
  a verdict;
- an independent reference checker, written separately from the engine from
  the rules text, whose results must match the engine's exactly;
- a deterministic synthetic regional network;
- atomic edit batches, track and route alternatives, and scenario comparison;
- a scenario store with immutable revisions, branches, persistent undo and
  redo, and rejection of edits based on a stale revision;
- a local HTTP API with view geometry and generated TypeScript types;
- timetable CSV export, printable HTML reports with an optional comparison,
  and import of retimed CSV files as edit batches;
- the command-line tools `generate`, `check`, `canonicalize`, `validate`,
  `verify`, `apply`, `diff`, `export`, `retime`, `db` and `serve`;
- an offline release bundle.

Automatic recovery, optimization, rolling-stock allocation and cancellations
are not part of this release
([docs/architecture.md §12](docs/architecture.md#12-foundations-for-recovery-optimization)).

## Installing a release

A release bundle installs without network access into an existing Python
3.12:

```sh
tar -xzf switchyard-0.1.0-linux_x86_64.tar.gz
cd switchyard-0.1.0-linux_x86_64
./install.sh                                  # creates ./switchyard-env
switchyard-env/bin/switchyard serve plan.sqlite
```

The [user guide](docs/user-guide.md) explains the workbench.

## Requirements

For development:

- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Node.js 26 LTS, only to build and test the workbench.
  `scripts/install-node.sh` installs the pinned release into `.tools/node`
  after verifying its checksum.

After installation, nothing needs network access.

## Getting started

```sh
uv sync --locked
uv run switchyard generate regional --seed 1 -o regional.json --pretty
uv run switchyard check regional.json
```

`check` exits with 0 for a valid document, 1 for an invalid one (listing every
issue with a JSON Pointer) and 2 for usage or file errors. Use `--json` for a
machine-readable report.

```sh
uv run switchyard validate regional.json   # conflicts, findings and verdict
uv run switchyard verify regional.json     # engine against the reference checker
```

`validate` exits with 0 for a feasible timetable, 3 for a conflicted one and 4
for one that could not be fully evaluated. `verify` exits with 0 when the
engine and the reference checker agree and 5 when they do not.

## Editing a stored scenario

A store file holds scenarios and their full revision history.

```sh
uv run switchyard db work.sqlite3 import regional.json --name "Regional"
uv run switchyard db work.sqlite3 edit 1 hold.json     # an edit batch with base_rev
uv run switchyard db work.sqlite3 log 1
uv run switchyard db work.sqlite3 undo 1 --base-rev 2
uv run switchyard db work.sqlite3 branch 1 --name "Repair B"
```

[docs/edits.md](docs/edits.md) describes edit batches. A batch based on a
revision that is no longer the head is refused with exit status 6.

## Exporting and retiming

```sh
uv run switchyard db work.sqlite3 export 1 --format csv -o timetable.csv
# change times in timetable.csv with a spreadsheet, then, with the head revision (3):
uv run switchyard db work.sqlite3 show 1 -o head.json
uv run switchyard retime head.json timetable.csv --base-rev 3 -o retime.json
uv run switchyard db work.sqlite3 edit 1 retime.json
uv run switchyard db work.sqlite3 export 1 --format html --compare-to 1@3 -o report.html
```

The CSV has one row per call with `HH:MM:SS` times. The HTML report is a
single printable file with the verdict, conflicts, findings and timetable.
`switchyard export FILE --format csv|html` does the same for a document file.
[docs/exchange.md](docs/exchange.md) describes the formats and the retime
rules.

## The workbench

```sh
(cd frontend && npm ci && npm run build)   # once, from the source tree
uv run switchyard serve work.sqlite3
```

This serves the workbench and its API on `http://127.0.0.1:8765/` and opens
it in the browser. API requests carry a token that the server creates at
launch and embeds in the page.
[docs/user-guide.md](docs/user-guide.md) describes the workbench, and
[docs/architecture.md §6](docs/architecture.md#6-local-api) lists the
endpoints.

## The synthetic regional network

`switchyard generate regional` writes a complete scenario:

- a double-track main line from the four-platform Kingsbridge terminus to
  Easton, divided into block sections;
- a flat junction at Harwell, where branch trains cross the main line on a
  diamond;
- a single-track branch to Ravensmoor, with crossings at Coldwater Loop and
  Fenwick;
- half-hourly main-line and hourly branch passenger services, with turnbacks
  at every terminus;
- two freight round trips whose 450 m trains are too long to stop at Fenwick;
- last services running past midnight.

The seed varies section lengths. The timetable is derived from the resulting
running times, and a given seed always produces byte-identical output.

## Development

```sh
scripts/install-node.sh   # once, for the frontend
scripts/check.sh          # every linter, type checker and test suite; builds the workbench
scripts/package.sh        # the release bundle, in dist/release/
scripts/e2e.sh            # install the bundle offline in a clean environment and run
                          # the end-to-end workflow; screenshots in dist/screenshots/
uv run python scripts/benchmark.py   # validation timings
uv run python scripts/gen_api.py     # after an API change: OpenAPI and TypeScript types
```

| Path | Contents |
|---|---|
| `src/switchyard/model` | Scenario schema, strict parser, canonical JSON, structural validation |
| `src/switchyard/engine` | Validation engine |
| `src/switchyard/verify` | Independent reference checker |
| `src/switchyard/synth` | Synthetic scenario generator |
| `src/switchyard/edit` | Edit batches and editing alternatives |
| `src/switchyard/compare` | Scenario comparison |
| `src/switchyard/exchange` | Timetable CSV, HTML reports and CSV retime import |
| `src/switchyard/store` | SQLite scenario store |
| `src/switchyard/api` | Local HTTP API and server |
| `src/switchyard/cli.py` | Command-line interface |
| `frontend/` | React and TypeScript workbench (Vite); `frontend/e2e` holds the end-to-end workflow |
| `packaging/` | Installer and README of the release bundle |
| `tests/` | Test suite |

## Documentation

- [docs/user-guide.md](docs/user-guide.md): using the workbench.
- [docs/rules.md](docs/rules.md): the normative railway rules, including
  occupation semantics, headways, turnbacks, coverage and what "feasible"
  means.
- [docs/scenario-format.md](docs/scenario-format.md): the scenario document
  format.
- [docs/edits.md](docs/edits.md): edit batches, editing alternatives and
  scenario comparison.
- [docs/exchange.md](docs/exchange.md): timetable CSV, HTML reports and CSV
  retime import.
- [docs/architecture.md](docs/architecture.md): the components, persistence,
  API, frontend, testing and development plan.

## License

MIT. See [LICENSE](LICENSE).
