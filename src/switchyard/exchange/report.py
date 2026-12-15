"""Printable HTML report of a scenario's validation (docs/exchange.md §3).

The report is one self-contained HTML5 document: inline CSS, no scripts, no
external resources. Every value taken from the scenario or the report is
escaped. The same inputs always give the same text.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from html import escape
from typing import Any

from switchyard.model import Scenario
from switchyard.model.schema import CallElement, Closure, SectionElement, SpeedRestriction
from switchyard.model.timefmt import format_time

_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 1200px; padding: 24px 32px 48px;
  font: 13px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial,
  sans-serif; color: #1d232b; background: #fff; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 16px; margin: 28px 0 8px; padding-bottom: 4px; border-bottom: 2px solid #d5dbe2; }
h3 { font-size: 14px; margin: 18px 0 6px; }
.sub { color: #5b6673; margin: 0 0 16px; }
code, .mono { font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; font-size: 12px; }
table { border-collapse: collapse; width: 100%; margin: 4px 0 8px; }
th, td { text-align: left; vertical-align: top; padding: 4px 8px;
  border-bottom: 1px solid #e3e7ec; }
th { background: #f3f5f8; font-weight: 600; white-space: nowrap; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td.time { font-variant-numeric: tabular-nums; white-space: nowrap; }
tr { break-inside: avoid; }
thead { display: table-header-group; }
.none { color: #5b6673; font-style: italic; }
.verdict { display: inline-block; padding: 6px 14px; border-radius: 4px; font-size: 18px;
  font-weight: 700; letter-spacing: .04em; border: 2px solid currentColor; }
.verdict-FEASIBLE { color: #17663a; background: #e8f5ec; }
.verdict-CONFLICTED { color: #a3261c; background: #fbeae8; }
.verdict-INCOMPLETE { color: #8a5300; background: #fdf3e1; }
dl.facts { display: grid; grid-template-columns: max-content 1fr; gap: 2px 16px; margin: 12px 0; }
dl.facts dt { color: #5b6673; }
dl.facts dd { margin: 0; }
.counts { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; padding: 0; list-style: none; }
.counts li { border: 1px solid #d5dbe2; border-radius: 4px; padding: 4px 10px; }
.counts b { font-variant-numeric: tabular-nums; }
.late { color: #a3261c; }
.early { color: #17663a; }
section.train { break-inside: avoid; }
@media print {
  body { padding: 0; max-width: none; font-size: 10.5px; }
  h2 { break-after: avoid; }
  h3 { break-after: avoid; }
  .verdict { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
"""


def _e(value: Any) -> str:
    return escape(str(value), quote=True)


def _time(value: int | None) -> str:
    return "" if value is None else format_time(value)


def _interval(interval: Sequence[int]) -> str:
    return f"{format_time(interval[0])}–{format_time(interval[1])}"


def _signed(seconds: int) -> str:
    css = "late" if seconds > 0 else "early" if seconds < 0 else ""
    text = f"{seconds:+d} s" if seconds else "0 s"
    return f'<span class="{css}">{_e(text)}</span>' if css else _e(text)


class _Cell:
    """A table cell: escaped text, or trusted markup built here, with a CSS class."""

    def __init__(self, text: Any = "", *, markup: str | None = None, css: str = "") -> None:
        self.html = markup if markup is not None else _e(text)
        self.css = css


def _num(value: Any) -> _Cell:
    return _Cell(value, css="num")


