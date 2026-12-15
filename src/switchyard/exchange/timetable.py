"""Timetable export as CSV (docs/exchange.md §1).

One row per call: trains in id order, calls in path order. RFC 4180 with CRLF
line endings; the caller encodes the text as UTF-8 without a byte-order mark.
"""

from __future__ import annotations

import csv
import io

from switchyard.model import Scenario
from switchyard.model.timefmt import format_time

CSV_COLUMNS = (
    "train",
    "headcode",
    "category",
    "call",
    "location",
    "track",
    "activity",
    "arr",
    "dep",
    "min_dwell_s",
)

# A cell starting with one of these is read as a formula by spreadsheets.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def neutralise(text: str) -> str:
    """Text that a spreadsheet shows as text: a leading ``'`` before a formula start."""
    return "'" + text if text.startswith(_FORMULA_START) else text


def _time(value: int | None) -> str:
    return "" if value is None else format_time(value)


def timetable_csv(scenario: Scenario) -> str:
    """Every call of every train as CSV text with a header row."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(CSV_COLUMNS)
    tracks = scenario.infrastructure.station_tracks
    for train_id in sorted(scenario.trains):
        train = scenario.trains[train_id]
        for _, call in train.calls():
            writer.writerow(
                [
                    neutralise(train_id),
                    neutralise(train.headcode),
                    train.category,
                    neutralise(call.id),
                    neutralise(tracks[call.track].location),
                    neutralise(call.track),
                    call.activity,
                    _time(call.arr),
                    _time(call.dep),
                    str(call.min_dwell_s),
                ]
            )
    return out.getvalue()
