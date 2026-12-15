"""Command-line interface.

Exit status: 0 success, 1 invalid document, 2 usage or file error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from switchyard import __version__
from switchyard.model import (
    InvalidDocument,
    Scenario,
    document_bytes,
    document_hash,
    document_pretty_bytes,
    parse_document,
)
from switchyard.model.timefmt import format_time
from switchyard.synth import generate_regional

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result: int = args.handler(args)
    except _FileError as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return result
