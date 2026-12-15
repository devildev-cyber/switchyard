from __future__ import annotations

import json
from pathlib import Path

import pytest

from builders import encode, encode_pretty, minimal
from switchyard.cli import EXIT_INVALID, EXIT_OK, EXIT_USAGE, main


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    # Paths with spaces must work everywhere.
    path = tmp_path / "work dir"
    path.mkdir()
    return path


def test_generate_then_check(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = workdir / "regional 7.json"
    assert main(["generate", "regional", "--seed", "7", "-o", str(out)]) == EXIT_OK
    assert main(["check", str(out)]) == EXIT_OK
    report = capsys.readouterr().out
    assert report.startswith("valid: sha256 ")
    assert "122 trains" in report


def test_check_json_report_for_invalid_document(
    workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = minimal()
    data["trains"]["T1"]["stock"] = "DMU"
    path = workdir / "bad.json"
    path.write_bytes(encode(data))
    assert main(["check", "--json", str(path)]) == EXIT_INVALID
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "valid": False,
        "issues": [
            {
                "code": "structure.unknown_reference",
                "pointer": "/trains/T1/stock",
                "message": "unknown stock type 'DMU'",
            }
        ],
    }


def test_check_text_report_lists_issues(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = workdir / "dup.json"
    path.write_bytes(b'{"a": 1, "a": 2}')
    assert main(["check", str(path)]) == EXIT_INVALID
    assert (
        capsys.readouterr().out
        == "invalid: 1 issue(s)\n  json.duplicate_key  -  duplicate key 'a'\n"
    )


def test_canonicalize_pretty_input(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = workdir / "pretty.json"
    source.write_bytes(encode_pretty(minimal()))
    target = workdir / "canonical.json"
    assert main(["canonicalize", str(source), "-o", str(target)]) == EXIT_OK
    assert target.read_bytes() == encode(minimal())
    assert capsys.readouterr().err.startswith("sha256 ")


def test_canonicalize_rejects_invalid(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = workdir / "bad.json"
    source.write_bytes(b'{"format": "switchyard.scenario", "format_version": 1.0}')
    assert main(["canonicalize", str(source)]) == EXIT_INVALID
    assert "json.float" in capsys.readouterr().err


def test_missing_file_is_a_usage_error(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(workdir / "absent.json")]) == EXIT_USAGE
    assert "cannot read" in capsys.readouterr().err


def test_unknown_command_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as info:
        main(["frobnicate"])
    assert info.value.code == EXIT_USAGE


def test_validate_exit_status_follows_the_verdict(
    workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from switchyard.cli import EXIT_CONFLICTED, EXIT_INCOMPLETE

    path = workdir / "scenario.json"
    path.write_bytes(encode(minimal()))
    assert main(["validate", str(path)]) == EXIT_OK
    assert capsys.readouterr().out.startswith("FEASIBLE: 0 conflict(s)")

    data = minimal()
    data["trains"]["T3"] = data["trains"]["T1"]
    path.write_bytes(encode(data))
    assert main(["validate", str(path)]) == EXIT_CONFLICTED
    assert (
        "PLATFORM_OCCUPATION  station_track A.1  T1@0 00:49:30–01:00:30" in capsys.readouterr().out
    )
    assert main(["validate", "--json", str(path)]) == EXIT_CONFLICTED
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == "CONFLICTED"
    assert all("message" in c for c in report["conflicts"])

    del data["infrastructure"]["connections"]["H.r1"]
    path.write_bytes(encode(data))
    assert main(["validate", str(path)]) == EXIT_INCOMPLETE


def test_validate_and_verify_reject_invalid_documents(
    workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = workdir / "bad.json"
    path.write_bytes(b'{"format": "switchyard.scenario", "format_version": 1}')
    assert main(["validate", str(path)]) == EXIT_INVALID
    assert main(["verify", str(path)]) == EXIT_INVALID
    assert "schema.missing" in capsys.readouterr().err


def test_verify_reports_agreement(workdir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = workdir / "regional.json"
    assert main(["generate", "regional", "-o", str(path)]) == EXIT_OK
    assert main(["verify", str(path)]) == EXIT_OK
    assert capsys.readouterr().out.startswith("agree: FEASIBLE, 0 conflict(s)")


def test_verify_reports_disagreement(
    workdir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import switchyard.cli as cli
    from switchyard.cli import EXIT_DISAGREE

    path = workdir / "scenario.json"
    path.write_bytes(encode(minimal()))

    def wrong(scenario: object) -> dict[str, object]:
        return {"verdict": "CONFLICTED", "conflicts": [], "findings": [], "coverage": []}

    monkeypatch.setattr(cli, "check", wrong)
    assert main(["verify", str(path)]) == EXIT_DISAGREE
    assert "verdict: engine FEASIBLE, reference CONFLICTED" in capsys.readouterr().out
