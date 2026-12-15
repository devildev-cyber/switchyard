# Exchange

Switchyard exchanges timetables with other tools in three ways:

- a **timetable CSV** for spreadsheets and other planning tools;
- a printable **HTML report** of a timetable, its validation and, optionally,
  a comparison with another timetable;
- a **retime import**, which turns an edited timetable CSV into an edit batch.

Exports are available from the command line (`switchyard export`,
`switchyard db … export`) and the local API (`…/revisions/{r}/export.json`,
`export.csv`, `export.html`). The retime import is available as
`switchyard retime` and `POST /api/scenarios/{s}/retime`.

The same input always gives byte-identical output.

---

## 1. Timetable CSV

One row per call. Trains are in id order and calls in path order.

| Column | Content |
|---|---|
| `train` | Train id |
| `headcode` | Headcode |
| `category` | `passenger`, `freight` or `empty` |
| `call` | Call id |
| `location` | Location id of the call's station track |
| `track` | Station track id |
| `activity` | `passenger`, `operational` or `pass` |
| `arr`, `dep` | Stored arrival and departure, `HH:MM:SS`; empty for `null` |
| `min_dwell_s` | Minimum dwell in seconds |

- Times are seconds since the scenario epoch, written as `HH:MM:SS`. Hours
  continue past 24: `25:10:00` is 01:10:00 on the following day.
- The file follows RFC 4180: comma-separated, fields quoted where needed,
  CRLF line endings, a header row. It is UTF-8 without a byte-order mark.
- A text value that starts with `=`, `+`, `-`, `@`, a tab or a carriage
  return is written with a leading `'`, so that spreadsheets show it as text
  instead of evaluating it as a formula.

Example:

```csv
train,headcode,category,call,location,track,activity,arr,dep,min_dwell_s
T1,1A01,passenger,c1,A,A.1,passenger,00:50:00,01:00:00,0
T1,1A01,passenger,c2,H,H.1,passenger,01:05:00,01:06:00,30
```

---

## 2. Retime import

A retime import reads a CSV file and produces an edit batch of `set_times`
operations ([edits.md §2](edits.md#2-operations)). An exported timetable can
be edited in a spreadsheet and imported back.

**File.**

- UTF-8, at most 16 MiB. A leading byte-order mark, which spreadsheets often
  write, is ignored.
- RFC 4180 CSV. CRLF, LF and CR line endings are accepted.
- The header row must contain the columns `train`, `call`, `arr` and `dep`,
  each once, in any order. Other columns are ignored.
- Blank lines are skipped.

**Values.**

- `train` and `call` identify a call, exactly as in the scenario.
- `arr` and `dep` are `HH:MM:SS` (hours with one to three digits, up to
  `168:00:00`), or empty for `null`. A one-digit hour, such as `8:05:00`, is
  accepted because spreadsheets drop the leading zero.
- Calls that are not listed keep their times.

**Result.** One `set_times` operation for each listed call whose arrival or
departure differs from the scenario. The operation sets both values from the
file. Operations are ordered by train id, then path order.

```json
{
  "label": "Retime import",
  "operations": [
    {"op": "set_times", "train": "T1", "call": "c2", "arr": 3960, "dep": 4050}
  ]
}
```

The import checks only the file. The batch is then applied by the normal edit
pipeline, which rejects a structurally invalid result
([edits.md §3](edits.md#3-rejection)), for example a missing intermediate
time. Operational problems never reject a retime.

**Errors.** The whole file is rejected if anything is wrong, and every row
error is reported. Pointers locate the cell: `/rows/{n}/{column}`, where `n`
counts data rows from 1 (the header is not counted), or `/header`.

| Code | Pointer | Meaning |
|---|---|---|
| `retime.too_large` | – | The file exceeds 16 MiB. |
| `retime.encoding` | – | The file is not valid UTF-8. |
| `retime.header` | `/header` | There is no header row, or a required column is missing or appears twice. |
| `retime.syntax` | `/rows/{n}` | Malformed CSV quoting, or a row with fewer fields than the required columns need. |
| `retime.time` | `/rows/{n}/arr`, `/rows/{n}/dep` | Not a time, or later than 168:00:00. |
| `retime.unknown_train` | `/rows/{n}/train` | No train with that id. |
| `retime.unknown_call` | `/rows/{n}/call` | The train has no call with that id. |
| `retime.duplicate` | `/rows/{n}/call` | The call appears in an earlier row. |
| `retime.no_changes` | – | No listed call changes. |
| `retime.too_many_changes` | – | More than 10 000 calls change, the limit of one batch. |

**From the command line**, `switchyard retime FILE CSV [--label TEXT]
[--base-rev N] [-o OUT]` writes the batch. With `--base-rev` it is an edit
request for `switchyard db DB edit`; without it, a batch for
`switchyard apply`. A rejected file exits with status 1 and lists every issue.

**Through the API**, `POST /api/scenarios/{s}/retime` takes

```json
{"base_rev": 3, "label": "Retime import", "csv": "train,call,arr,dep\r\n…"}
```

and answers with an edit request (`base_rev`, `label`, `operations`). Nothing
is committed: the request can be previewed with `edits:preview` and committed
with `POST /api/scenarios/{s}/edits`. The `csv` string may contain tabs and
line breaks; every other rule of strict parsing applies. A `base_rev` that is
not the head is refused with `409 stale-revision`. A rejected file gives
`422 retime-rejected` with the issues above in `errors`.

---

## 3. HTML report

The report is one self-contained HTML file for reading and printing. It has
inline styles only: no scripts, no external fonts, images or links. Every
value from the scenario is escaped.

| Section | Content |
|---|---|
| Summary | Title, verdict, document hash, horizon, engine and rules version, counts of trains, turnbacks, disruptions, infrastructure, conflicts, findings and unchecked items |
| Comparison | Only when a comparison is requested: the verdict and document hash before and after, destination delay and passenger arrival delay, conflicts resolved, introduced and persisting (with the change in deficit), counts of changed trains, calls and findings, and the destination delay of each train whose arrival changed |
| Conflicts | Key, kind, resource, both trains with the services they carry and their path positions, both occupation intervals in `HH:MM:SS`, gap, deficit and message |
| Findings | Code, train, position, deficit with its unit, message |
| Validation coverage | Rule checks that could not be made |
| Disruptions | Closures, speed restrictions and delays with their windows |
| Timetable | Per train, in id order: each call with location, track, activity, arrival, departure and minimum dwell |

A comparison compares the other revision (before) with the exported one
(after), as in [edits.md §5](edits.md#5-comparison).

- `switchyard export FILE --format html` validates the document and writes
  the report.
- `switchyard db DB export ID [--rev N] --format html [--compare-to ID@REV]`
  writes the report of a stored revision, optionally compared with another
  revision of any scenario.
- `GET …/revisions/{r}/export.html[?compare_scenario=&compare_rev=]` does the
  same through the API. The two comparison parameters are given together or
  not at all.
