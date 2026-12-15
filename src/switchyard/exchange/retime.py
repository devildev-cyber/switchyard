"""CSV retime import (docs/exchange.md §2).

A CSV file with at least the columns ``train``, ``call``, ``arr`` and ``dep``
becomes an edit batch of ``set_times`` operations, one for every call whose
times differ from the scenario. Other columns are ignored, so an exported
timetable can be edited in a spreadsheet and imported back.

Only the CSV itself is checked here. The batch is applied by the normal edit
pipeline, which validates the resulting document.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from typing import Any

from switchyard.model import Issue, Scenario
from switchyard.model.issues import json_pointer
from switchyard.model.schema import TIME_MAX_S
from switchyard.model.timefmt import parse_time

MAX_CSV_BYTES = 16 * 1024 * 1024
MAX_OPERATIONS = 10_000  # the limit of an edit batch (docs/edits.md §1)
REQUIRED_COLUMNS = ("train", "call", "arr", "dep")

_UTF8_BOM = b"\xef\xbb\xbf"
# Spreadsheets drop the leading zero of an hour: 8:05:00 is read as 08:05:00.
_SHORT_HOUR = re.compile(r"^\d:[0-5]\d:[0-5]\d$")


class RetimeRejected(Exception):
    """A CSV file that cannot be turned into an edit batch. Carries every issue found."""

    def __init__(self, issues: Iterable[Issue]) -> None:
        self.issues = tuple(dict.fromkeys(issues))  # in row order
        if not self.issues:
            raise ValueError("RetimeRejected requires at least one issue")
        first = self.issues[0]
        where = f" at {first.pointer}" if first.pointer else ""
        more = f" (and {len(self.issues) - 1} more)" if len(self.issues) > 1 else ""
        super().__init__(f"{first.code}{where}: {first.message}{more}")


def _cell(row: int, column: str) -> str:
    return json_pointer("rows", row, column)


def _parse_time(text: str, row: int, column: str, issues: list[Issue]) -> int | None:
    """A time cell: empty for null, otherwise ``HH:MM:SS``. Appends an issue if invalid."""
    if text == "":
        return None
    try:
        value = parse_time("0" + text if _SHORT_HOUR.match(text) else text)
    except ValueError:
        issues.append(
            Issue("retime.time", _cell(row, column), f"{text!r} is not a time (HH:MM:SS)")
        )
        return None
    if value > TIME_MAX_S:
        issues.append(
            Issue("retime.time", _cell(row, column), f"{text!r} is later than 7 days (168:00:00)")
        )
        return None
    return value


def _text(data: bytes) -> str:
    if len(data) > MAX_CSV_BYTES:
        raise RetimeRejected(
            [Issue("retime.too_large", None, f"the CSV file exceeds {MAX_CSV_BYTES} bytes")]
        )
    if data.startswith(_UTF8_BOM):
        data = data[len(_UTF8_BOM) :]  # spreadsheets write one
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RetimeRejected(
            [Issue("retime.encoding", None, f"invalid UTF-8 at byte {exc.start}")]
        ) from None


def _columns(header: list[str] | None) -> dict[str, int]:
    """Indexes of the required columns. Raises RetimeRejected."""
    if header is None or header == []:
        raise RetimeRejected([Issue("retime.header", "/header", "the file has no header row")])
    issues = []
    columns: dict[str, int] = {}
    for name in REQUIRED_COLUMNS:
        found = [i for i, cell in enumerate(header) if cell == name]
        if not found:
            issues.append(Issue("retime.header", "/header", f"missing column {name!r}"))
        elif len(found) > 1:
            issues.append(Issue("retime.header", "/header", f"column {name!r} appears twice"))
        else:
            columns[name] = found[0]
    if issues:
        raise RetimeRejected(issues)
    return columns


def retime_batch(scenario: Scenario, csv_bytes: bytes, *, label: str) -> dict[str, Any]:
    """An edit batch that gives the calls of ``scenario`` the times in the CSV file.

    Returns ``{"label": label, "operations": [...]}`` with one ``set_times``
    operation per changed call, trains in id order and calls in path order.
    Raises RetimeRejected with every issue found.
    """
    reader = csv.reader(io.StringIO(_text(csv_bytes), newline=""), strict=True)
    issues: list[Issue] = []
    try:
        columns = _columns(next(reader, None))
    except csv.Error as exc:
        raise RetimeRejected([Issue("retime.syntax", "/header", f"malformed CSV: {exc}")]) from None
    width = max(columns.values()) + 1
    times: dict[tuple[str, str], tuple[int | None, int | None]] = {}
    row = 0
    while True:
        row += 1
        try:
            cells = next(reader, None)
        except csv.Error as exc:
            issues.append(
                Issue("retime.syntax", json_pointer("rows", row), f"malformed CSV: {exc}")
            )
            break
        if cells is None:
            break
        if all(cell == "" for cell in cells):
            continue  # a blank line
        if len(cells) < width:
            issues.append(
                Issue(
                    "retime.syntax",
                    json_pointer("rows", row),
                    f"the row has {len(cells)} fields; the header has more",
                )
            )
            continue
        train_id, call_id = cells[columns["train"]], cells[columns["call"]]
        arr = _parse_time(cells[columns["arr"]], row, "arr", issues)
        dep = _parse_time(cells[columns["dep"]], row, "dep", issues)
        train = scenario.trains.get(train_id)
        if train is None:
            issues.append(
                Issue("retime.unknown_train", _cell(row, "train"), f"no train {train_id!r}")
            )
            continue
        if all(call.id != call_id for _, call in train.calls()):
            issues.append(
                Issue(
                    "retime.unknown_call",
                    _cell(row, "call"),
                    f"train {train_id!r} has no call {call_id!r}",
                )
            )
            continue
        if (train_id, call_id) in times:
            issues.append(
                Issue(
                    "retime.duplicate",
                    _cell(row, "call"),
                    f"call {call_id!r} of train {train_id!r} appears in an earlier row",
                )
            )
            continue
        times[(train_id, call_id)] = (arr, dep)
    if issues:
        raise RetimeRejected(issues)

    operations: list[dict[str, Any]] = []
    for train_id in sorted(scenario.trains):
        for _, call in scenario.trains[train_id].calls():
            wanted = times.get((train_id, call.id))
            if wanted is not None and wanted != (call.arr, call.dep):
                operations.append(
                    {
                        "op": "set_times",
                        "train": train_id,
                        "call": call.id,
                        "arr": wanted[0],
                        "dep": wanted[1],
                    }
                )
    if not operations:
        raise RetimeRejected(
            [Issue("retime.no_changes", None, "the file changes no time of the scenario")]
        )
    if len(operations) > MAX_OPERATIONS:
        raise RetimeRejected(
            [
                Issue(
                    "retime.too_many_changes",
                    None,
                    f"{len(operations)} calls change; one batch holds at most {MAX_OPERATIONS}",
                )
            ]
        )
    return {"label": label, "operations": operations}
