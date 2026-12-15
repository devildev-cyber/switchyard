"""Timetable CSV export, the HTML report, CSV retime import and their commands."""

from __future__ import annotations

import copy
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from builders import encode, minimal, shift_train, with_turnback
from switchyard.cli import EXIT_INVALID, EXIT_OK, EXIT_USAGE, main
from switchyard.compare import compare
from switchyard.edit import EditBatch, EditRequest, apply_batch
from switchyard.engine import validate
from switchyard.exchange import (
    MAX_CSV_BYTES,
    RetimeRejected,
    report_html,
    retime_batch,
    timetable_csv,
)
from switchyard.model import Issue, Scenario, parse_model, validate_data, validate_model
from switchyard.model.timefmt import format_time
from switchyard.store import Store

GOLDEN = (
    "train,headcode,category,call,location,track,activity,arr,dep,min_dwell_s\r\n"
    "T1,1A01,passenger,c1,A,A.1,passenger,00:50:00,01:00:00,0\r\n"
    "T1,1A01,passenger,c2,H,H.1,passenger,01:05:00,01:06:00,30\r\n"
    "T1,1A01,passenger,c3,B,B.1,passenger,01:11:00,01:20:00,0\r\n"
    "T2,1B01,passenger,c1,B,B.1,passenger,01:23:20,01:30:00,0\r\n"
    "T2,1B01,passenger,c2,H,H.1,pass,01:35:00,01:35:00,0\r\n"
    "T2,1B01,passenger,c3,A,A.1,passenger,01:40:00,01:50:00,0\r\n"
)


def scenario(data: dict[str, Any] | None = None) -> Scenario:
    return validate_data(data if data is not None else minimal())


def conflicted() -> dict[str, Any]:
    """T3 runs exactly as T1: conflicts on every resource they share."""
    data = minimal()
    data["trains"]["T3"] = copy.deepcopy(data["trains"]["T1"])
    data["trains"]["T3"]["headcode"] = "1A03"
    return data


def rejected(document: Scenario, text: str | bytes) -> list[tuple[str, str | None]]:
    data = text.encode("utf-8") if isinstance(text, str) else text
    with pytest.raises(RetimeRejected) as info:
        retime_batch(document, data, label="retime")
    return [(issue.code, issue.pointer) for issue in info.value.issues]


# --- CSV export ------------------------------------------------------------------------------


def test_timetable_csv_golden() -> None:
    text = timetable_csv(scenario())
    assert text == GOLDEN
    assert text.encode("utf-8")[:3] != b"\xef\xbb\xbf"


def test_csv_trains_are_in_id_order_and_null_times_are_empty() -> None:
    data = with_turnback(minimal())
    data["trains"] = {"T2": data["trains"]["T2"], "T1": data["trains"]["T1"]}
    lines = timetable_csv(scenario(data)).split("\r\n")
    assert [line.split(",")[0] for line in lines[1:-1]] == ["T1"] * 3 + ["T2"] * 3
    assert lines[3].endswith(",01:11:00,,0")  # T1's last departure is elided
    assert lines[4].split(",")[7:9] == ["", "01:30:00"]  # and T2's first arrival


@pytest.mark.parametrize("start", ["=", "+", "-", "@"])
def test_formula_injection_is_neutralised(start: str) -> None:
    data = minimal()
    data["trains"]["T1"]["headcode"] = f"{start}HYPERLINK(1)"
    rows = timetable_csv(scenario(data)).split("\r\n")
    assert rows[1].split(",")[1] == f"'{start}HYPERLINK(1)"


def test_csv_quotes_fields_with_separators() -> None:
    data = minimal()
    data["trains"]["T1"]["headcode"] = 'A "quoted", headcode'
    rows = timetable_csv(scenario(data)).split("\r\n")
    assert rows[1] == (
        'T1,"A ""quoted"", headcode",passenger,c1,A,A.1,passenger,00:50:00,01:00:00,0'
    )


def test_csv_is_deterministic_and_continues_past_midnight() -> None:
    data = shift_train(minimal(), "T2", 23 * 3600)
    assert timetable_csv(scenario(data)) == timetable_csv(scenario(copy.deepcopy(data)))
    assert "24:23:20,24:30:00" in timetable_csv(scenario(data))


