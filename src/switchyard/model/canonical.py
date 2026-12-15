"""Strict JSON parsing and canonical serialization.

The strict parser works on the original bytes so that duplicate keys,
non-integer numbers and non-finite constants are rejected before any
other component sees the data. Canonical serialization produces the
byte form used for hashing, storage and exchange.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Collection, Iterator
from typing import Any

from switchyard.model.issues import InvalidDocument, Issue, json_pointer

MAX_DOCUMENT_BYTES = 32 * 1024 * 1024
MAX_SAFE_INTEGER = 2**53 - 1
_UTF8_BOM = b"\xef\xbb\xbf"
_LINE_CONTROLS = frozenset("\t\n\r")


class _Rejected(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _reject_float(literal: str) -> float:
    raise _Rejected("json.float", f"non-integer number {literal}")


def _reject_constant(literal: str) -> float:
    raise _Rejected("json.non_finite", f"non-finite number {literal}")


def _parse_int(literal: str) -> int:
    try:
        value = int(literal)
    except ValueError:  # exceeds the interpreter's digit limit
        raise _Rejected("json.integer_range", "integer has too many digits") from None
    if abs(value) > MAX_SAFE_INTEGER:
        raise _Rejected("json.integer_range", f"integer {literal} exceeds ±(2^53 - 1)")
    return value


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _Rejected("json.duplicate_key", f"duplicate key {key!r}")
        result[key] = value
    return result


def _string_issue(text: str, pointer: str, what: str, lines: bool = False) -> Issue | None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return Issue("json.string_surrogate", pointer, f"{what} contains an unpaired surrogate")
    if any(
        unicodedata.category(ch) == "Cc" and not (lines and ch in _LINE_CONTROLS) for ch in text
    ):
        return Issue("json.string_control", pointer, f"{what} contains a control character")
    if not unicodedata.is_normalized("NFC", text):
        return Issue("json.string_not_nfc", pointer, f"{what} is not in Unicode NFC")
    return None


def _string_issues(value: Any, pointer: str, multiline: Collection[str] = ()) -> Iterator[Issue]:
    stack: list[tuple[Any, str]] = [(value, pointer)]
    while stack:
        node, here = stack.pop()
        if isinstance(node, str):
            issue = _string_issue(node, here, "string", here in multiline)
            if issue is not None:
                yield issue
        elif isinstance(node, dict):
            for key, child in node.items():
                child_pointer = here + json_pointer(key)
                issue = _string_issue(key, child_pointer, "key")
                if issue is not None:
                    yield issue
                stack.append((child, child_pointer))
        elif isinstance(node, list):
            stack.extend((child, here + json_pointer(i)) for i, child in enumerate(node))


def parse_strict(data: bytes, *, multiline: Collection[str] = ()) -> dict[str, Any]:
    """Parse document bytes under the rules of docs/rules.md §2.1.

    ``multiline`` lists the JSON Pointers of string values that may also
    contain tabs and line breaks, such as embedded CSV text. Scenario
    documents have none. Returns the top-level JSON object. Raises
    InvalidDocument otherwise.
    """
    if len(data) > MAX_DOCUMENT_BYTES:
        raise InvalidDocument(
            [Issue("json.too_large", None, f"document exceeds {MAX_DOCUMENT_BYTES} bytes")]
        )
    if data.startswith(_UTF8_BOM):
        raise InvalidDocument([Issue("json.encoding", None, "document starts with bytes EF BB BF")])
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidDocument(
            [Issue("json.encoding", None, f"invalid UTF-8 at byte {exc.start}")]
        ) from None
    try:
        value = json.loads(
            text,
            object_pairs_hook=_object,
            parse_float=_reject_float,
            parse_int=_parse_int,
            parse_constant=_reject_constant,
        )
    except _Rejected as exc:
        raise InvalidDocument([Issue(exc.code, None, exc.message)]) from None
    except json.JSONDecodeError as exc:
        raise InvalidDocument(
            [Issue("json.syntax", None, f"{exc.msg} at line {exc.lineno} column {exc.colno}")]
        ) from None
    except RecursionError:
        raise InvalidDocument([Issue("json.too_deep", None, "nesting is too deep")]) from None
    if not isinstance(value, dict):
        raise InvalidDocument([Issue("json.syntax", "", "top-level value must be an object")])
    issues = list(_string_issues(value, "", multiline))
    if issues:
        raise InvalidDocument(issues)
    return value


def canonical_bytes(value: Any) -> bytes:
    """Serialize plain JSON data (dicts, lists, str, int, None) canonically.

    Compact separators, keys sorted, non-ASCII characters emitted as UTF-8,
    no trailing newline.
    """
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def pretty_bytes(value: Any) -> bytes:
    """Serialize for people: sorted keys, two-space indentation, trailing newline."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    return (text + "\n").encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
