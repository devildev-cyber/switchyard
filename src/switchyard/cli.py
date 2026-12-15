"""Command-line interface.

Exit status: 0 success, 1 invalid document, 2 usage or file error.
``validate`` also returns 3 for a conflicted and 4 for an incomplete
timetable; ``verify`` returns 5 when the engine and the reference checker
disagree.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from switchyard import __version__
from switchyard.compare import compare
from switchyard.edit import EditBatch, EditRejected, EditRequest, apply_batch
from switchyard.engine import validate
from switchyard.exchange import RetimeRejected, report_html, retime_batch, timetable_csv
from switchyard.model import (
    InvalidDocument,
    Scenario,
    document_bytes,
    document_hash,
    document_pretty_bytes,
    parse_document,
    parse_model,
    validate_model,
)
from switchyard.model.canonical import pretty_bytes
from switchyard.model.issues import Issue
from switchyard.model.timefmt import format_time
from switchyard.store import (
    NoOpEdit,
    NothingToRedo,
    NothingToUndo,
    StaleRevision,
    Store,
    StoreError,
)
from switchyard.synth import generate_regional
from switchyard.verify import check

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2
EXIT_CONFLICTED = 3
EXIT_INCOMPLETE = 4
EXIT_DISAGREE = 5
EXIT_STALE = 6

_VERDICT_EXIT = {"FEASIBLE": EXIT_OK, "CONFLICTED": EXIT_CONFLICTED, "INCOMPLETE": EXIT_INCOMPLETE}

_GENERATORS = {"regional": generate_regional}


class _FileError(Exception):
    pass


def _read(path: str) -> bytes:
    if path == "-":
        return sys.stdin.buffer.read()
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise _FileError(f"cannot read {path}: {exc.strerror}") from None


def _write(path: str | None, data: bytes) -> None:
    if path is None or path == "-":
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return
    try:
        Path(path).write_bytes(data)
    except OSError as exc:
        raise _FileError(f"cannot write {path}: {exc.strerror}") from None


def _serialize(scenario: Scenario, pretty: bool) -> bytes:
    return document_pretty_bytes(scenario) if pretty else document_bytes(scenario)


def _summary(scenario: Scenario) -> list[str]:
    infra = scenario.infrastructure
    horizon = scenario.horizon
    return [
        f"  {len(infra.locations)} locations, {len(infra.sections)} sections, "
        f"{len(infra.station_tracks)} station tracks, {len(infra.zones)} zones, "
        f"{len(infra.connections)} connections",
        f"  {len(scenario.trains)} trains, {len(scenario.turnbacks)} turnbacks, "
        f"{len(scenario.disruptions)} disruptions",
        f"  horizon {format_time(horizon.start)} to {format_time(horizon.end)}",
    ]


def _cmd_generate(args: argparse.Namespace) -> int:
    scenario = _GENERATORS[args.network](args.seed)
    _write(args.output, _serialize(scenario, args.pretty))
    return EXIT_OK


def _cmd_check(args: argparse.Namespace) -> int:
    data = _read(args.file)
    try:
        scenario = parse_document(data)
    except InvalidDocument as exc:
        if args.json:
            report = {"valid": False, "issues": [i.to_json() for i in exc.issues]}
            _write(None, json.dumps(report, indent=2, ensure_ascii=False).encode() + b"\n")
        else:
            lines = [f"invalid: {len(exc.issues)} issue(s)"]
            lines += [
                f"  {issue.code}  {issue.pointer if issue.pointer is not None else '-'}  "
                f"{issue.message}"
                for issue in exc.issues
            ]
            _write(None, ("\n".join(lines) + "\n").encode())
        return EXIT_INVALID
    digest = document_hash(scenario)
    if args.json:
        report = {"valid": True, "document_hash": digest, "issues": []}
        _write(None, json.dumps(report, indent=2).encode() + b"\n")
    else:
        _write(None, ("\n".join([f"valid: sha256 {digest}", *_summary(scenario)]) + "\n").encode())
    return EXIT_OK


def _load_or_report(path: str) -> Scenario | None:
    """Parse a document; print its issues to standard error if it is invalid."""
    try:
        return parse_document(_read(path))
    except InvalidDocument as exc:
        _print_issues("invalid document", exc.issues)
        return None


def _interval(interval: Sequence[int]) -> str:
    return f"{format_time(interval[0])}–{format_time(interval[1])}"


def _cmd_validate(args: argparse.Namespace) -> int:
    scenario = _load_or_report(args.file)
    if scenario is None:
        return EXIT_INVALID
    report = validate(scenario).to_json()
    if args.json:
        _write(None, json.dumps(report, indent=2, ensure_ascii=False).encode() + b"\n")
        return _VERDICT_EXIT[report["verdict"]]
    lines = [
        f"{report['verdict']}: {len(report['conflicts'])} conflict(s), "
        f"{len(report['findings'])} finding(s), {len(report['coverage'])} unchecked item(s)",
        f"  sha256 {report['document_hash']}",
    ]
    for c in report["conflicts"]:
        first, second = c["first"], c["second"]
        lines.append(
            f"  {c['kind']}  {c['resource']['kind']} {c['resource']['id']}  "
            f"{first['train']}@{first['position']} {_interval(c['first_interval'])}  "
            f"{second['train']}@{second['position']} {_interval(c['second_interval'])}  "
            f"deficit {c['deficit_s']} s"
        )
    for f in report["findings"]:
        where = f"{f['train']}@{f['position']}" + (f" {f['event']}" if f["event"] else "")
        ref = f" [{f['ref']}]" if f["ref"] else ""
        lines.append(f"  {f['code']}  {where}{ref}  {f['message']}")
    for item in report["coverage"]:
        lines.append(f"  {item['code']}  {item['train']}@{item['position']}  {item['message']}")
    _write(None, ("\n".join(lines) + "\n").encode())
    return _VERDICT_EXIT[report["verdict"]]


def _cmd_verify(args: argparse.Namespace) -> int:
    scenario = _load_or_report(args.file)
    if scenario is None:
        return EXIT_INVALID
    started = time.perf_counter()
    engine = validate(scenario).result.to_json()
    engine_s = time.perf_counter() - started
    started = time.perf_counter()
    reference = check(scenario)
    reference_s = time.perf_counter() - started
    timing = f"engine {engine_s * 1000:.1f} ms, reference {reference_s * 1000:.1f} ms"
    if engine == reference:
        print(
            f"agree: {engine['verdict']}, {len(engine['conflicts'])} conflict(s), "
            f"{len(engine['findings'])} finding(s), {len(engine['coverage'])} unchecked "
            f"item(s) ({timing})"
        )
        return EXIT_OK
    print(f"disagree ({timing})")
    if engine["verdict"] != reference["verdict"]:
        print(f"  verdict: engine {engine['verdict']}, reference {reference['verdict']}")
    for part in ("conflicts", "findings", "coverage"):
        ours = [json.dumps(x, sort_keys=True) for x in engine[part]]
        theirs = [json.dumps(x, sort_keys=True) for x in reference[part]]
        for item in sorted(set(ours) - set(theirs)):
            print(f"  {part}, engine only: {item}")
        for item in sorted(set(theirs) - set(ours)):
            print(f"  {part}, reference only: {item}")
    return EXIT_DISAGREE


def _print_issues(title: str, issues: Sequence[Issue]) -> None:
    print(f"switchyard: {title}: {len(issues)} issue(s)", file=sys.stderr)
    for issue in issues:
        pointer = issue.pointer if issue.pointer is not None else "-"
        print(f"  {issue.code}  {pointer}  {issue.message}", file=sys.stderr)


def _cmd_apply(args: argparse.Namespace) -> int:
    scenario = _load_or_report(args.file)
    if scenario is None:
        return EXIT_INVALID
    try:
        batch = parse_model(_read(args.batch), EditBatch)
    except InvalidDocument as exc:
        _print_issues("invalid edit batch", exc.issues)
        return EXIT_INVALID
    try:
        result = apply_batch(scenario, batch)
    except EditRejected as exc:
        _print_issues(f"edit rejected ({exc.layer})", exc.issues)
        return EXIT_INVALID
    _write(args.output, _serialize(result, args.pretty))
    print(f"sha256 {document_hash(result)}", file=sys.stderr)
    return EXIT_OK


def _cmd_diff(args: argparse.Namespace) -> int:
    a = _load_or_report(args.a)
    b = _load_or_report(args.b)
    if a is None or b is None:
        return EXIT_INVALID
    report = compare(a, b)
    if args.json:
        _write(None, json.dumps(report, indent=2, ensure_ascii=False).encode() + b"\n")
        return EXIT_OK
    conflicts = report["conflicts"]
    destination = report["destination_delay"]
    passenger = report["passenger_arrival_delay"]
    trains = report["trains"]
    lines = [
        f"verdict: {report['a']['verdict']} -> {report['b']['verdict']}",
        f"conflicts: {len(conflicts['resolved'])} resolved, "
        f"{len(conflicts['introduced'])} introduced, {len(conflicts['persisting'])} persisting",
        f"destination delay: {destination['trains_delayed']} train(s) late, "
        f"total {destination['total_s']} s, max {destination['max_s']} s",
        f"passenger arrival delay: {passenger['calls_delayed']} call(s) late, "
        f"total {passenger['total_s']} s, max {passenger['max_s']} s",
        f"trains: {len(trains['added'])} added, {len(trains['removed'])} removed, "
        f"{len(trains['changed'])} changed ({len(trains['path_changed'])} rerouted); "
        f"{len(report['calls'])} call change(s)",
    ]
    for name in ("resolved", "introduced"):
        lines += [f"  {name}: {c['kind']}  {c['key']}" for c in conflicts[name]]
    _write(None, ("\n".join(lines) + "\n").encode())
    return EXIT_OK


def _cmd_export(args: argparse.Namespace) -> int:
    scenario = _load_or_report(args.file)
    if scenario is None:
        return EXIT_INVALID
    if args.format == "csv":
        _write(args.output, timetable_csv(scenario).encode("utf-8"))
    else:
        title = Path(args.file).name if args.file != "-" else "Timetable"
        text = report_html(scenario, validate(scenario).to_json(), title=title)
        _write(args.output, text.encode("utf-8"))
    return EXIT_OK


def _cmd_retime(args: argparse.Namespace) -> int:
    scenario = _load_or_report(args.file)
    if scenario is None:
        return EXIT_INVALID
    try:
        batch = retime_batch(scenario, _read(args.csv), label=args.label)
    except RetimeRejected as exc:
        _print_issues("retime rejected", exc.issues)
        return EXIT_INVALID
    if args.base_rev is not None:
        batch = {"base_rev": args.base_rev, **batch}
    try:  # the batch is valid input for `apply` and `db edit`
        validate_model(batch, EditBatch if args.base_rev is None else EditRequest)
    except InvalidDocument as exc:
        _print_issues("invalid edit batch", exc.issues)
        return EXIT_INVALID
    _write(args.output, pretty_bytes(batch))
    print(f"{len(batch['operations'])} call(s) retimed", file=sys.stderr)
    return EXIT_OK


def _store(args: argparse.Namespace) -> Store:
    return Store(args.db)


def _print_commit(commit: Any) -> None:
    print(
        f"scenario {commit.scenario_id} revision {commit.rev} ({commit.kind}) "
        f"sha256 {commit.document_hash}"
    )


def _cmd_db_import(args: argparse.Namespace) -> int:
    scenario = _load_or_report(args.file)
    if scenario is None:
        return EXIT_INVALID
    _print_commit(_store(args).create_scenario(scenario, args.name, args.description))
    return EXIT_OK


def _cmd_db_list(args: argparse.Namespace) -> int:
    for info in _store(args).list_scenarios():
        origin = info["origin"]
        branch = f"  (from {origin['scenario_id']}@{origin['rev']})" if origin else ""
        print(f"{info['id']}  {info['name']}  head {info['head_rev']}{branch}")
    return EXIT_OK


def _cmd_db_log(args: argparse.Namespace) -> int:
    store = _store(args)
    info = store.scenario(args.scenario)
    for rev in store.revisions(args.scenario):
        mark = "*" if rev["rev"] == info["head_rev"] else " "
        digest = rev["document_hash"][:12]
        print(f"{mark} {rev['rev']:>4}  {rev['kind']:<6}  {digest}  {rev['summary']}")
    targets = {
        name: f"revision {info[name]['target_rev']}" if info[name]["available"] else "-"
        for name in ("undo", "redo")
    }
    print(f"undo: {targets['undo']}  redo: {targets['redo']}")
    return EXIT_OK


def _cmd_db_show(args: argparse.Namespace) -> int:
    _, scenario = _store(args).document(args.scenario, args.rev)
    _write(args.output, _serialize(scenario, args.pretty))
    return EXIT_OK


def _cmd_db_edit(args: argparse.Namespace) -> int:
    try:
        request = parse_model(_read(args.batch), EditRequest)
    except InvalidDocument as exc:
        _print_issues("invalid edit request", exc.issues)
        return EXIT_INVALID
    store = _store(args)
    try:
        commit = store.commit_edit(args.scenario, request)
    except StaleRevision as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_STALE
    except EditRejected as exc:
        _print_issues(f"edit rejected ({exc.layer})", exc.issues)
        return EXIT_INVALID
    except NoOpEdit as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_INVALID
    _print_commit(commit)
    # The edit is committed. A failure from here on does not undo it.
    try:
        report = store.validation(commit.scenario_id, commit.rev)
    except Exception as exc:  # reported, never raised: the revision is stored
        print(f"switchyard: committed, but validation failed: {exc}", file=sys.stderr)
        return EXIT_OK
    print(f"validation: {report['verdict']}, {len(report['conflicts'])} conflict(s)")
    return EXIT_OK


def _cmd_db_history(args: argparse.Namespace) -> int:
    store = _store(args)
    try:
        commit = (store.undo if args.command_name == "undo" else store.redo)(
            args.scenario, args.base_rev
        )
    except StaleRevision as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_STALE
    except (NothingToUndo, NothingToRedo) as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_INVALID
    _print_commit(commit)
    return EXIT_OK


def _cmd_db_branch(args: argparse.Namespace) -> int:
    _print_commit(_store(args).branch(args.scenario, args.rev, args.name, args.description))
    return EXIT_OK


def _revision_ref(text: str) -> tuple[int, int]:
    """``ID@REV``, such as ``1@3``."""
    scenario, at, rev = text.partition("@")
    if not (at and scenario.isdigit() and rev.isdigit()):
        raise argparse.ArgumentTypeError(f"expected ID@REV, such as 1@3, not {text!r}")
    return int(scenario), int(rev)


def _cmd_db_export(args: argparse.Namespace) -> int:
    if args.compare_to is not None and args.format != "html":
        print("switchyard: --compare-to needs --format html", file=sys.stderr)
        return EXIT_USAGE
    store = _store(args)
    rev, scenario = store.document(args.scenario, args.rev)
    if args.format == "json":
        data = document_pretty_bytes(scenario)
    elif args.format == "csv":
        data = timetable_csv(scenario).encode("utf-8")
    else:
        comparison, baseline = None, None
        if args.compare_to is not None:
            other_id, other_rev = args.compare_to
            _, other = store.document(other_id, other_rev)
            comparison = compare(other, scenario)
            other_name = store.scenario(other_id)["name"]
            baseline = f"{other_name}, revision {other_rev}"
        name = store.scenario(args.scenario)["name"]
        text = report_html(
            scenario,
            store.validation(args.scenario, rev),
            comparison=comparison,
            baseline=baseline,
            title=f"{name}, revision {rev}",
        )
        data = text.encode("utf-8")
    _write(args.output, data)
    return EXIT_OK


def _cmd_db_validate(args: argparse.Namespace) -> int:
    store = _store(args)
    rev = store.head(args.scenario) if args.rev is None else args.rev
    report = store.validation(args.scenario, rev)
    if args.json:
        _write(None, json.dumps(report, indent=2, ensure_ascii=False).encode() + b"\n")
    else:
        print(
            f"{report['verdict']}: {len(report['conflicts'])} conflict(s), "
            f"{len(report['findings'])} finding(s), {len(report['coverage'])} unchecked item(s)"
        )
    return _VERDICT_EXIT[report["verdict"]]


def _cmd_serve(args: argparse.Namespace) -> int:
    from switchyard.api.server import serve

    return serve(Path(args.db), port=args.port, open_browser=not args.no_browser)


def _cmd_canonicalize(args: argparse.Namespace) -> int:
    try:
        scenario = parse_document(_read(args.file))
    except InvalidDocument as exc:
        print(f"switchyard: invalid document: {exc}", file=sys.stderr)
        return EXIT_INVALID
    _write(args.output, _serialize(scenario, args.pretty))
    print(f"sha256 {document_hash(scenario)}", file=sys.stderr)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="switchyard", description="Railway timetable analysis and disruption recovery."
    )
    parser.add_argument("--version", action="version", version=f"switchyard {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    generate = commands.add_parser("generate", help="write a deterministic synthetic scenario")
    generate.add_argument("network", choices=sorted(_GENERATORS))
    generate.add_argument("--seed", type=int, default=1, help="variation seed (default 1)")
    generate.add_argument("-o", "--output", help="output file (default: standard output)")
    generate.add_argument("--pretty", action="store_true", help="indented output")
    generate.set_defaults(handler=_cmd_generate)

    check = commands.add_parser("check", help="validate a scenario document's structure")
    check.add_argument("file", help="scenario document, or - for standard input")
    check.add_argument("--json", action="store_true", help="machine-readable report")
    check.set_defaults(handler=_cmd_check)

    canonicalize = commands.add_parser(
        "canonicalize", help="rewrite a valid document in canonical form"
    )
    canonicalize.add_argument("file", help="scenario document, or - for standard input")
    canonicalize.add_argument("-o", "--output", help="output file (default: standard output)")
    canonicalize.add_argument("--pretty", action="store_true", help="indented output")
    canonicalize.set_defaults(handler=_cmd_canonicalize)

    validate_cmd = commands.add_parser("validate", help="check a timetable against the rules")
    validate_cmd.add_argument("file", help="scenario document, or - for standard input")
    validate_cmd.add_argument("--json", action="store_true", help="machine-readable report")
    validate_cmd.set_defaults(handler=_cmd_validate)

    verify_cmd = commands.add_parser(
        "verify", help="compare the engine with the independent reference checker"
    )
    verify_cmd.add_argument("file", help="scenario document, or - for standard input")
    verify_cmd.set_defaults(handler=_cmd_verify)

    apply_cmd = commands.add_parser("apply", help="apply an edit batch to a document")
    apply_cmd.add_argument("file", help="scenario document, or - for standard input")
    apply_cmd.add_argument("batch", help="edit batch (JSON)")
    apply_cmd.add_argument("-o", "--output", help="output file (default: standard output)")
    apply_cmd.add_argument("--pretty", action="store_true", help="indented output")
    apply_cmd.set_defaults(handler=_cmd_apply)

    diff_cmd = commands.add_parser("diff", help="compare two scenario documents")
    diff_cmd.add_argument("a", help="the earlier document")
    diff_cmd.add_argument("b", help="the later document")
    diff_cmd.add_argument("--json", action="store_true", help="machine-readable report")
    diff_cmd.set_defaults(handler=_cmd_diff)

    export = commands.add_parser("export", help="export a document as CSV or an HTML report")
    export.add_argument("file", help="scenario document, or - for standard input")
    export.add_argument("--format", required=True, choices=("csv", "html"))
    export.add_argument("-o", "--output", help="output file (default: standard output)")
    export.set_defaults(handler=_cmd_export)

    retime = commands.add_parser("retime", help="turn an edited timetable CSV into an edit batch")
    retime.add_argument("file", help="scenario document, or - for standard input")
    retime.add_argument("csv", help="timetable CSV with train, call, arr and dep columns")
    retime.add_argument("--label", default="Retime import", help="batch label")
    retime.add_argument(
        "--base-rev", type=int, help="add base_rev, for a stored scenario (db edit)"
    )
    retime.add_argument("-o", "--output", help="output file (default: standard output)")
    retime.set_defaults(handler=_cmd_retime)

    db = commands.add_parser("db", help="work with a scenario store")
    db.add_argument("db", help="store file (created if missing)")
    db_commands = db.add_subparsers(dest="command_name", required=True, metavar="COMMAND")

    db_import = db_commands.add_parser("import", help="store a document as a new scenario")
    db_import.add_argument("file", help="scenario document, or - for standard input")
    db_import.add_argument("--name", required=True)
    db_import.add_argument("--description", default="")
    db_import.set_defaults(handler=_cmd_db_import)

    db_list = db_commands.add_parser("list", help="list scenarios")
    db_list.set_defaults(handler=_cmd_db_list)

    db_log = db_commands.add_parser("log", help="show a scenario's revisions")
    db_log.add_argument("scenario", type=int)
    db_log.set_defaults(handler=_cmd_db_log)

    db_show = db_commands.add_parser("show", help="write a revision's document")
    db_show.add_argument("scenario", type=int)
    db_show.add_argument("--rev", type=int, help="revision (default: head)")
    db_show.add_argument("-o", "--output", help="output file (default: standard output)")
    db_show.add_argument("--pretty", action="store_true", help="indented output")
    db_show.set_defaults(handler=_cmd_db_show)

    db_edit = db_commands.add_parser("edit", help="commit an edit request")
    db_edit.add_argument("scenario", type=int)
    db_edit.add_argument("batch", help="edit request with base_rev (JSON)")
    db_edit.set_defaults(handler=_cmd_db_edit)

    for name in ("undo", "redo"):
        history = db_commands.add_parser(name, help=f"{name} the last edit")
        history.add_argument("scenario", type=int)
        history.add_argument("--base-rev", type=int, required=True, help="the current head")
        history.set_defaults(handler=_cmd_db_history)

    db_branch = db_commands.add_parser("branch", help="branch a scenario from a revision")
    db_branch.add_argument("scenario", type=int)
    db_branch.add_argument("--rev", type=int, help="revision (default: head)")
    db_branch.add_argument("--name", required=True)
    db_branch.add_argument("--description", default="")
    db_branch.set_defaults(handler=_cmd_db_branch)

    db_export = db_commands.add_parser(
        "export", help="export a revision as JSON, CSV or an HTML report"
    )
    db_export.add_argument("scenario", type=int)
    db_export.add_argument("--rev", type=int, help="revision (default: head)")
    db_export.add_argument("--format", required=True, choices=("json", "csv", "html"))
    db_export.add_argument(
        "--compare-to",
        type=_revision_ref,
        metavar="ID@REV",
        help="HTML only: add a comparison with this revision (before) to the report",
    )
    db_export.add_argument("-o", "--output", help="output file (default: standard output)")
    db_export.set_defaults(handler=_cmd_db_export)

    db_validate = db_commands.add_parser("validate", help="validate a revision")
    db_validate.add_argument("scenario", type=int)
    db_validate.add_argument("--rev", type=int, help="revision (default: head)")
    db_validate.add_argument("--json", action="store_true", help="machine-readable report")
    db_validate.set_defaults(handler=_cmd_db_validate)

    serve = commands.add_parser("serve", help="run the local workbench server")
    serve.add_argument("db", help="store file (created if missing)")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-browser", action="store_true", help="do not open a browser")
    serve.set_defaults(handler=_cmd_serve)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result: int = args.handler(args)
    except _FileError as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except StoreError as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return result