# --- HTML report ------------------------------------------------------------------------------


VOID = {"meta", "br", "link", "img", "hr", "input", "col", "wbr"}


class _Balance(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.tags: set[str] = set()
        self.attributes: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        self.attributes += attrs
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}> with open {self.stack}")
        else:
            self.stack.pop()


def balanced(text: str) -> _Balance:
    parser = _Balance()
    parser.feed(text)
    parser.close()
    assert parser.errors == []
    assert parser.stack == []
    return parser


def test_report_is_self_contained_and_balanced() -> None:
    document = scenario(conflicted())
    report = validate(document).to_json()
    text = report_html(document, report, title="Minimal")
    assert text.startswith("<!DOCTYPE html>\n")
    parsed = balanced(text)
    assert {"html", "head", "body", "style", "table"} <= parsed.tags
    assert not parsed.tags & {"script", "link", "img", "iframe", "object"}
    assert not re.search(r"https?://|//[a-z]", text.split("</style>")[1])
    assert "url(" not in text
    assert "@import" not in text
    assert not any(name.startswith("on") for name, _ in parsed.attributes)
    assert report["verdict"] == "CONFLICTED"
    assert 'class="verdict verdict-CONFLICTED"' in text
    assert report["document_hash"] in text
    for conflict in report["conflicts"]:
        assert conflict["key"] in text
    first = report["conflicts"][0]["first_interval"]
    assert f"{format_time(first[0])}–{format_time(first[1])}" in text
    assert "<h2>Timetable</h2>" in text
    assert "1A03" in text
    assert "Comparison" not in text


def test_report_escapes_everything() -> None:
    data = conflicted()
    data["trains"]["T1"]["headcode"] = "<script>alert(1)</script>"
    data["infrastructure"]["locations"]["A"]["name"] = 'Alpha "&" <b>'
    document = scenario(data)
    text = report_html(document, validate(document).to_json(), title="<i>Title</i> & co")
    balanced(text)
    assert "<script" not in text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text
    assert "Alpha &quot;&amp;&quot; &lt;b&gt;" in text
    assert "<title>&lt;i&gt;Title&lt;/i&gt; &amp; co</title>" in text


def test_report_with_comparison_and_disruptions() -> None:
    before = scenario(conflicted())
    data = conflicted()
    shift_train(data, "T3", 900)
    data["disruptions"] = {
        "D1": {
            "kind": "closure",
            "resource": {"kind": "section", "id": "S2"},
            "window": {"start": 7200, "end": 9000},
        },
        "D2": {
            "kind": "delay",
            "train": "T2",
            "call": "c1",
            "event": "dep",
            "not_before": 5500,
        },
    }
    after = scenario(data)
    comparison = compare(before, after)
    assert comparison["conflicts"]["resolved"]
    text = report_html(
        after,
        validate(after).to_json(),
        comparison=comparison,
        baseline="Minimal, revision 1",
        title="Repaired",
    )
    balanced(text)
    section = text[text.index("<h2>Comparison</h2>") : text.index("<h2>Conflicts</h2>")]
    assert "Compared with Minimal, revision 1 (before)" in section
    assert "CONFLICTED" in section
    assert "Destination delay" in section
    assert "Passenger arrival delay" in section
    for row in comparison["conflicts"]["resolved"]:
        assert row["key"] in section
    assert ">T3</td>" in section
    assert "+900 s" in section
    assert "D1" in text
    assert "section S2" in text
    assert "02:00:00–02:30:00" in text
    assert "dep not before 01:31:40" in text


def test_report_is_deterministic() -> None:
    document = scenario(conflicted())
    first = report_html(document, validate(document).to_json(), title="T")
    again = scenario(conflicted())
    assert report_html(again, validate(again).to_json(), title="T") == first


# --- retime import ----------------------------------------------------------------------------


def test_retime_round_trip() -> None:
    document = scenario()
    edited = GOLDEN.replace(
        "T1,1A01,passenger,c2,H,H.1,passenger,01:05:00,01:06:00,30",
        "T1,1A01,passenger,c2,H,H.1,passenger,01:06:00,01:07:30,30",
    )
    batch = retime_batch(document, edited.encode("utf-8"), label="Later at Halt")
    assert batch == {
        "label": "Later at Halt",
        "operations": [{"op": "set_times", "train": "T1", "call": "c2", "arr": 3960, "dep": 4050}],
    }
    result = apply_batch(document, validate_model(batch, EditBatch))
    call = result.trains["T1"].path[2]
    assert (call.arr, call.dep) == (3960, 4050)  # type: ignore[union-attr]
    assert timetable_csv(result) == edited


