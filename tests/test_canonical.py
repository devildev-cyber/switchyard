from __future__ import annotations

import json
import unicodedata
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from corpus import JSON_REJECTIONS, STRING_REJECTIONS
from switchyard.model.canonical import (
    MAX_DOCUMENT_BYTES,
    MAX_SAFE_INTEGER,
    canonical_bytes,
    parse_strict,
    pretty_bytes,
)
from switchyard.model.issues import InvalidDocument


def _codes(data: bytes) -> list[tuple[str, str | None]]:
    with pytest.raises(InvalidDocument) as info:
        parse_strict(data)
    return [(i.code, i.pointer) for i in info.value.issues]


# --- canonical form -----------------------------------------------------------


def test_canonical_golden_bytes() -> None:
    value = {"b": 1, "a": [1, "é", None], "c": {"z": -0, "y": 'q"\\'}}
    assert canonical_bytes(value) == b'{"a":[1,"\xc3\xa9",null],"b":1,"c":{"y":"q\\"\\\\","z":0}}'


def test_canonical_has_no_trailing_newline_and_pretty_has_one() -> None:
    assert not canonical_bytes({"a": 1}).endswith(b"\n")
    assert pretty_bytes({"a": 1}) == b'{\n  "a": 1\n}\n'


def _jcs(value: Any) -> str:
    """Independent RFC 8785 serializer for the integer-only JSON subset.

    Keys are ordered by UTF-16 code units and strings escaped as ECMAScript's
    JSON.stringify does.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        out = ['"']
        short = {
            '"': '\\"',
            "\\": "\\\\",
            "\b": "\\b",
            "\f": "\\f",
            "\n": "\\n",
            "\r": "\\r",
            "\t": "\\t",
        }
        for ch in value:
            if ch in short:
                out.append(short[ch])
            elif ord(ch) < 0x20:
                out.append(f"\\u{ord(ch):04x}")
            else:
                out.append(ch)
        out.append('"')
        return "".join(out)
    if isinstance(value, list):
        return "[" + ",".join(_jcs(v) for v in value) + "]"
    assert isinstance(value, dict)
    keys = sorted(value, key=lambda k: k.encode("utf-16-be"))
    return "{" + ",".join(f"{_jcs(k)}:{_jcs(value[k])}" for k in keys) + "}"


_text = st.text(st.characters(exclude_categories=["Cs", "Cc"]), max_size=8)
# Document keys are ASCII; BMP keys cover more than the format allows.
_keys = st.text(st.characters(exclude_categories=["Cs", "Cc"], max_codepoint=0xFFFF), max_size=6)
_json = st.recursive(
    st.none() | st.integers(-MAX_SAFE_INTEGER, MAX_SAFE_INTEGER) | _text,
    lambda children: st.lists(children, max_size=4) | st.dictionaries(_keys, children, max_size=4),
    max_leaves=20,
)


@given(_json)
def test_canonical_form_matches_independent_jcs_serializer(value: Any) -> None:
    assert canonical_bytes(value) == _jcs(value).encode("utf-8")


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


# The strict parser accepts only NFC strings, so documents are generated in NFC.
_nfc_json = st.recursive(
    st.none() | st.integers(-MAX_SAFE_INTEGER, MAX_SAFE_INTEGER) | _text.map(_nfc),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(_keys.map(_nfc), children, max_size=4)
    ),
    max_leaves=20,
)


@given(st.dictionaries(_keys.map(_nfc), _nfc_json, max_size=5))
def test_strict_parse_inverts_canonical_and_pretty_forms(value: dict[str, Any]) -> None:
    assert parse_strict(canonical_bytes(value)) == value
    assert canonical_bytes(parse_strict(pretty_bytes(value))) == canonical_bytes(value)


# --- strict parser rejections -----------------------------------------------------


@pytest.mark.parametrize(("data", "code"), JSON_REJECTIONS)
def test_strict_parser_rejects(data: bytes, code: str) -> None:
    assert _codes(data)[0][0] == code


def test_integer_bounds_are_inclusive() -> None:
    assert parse_strict(b'{"a": 9007199254740991, "b": -9007199254740991}') == {
        "a": MAX_SAFE_INTEGER,
        "b": -MAX_SAFE_INTEGER,
    }


def test_document_size_limit() -> None:
    assert _codes(b" " * (MAX_DOCUMENT_BYTES + 1)) == [("json.too_large", None)]


@pytest.mark.parametrize(("data", "code", "pointer"), STRING_REJECTIONS)
def test_string_rules_report_pointer(data: bytes, code: str, pointer: str) -> None:
    assert (code, pointer) in _codes(data)


def test_nfc_strings_and_non_ascii_are_accepted() -> None:
    assert parse_strict('{"name": "Zürich ✓ 🚆"}'.encode()) == {"name": "Zürich ✓ 🚆"}


def test_raw_control_character_is_a_syntax_error() -> None:
    assert _codes(b'{"a": "x\ny"}')[0][0] == "json.syntax"


@given(st.binary(max_size=200))
def test_arbitrary_bytes_never_escape_as_other_errors(data: bytes) -> None:
    try:
        result = parse_strict(data)
    except InvalidDocument:
        return
    assert isinstance(result, dict)
    json.dumps(result)
