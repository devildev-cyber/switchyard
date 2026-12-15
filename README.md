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

Switchyard is in early development. The scenario document model works:

- strict parsing;
- canonical serialization;
- structural validation;
- a deterministic synthetic regional network;
- the command-line tools `generate`, `check` and `canonicalize`.

The validation engine, scenario store, local API and browser workbench are
next. See [docs/architecture.md §11](docs/architecture.md#11-development-plan).

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Node.js 26 LTS, only for frontend development.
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
scripts/check.sh          # every linter, type checker and test suite
```

| Path | Contents |
|---|---|
| `src/switchyard/model` | Scenario schema, strict parser, canonical JSON, structural validation |
| `src/switchyard/engine` | Running-time and timing rules |
| `src/switchyard/synth` | Synthetic scenario generator |
| `src/switchyard/cli.py` | Command-line interface |
| `frontend/` | React and TypeScript workbench (Vite) |
| `tests/` | Test suite |

## Documentation

- [docs/rules.md](docs/rules.md): the normative railway rules, including
  occupation semantics, headways, turnbacks, coverage and what "feasible"
  means.
- [docs/scenario-format.md](docs/scenario-format.md): the scenario document
  format.
- [docs/architecture.md](docs/architecture.md): the components, persistence,
  API, frontend, testing and development plan.

## License

MIT. See [LICENSE](LICENSE).