def test_retime_operations_follow_train_and_path_order() -> None:
    text = (
        "dep,arr,call,train,note\n"
        "01:51:00,01:41:00,c3,T2,x\n"
        "01:21:00,,c3,T1,\n"
        "01:00:00,00:51:00,c1,T1,\n"
        "01:06:00,01:05:00,c2,T1,unchanged\n"
    )
    batch = retime_batch(scenario(), text.encode(), label="x")
    assert [(op["train"], op["call"], op["arr"], op["dep"]) for op in batch["operations"]] == [
        ("T1", "c1", 3060, 3600),
        ("T1", "c3", None, 4860),
        ("T2", "c3", 6060, 6660),
    ]


def test_retime_accepts_a_bom_crlf_a_short_hour_and_blank_lines() -> None:
    text = "train,call,arr,dep\r\nT1,c1,0:51:00,1:00:00\r\n\r\n"
    batch = retime_batch(scenario(), b"\xef\xbb\xbf" + text.encode(), label="x")
    assert batch["operations"] == [
        {"op": "set_times", "train": "T1", "call": "c1", "arr": 3060, "dep": 3600}
    ]


def test_retime_reports_every_row_error() -> None:
    text = (
        "train,call,arr,dep\n"
        "T9,c1,,\n"  # 1
        "T1,c9,,\n"  # 2
        "T1,c1,8h,25:61:00\n"  # 3
        "T1,c2,01:05:00,01:06:00\n"  # 4
        "T1,c2,01:05:00,01:06:00\n"  # 5
        "T2,c1,169:00:00,\n"  # 6
        "T2\n"  # 7
    )
    assert rejected(scenario(), text) == [
        ("retime.unknown_train", "/rows/1/train"),
        ("retime.unknown_call", "/rows/2/call"),
        ("retime.time", "/rows/3/arr"),
        ("retime.time", "/rows/3/dep"),
        ("retime.duplicate", "/rows/5/call"),
        ("retime.time", "/rows/6/arr"),
        ("retime.syntax", "/rows/7"),
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", [("retime.header", "/header")]),
        ("train,call,arr\nT1,c1,00:50:00\n", [("retime.header", "/header")]),
        (
            "train,train,call\n",
            [("retime.header", "/header")] * 3,  # train twice; arr and dep missing
        ),
        ("train,call,arr,dep\n", [("retime.no_changes", None)]),
        ("train,call,arr,dep\nT1,c1,00:50:00,01:00:00\n", [("retime.no_changes", None)]),
        ('train,call,arr,dep\nT1,c1,"00:50:00,01:00:00\n', [("retime.syntax", "/rows/1")]),
    ],
)
def test_retime_header_and_file_errors(text: str, expected: list[tuple[str, str | None]]) -> None:
    assert rejected(scenario(), text) == expected


def test_retime_encoding_and_size() -> None:
    assert rejected(scenario(), b"train,call,arr,dep\nT1,\xff,,\n") == [("retime.encoding", None)]
    assert rejected(scenario(), b" " * (MAX_CSV_BYTES + 1)) == [("retime.too_large", None)]


def test_retime_rejection_carries_issues() -> None:
    with pytest.raises(RetimeRejected) as info:
        retime_batch(scenario(), b"train,call,arr,dep\nT9,c1,,\n", label="x")
    assert info.value.issues == (Issue("retime.unknown_train", "/rows/1/train", "no train 'T9'"),)
    assert str(info.value) == "retime.unknown_train at /rows/1/train: no train 'T9'"


def test_a_structurally_invalid_retime_is_left_to_the_edit_pipeline() -> None:
    from switchyard.edit import EditRejected

    batch = retime_batch(scenario(), b"train,call,arr,dep\nT1,c2,,\n", label="x")
    with pytest.raises(EditRejected) as info:
        apply_batch(scenario(), validate_model(batch, EditBatch))
    assert info.value.layer == "document"