def _table(
    headers: Sequence[str], rows: Iterable[Sequence[_Cell | str]], empty: str = "None."
) -> str:
    body = []
    for row in rows:
        cells = []
        for cell in row:
            item = cell if isinstance(cell, _Cell) else _Cell(cell)
            attr = f' class="{item.css}"' if item.css else ""
            cells.append(f"<td{attr}>{item.html}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    if not body:
        return f'<p class="none">{_e(empty)}</p>\n'
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    return (
        f"<table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n"
        + "\n".join(body)
        + "\n</tbody>\n</table>\n"
    )


def _where(scenario: Scenario, train_id: str | None, position: str | None) -> str:
    """A path position with the call or section there, such as ``c2 (2)``."""
    if position is None:
        return ""
    train = scenario.trains.get(train_id) if train_id is not None else None
    if train is None:
        return position

    def name(index: int) -> str:
        if not 0 <= index < len(train.path):
            return "?"
        element = train.path[index]
        label: str = element.id if isinstance(element, CallElement) else element.section
        return label

    try:
        if position.endswith(":c"):
            index = int(position[:-2])
            return f"{name(index)}→{name(index + 1)} ({position})"
        return f"{name(int(position))} ({position})"
    except ValueError:
        return position


def _services(side: dict[str, Any]) -> str:
    train: str = side["train"]
    services = [s for s in side.get("services", []) if s != train]
    return train + (f" + {', '.join(services)}" if services else "")


# --- sections ------------------------------------------------------------------------------


def _summary(scenario: Scenario, report: dict[str, Any], title: str) -> str:
    infra = scenario.infrastructure
    verdict = report["verdict"]
    facts = [
        ("Document hash", f"<code>{_e(report['document_hash'])}</code>"),
        (
            "Horizon",
            _e(f"{format_time(scenario.horizon.start)} – {format_time(scenario.horizon.end)}"),
        ),
        ("Engine", _e(f"{report['engine_version']}, rules version {report['rules_version']}")),
    ]
    counts = [
        ("trains", len(scenario.trains)),
        ("turnbacks", len(scenario.turnbacks)),
        ("disruptions", len(scenario.disruptions)),
        ("locations", len(infra.locations)),
        ("sections", len(infra.sections)),
        ("station tracks", len(infra.station_tracks)),
        ("conflicts", len(report["conflicts"])),
        ("findings", len(report["findings"])),
        ("unchecked items", len(report["coverage"])),
    ]
    return (
        f"<header>\n<h1>{_e(title)}</h1>\n"
        '<p class="sub">Switchyard timetable report</p>\n'
        f'<p><span class="verdict verdict-{_e(verdict)}">{_e(verdict)}</span></p>\n'
        '<dl class="facts">\n'
        + "".join(f"<dt>{_e(k)}</dt><dd>{v}</dd>\n" for k, v in facts)
        + '</dl>\n<ul class="counts">\n'
        + "".join(f"<li><b>{n}</b> {_e(label)}</li>\n" for label, n in counts)
        + "</ul>\n</header>\n"
    )


def _conflicts(scenario: Scenario, report: dict[str, Any]) -> str:
    rows = []
    for c in report["conflicts"]:
        first, second = c["first"], c["second"]
        rows.append(
            [
                _Cell(markup=f"<code>{_e(c['key'])}</code>"),
                c["kind"],
                f"{c['resource']['kind']} {c['resource']['id']}",
                _Cell(
                    markup=f"{_e(_services(first))}<br>"
                    f"{_e(_where(scenario, first['train'], first['position']))}"
                ),
                _Cell(_interval(c["first_interval"]), css="time"),
                _Cell(
                    markup=f"{_e(_services(second))}<br>"
                    f"{_e(_where(scenario, second['train'], second['position']))}"
                ),
                _Cell(_interval(c["second_interval"]), css="time"),
                _num(f"{c['gap_s']} s"),
                _num(f"{c['deficit_s']} s"),
                c["message"],
            ]
        )
    headers = (
        "Key",
        "Kind",
        "Resource",
        "First",
        "First interval",
        "Second",
        "Second interval",
        "Gap",
        "Deficit",
        "Message",
    )
    return "<section>\n<h2>Conflicts</h2>\n" + _table(headers, rows) + "</section>\n"


def _findings(scenario: Scenario, report: dict[str, Any]) -> str:
    rows = []
    for f in report["findings"]:
        position = _where(scenario, f["train"], f["position"])
        if f["event"]:
            position += f" {f['event']}"
        deficit = "" if f["deficit"] is None else f"{f['deficit']} {f['unit'] or ''}".strip()
        rows.append(
            [
                _Cell(markup=f"<code>{_e(f['code'])}</code>"),
                ", ".join(f["services"]) if f["services"] else (f["train"] or ""),
                position,
                _num(deficit),
                f["message"],
            ]
        )
    headers = ("Code", "Train", "Position", "Deficit", "Message")
    return "<section>\n<h2>Findings</h2>\n" + _table(headers, rows) + "</section>\n"


def _coverage(scenario: Scenario, report: dict[str, Any]) -> str:
    rows = [
        [
            _Cell(markup=f"<code>{_e(item['code'])}</code>"),
            item["train"],
            _where(scenario, item["train"], item["position"]),
            item["message"],
        ]
        for item in report["coverage"]
    ]
    headers = ("Code", "Train", "Position", "Message")
    return (
        "<section>\n<h2>Validation coverage</h2>\n"
        + _table(headers, rows, "Every rule was checked.")
        + "</section>\n"
    )


def _disruptions(scenario: Scenario) -> str:
    rows: list[list[_Cell | str]] = []
    for ident in sorted(scenario.disruptions):
        d = scenario.disruptions[ident]
        if isinstance(d, Closure):
            target = f"{d.resource.kind} {d.resource.id}"
            when = _interval((d.window.start, d.window.end))
            detail = "closed"
        elif isinstance(d, SpeedRestriction):
            target = f"section {d.section}"
            when = _interval((d.window.start, d.window.end))
            detail = f"{d.speed_kmh} km/h, {d.extra_s} s extra"
        else:
            target = f"train {d.train}, call {d.call}"
            when = f"{d.event} not before {format_time(d.not_before)}"
            detail = "delay"
        rows.append([ident, d.kind.replace("_", " "), target, _Cell(when, css="time"), detail])
    headers = ("Id", "Kind", "Applies to", "When", "Detail")
    return "<section>\n<h2>Disruptions</h2>\n" + _table(headers, rows) + "</section>\n"


def _timetable(scenario: Scenario) -> str:
    infra = scenario.infrastructure
    parts = ["<section>\n<h2>Timetable</h2>\n"]
    if not scenario.trains:
        parts.append('<p class="none">No trains.</p>\n')
    for train_id in sorted(scenario.trains):
        train = scenario.trains[train_id]
        rows: list[list[_Cell | str]] = []
        for element in train.path:
            if isinstance(element, SectionElement):
                continue
            track = infra.station_tracks[element.track]
            rows.append(
                [
                    element.id,
                    infra.locations[track.location].name,
                    f"{element.track} ({track.label})",
                    element.activity,
                    _Cell(_time(element.arr), css="time"),
                    _Cell(_time(element.dep), css="time"),
                    _num(f"{element.min_dwell_s} s"),
                ]
            )
        parts.append(
            '<section class="train">\n'
            f"<h3>{_e(train_id)} · {_e(train.headcode)} "
            f'<span class="sub">({_e(train.category)}, {_e(train.stock)})</span></h3>\n'
            + _table(("Call", "Location", "Track", "Activity", "Arr", "Dep", "Min dwell"), rows)
            + "</section>\n"
        )
    parts.append("</section>\n")
    return "".join(parts)


def _comparison(comparison: dict[str, Any], baseline: str | None) -> str:
    a, b = comparison["a"], comparison["b"]
    destination = comparison["destination_delay"]
    passenger = comparison["passenger_arrival_delay"]
    conflicts = comparison["conflicts"]
    trains = comparison["trains"]
    intro = (
        f"<p>Compared with {_e(baseline)} (before) → this timetable (after).</p>\n"
        if baseline
        else "<p>Before → after.</p>\n"
    )
    verdicts = _table(
        ("", "Verdict", "Document hash"),
        [
            ["Before", a["verdict"], _Cell(markup=f"<code>{_e(a['document_hash'])}</code>")],
            ["After", b["verdict"], _Cell(markup=f"<code>{_e(b['document_hash'])}</code>")],
        ],
    )
    kpis = _table(
        ("Measure", "Late", "Total", "Maximum"),
        [
            [
                "Destination delay",
                _num(f"{destination['trains_delayed']} train(s)"),
                _num(f"{destination['total_s']} s"),
                _num(f"{destination['max_s']} s"),
            ],
            [
                "Passenger arrival delay",
                _num(f"{passenger['calls_delayed']} call(s)"),
                _num(f"{passenger['total_s']} s"),
                _num(f"{passenger['max_s']} s"),
            ],
        ],
    )
    conflict_rows: list[list[_Cell | str]] = []
    for state in ("resolved", "introduced"):
        conflict_rows += [
            [state, _Cell(markup=f"<code>{_e(c['key'])}</code>"), c["kind"], ""]
            for c in conflicts[state]
        ]
    conflict_rows += [
        [
            "persisting",
            _Cell(markup=f"<code>{_e(c['key'])}</code>"),
            c["kind"],
            _Cell(markup=_signed(c["deficit_delta_s"]), css="num"),
        ]
        for c in conflicts["persisting"]
    ]
    delays = _table(
        ("Train", "Arrival at destination"),
        [
            [row["train"], _Cell(markup=_signed(row["delta_s"]), css="num")]
            for row in destination["per_train"]
        ],
        "No train arrives at its destination at a different time.",
    )
    counts = (
        f"<p>Conflicts: {len(conflicts['resolved'])} resolved, "
        f"{len(conflicts['introduced'])} introduced, {len(conflicts['persisting'])} persisting. "
        f"Trains: {len(trains['added'])} added, {len(trains['removed'])} removed, "
        f"{len(trains['changed'])} changed ({len(trains['path_changed'])} rerouted); "
        f"{len(comparison['calls'])} call change(s). "
        f"Findings: {sum(comparison['findings']['a'].values())} before, "
        f"{sum(comparison['findings']['b'].values())} after.</p>\n"
    )
    return (
        "<section>\n<h2>Comparison</h2>\n"
        + intro
        + verdicts
        + "<h3>Delay</h3>\n"
        + kpis
        + "<h3>Conflicts</h3>\n"
        + counts
        + _table(("Change", "Key", "Kind", "Deficit change"), conflict_rows)
        + "<h3>Destination delay by train</h3>\n"
        + delays
        + "</section>\n"
    )


def report_html(
    scenario: Scenario,
    report_json: dict[str, Any],
    *,
    comparison: dict[str, Any] | None = None,
    baseline: str | None = None,
    title: str,
) -> str:
    """A printable HTML report of ``scenario`` and its validation report.

    ``report_json`` is ``Report.to_json()`` of the scenario. ``comparison`` is
    the result of ``compare(before, scenario)``; ``baseline`` names the
    timetable it was compared with.
    """
    parts = [
        "<!DOCTYPE html>\n",
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n',
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        '<meta name="generator" content="Switchyard">\n',
        f"<title>{_e(title)}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n",
        _summary(scenario, report_json, title),
        "<main>\n",
        _comparison(comparison, baseline) if comparison is not None else "",
        _conflicts(scenario, report_json),
        _findings(scenario, report_json),
        _coverage(scenario, report_json),
        _disruptions(scenario),
        _timetable(scenario),
        "</main>\n</body>\n</html>\n",
    ]
    return "".join(parts)