# --- commands ---------------------------------------------------------------------------------


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    path = tmp_path / "work dir"
    path.mkdir()
    return path


def test_export_command(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    doc = workdir / "minimal.json"
    doc.write_bytes(encode(conflicted()))
    out = workdir / "t.csv"
    assert main(["export", str(doc), "--format", "csv", "-o", str(out)]) == EXIT_OK
    assert out.read_bytes() == timetable_csv(scenario(conflicted())).encode("utf-8")
    assert main(["export", str(doc), "--format", "html"]) == EXIT_OK
    text = capsys.readouterr().out
    assert "<title>minimal.json</title>" in text
    assert "verdict-CONFLICTED" in text
    bad = workdir / "bad.json"
    bad.write_bytes(b"{}")
    assert main(["export", str(bad), "--format", "csv"]) == EXIT_INVALID


def test_retime_command(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    doc, table, batch_file = workdir / "doc.json", workdir / "t.csv", workdir / "batch.json"
    doc.write_bytes(encode(minimal()))
    table.write_text(GOLDEN.replace("01:40:00,01:50:00", "01:41:00,01:51:00"), newline="")
    args = ["retime", str(doc), str(table), "--label", "Later", "-o", str(batch_file)]
    assert main(args) == EXIT_OK
    assert "1 call(s) retimed" in capsys.readouterr().err
    batch = json.loads(batch_file.read_bytes())
    assert batch == {
        "label": "Later",
        "operations": [{"op": "set_times", "train": "T2", "call": "c3", "arr": 6060, "dep": 6660}],
    }
    out = workdir / "after.json"
    assert main(["apply", str(doc), str(batch_file), "-o", str(out)]) == EXIT_OK
    assert "01:41:00,01:51:00" in timetable_csv(scenario(json.loads(out.read_bytes())))

    assert main([*args, "--base-rev", "3"]) == EXIT_OK
    parse_model(batch_file.read_bytes(), EditRequest)
    assert json.loads(batch_file.read_bytes())["base_rev"] == 3

    table.write_text("train,call,arr,dep\nT1,c1,x,\n")
    assert main(["retime", str(doc), str(table)]) == EXIT_INVALID
    err = capsys.readouterr().err
    assert "retime rejected: 1 issue(s)" in err
    assert "retime.time  /rows/1/arr" in err
    table.write_text(GOLDEN.replace("01:40:00", "01:41:00"), newline="")
    assert main(["retime", str(doc), str(table), "--label", ""]) == EXIT_INVALID
    assert "invalid edit batch" in capsys.readouterr().err
    assert main(["retime", str(doc), str(workdir / "missing.csv")]) == EXIT_USAGE


def test_db_export_command(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = workdir / "s.sqlite3"
    store = Store(db)
    sid = store.create_scenario(scenario(conflicted()), "Minimal").scenario_id
    data = conflicted()
    shift_train(data, "T3", 900)
    request = {
        "base_rev": 1,
        "label": "move T3",
        "operations": [
            {"op": "shift", "train": "T3", "from_call": "c1", "from_event": "arr", "delta_s": 900}
        ],
    }
    store.commit_edit(sid, parse_model(json.dumps(request).encode(), EditRequest))
    base = ["db", str(db), "export", str(sid)]

    out = workdir / "r1.json"
    assert main([*base, "--rev", "1", "--format", "json", "-o", str(out)]) == EXIT_OK
    assert (
        out.read_bytes()
        == (json.dumps(conflicted(), indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    )
    assert main([*base, "--format", "csv"]) == EXIT_OK
    assert capsys.readouterr().out == timetable_csv(scenario(data))

    assert main([*base, "--format", "html", "--compare-to", f"{sid}@1"]) == EXIT_OK
    text = capsys.readouterr().out
    balanced(text)
    assert "<title>Minimal, revision 2</title>" in text
    assert "Compared with Minimal, revision 1 (before)" in text

    assert main([*base, "--format", "csv", "--compare-to", f"{sid}@1"]) == EXIT_USAGE
    assert "--compare-to needs --format html" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main([*base, "--format", "html", "--compare-to", "1"])
    assert main([*base, "--rev", "9", "--format", "csv"]) == EXIT_USAGE
    assert "has no revision 9" in capsys.readouterr().err
