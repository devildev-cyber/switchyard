"""Loading and serializing scenario documents.

``parse_document`` runs the four validation layers of docs/rules.md §2 in
order (JSON, format, schema, structure) and stops at the first failing
layer, reporting every issue of that layer.

Ownership: validation works on a private copy of its input, so the caller's
data is never retained or modified. The resulting ``Scenario`` is deeply
immutable. ``document_data`` returns a new plain-JSON structure owned by the
caller.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from pydantic import BaseModel, ValidationError

from switchyard.model.canonical import canonical_bytes, parse_strict, pretty_bytes, sha256_hex
from switchyard.model.frozen import owned_copy
from switchyard.model.issues import InvalidDocument, Issue, json_pointer
from switchyard.model.schema import FORMAT_NAME, FORMAT_VERSION, Scenario
from switchyard.model.structure import check_structure

SUPPORTED_FORMAT_VERSIONS = frozenset({FORMAT_VERSION})


def parse_document(data: bytes) -> Scenario:
    """Parse and fully validate document bytes. Raises InvalidDocument."""
    return validate_data(parse_strict(data))


def validate_data(raw: dict[str, Any]) -> Scenario:
    """Validate already strictly parsed JSON data (format, schema, structure).

    ``raw`` is read but never modified or retained.
    """
    _check_format(raw)
    try:
        scenario = Scenario.model_validate(owned_copy(raw), strict=True)
    except ValidationError as exc:
        raise InvalidDocument(_schema_issues(exc, raw)) from None
    issues = check_structure(scenario)
    if issues:
        raise InvalidDocument(issues)
    return scenario


def parse_model[M: BaseModel](data: bytes, model: type[M], *, multiline: Collection[str] = ()) -> M:
    """Strictly parse bytes into another strict model, such as an edit batch.

    The JSON and schema layers apply exactly as for documents, except that
    the strings at the JSON Pointers in ``multiline`` may contain tabs and
    line breaks. Raises InvalidDocument with JSON Pointers into the parsed
    data.
    """
    return validate_model(parse_strict(data, multiline=multiline), model)


def validate_model[M: BaseModel](raw: dict[str, Any], model: type[M]) -> M:
    """Validate strictly parsed data against a strict model; ``raw`` is not modified."""
    try:
        return model.model_validate(owned_copy(raw), strict=True)
    except ValidationError as exc:
        raise InvalidDocument(_schema_issues(exc, raw)) from None


def document_data(scenario: Scenario) -> dict[str, Any]:
    """The document as new plain JSON data (dicts, lists, str, int, None).

    The result is owned by the caller and shares nothing with ``scenario``.
    """
    return scenario.model_dump(mode="json")


def document_bytes(scenario: Scenario) -> bytes:
    """Canonical bytes of the document."""
    return canonical_bytes(document_data(scenario))


def document_pretty_bytes(scenario: Scenario) -> bytes:
    """Indented, human-readable bytes of the document (same content and hash)."""
    return pretty_bytes(document_data(scenario))


def document_hash(scenario: Scenario) -> str:
    """SHA-256 of the canonical bytes, as lowercase hex."""
    return sha256_hex(document_bytes(scenario))


def _check_format(raw: dict[str, Any]) -> None:
    if raw.get("format") != FORMAT_NAME:
        raise InvalidDocument(
            [Issue("format.unknown", "/format", f"format must be {FORMAT_NAME!r}")]
        )
    version = raw.get("format_version")
    # bool is a subclass of int; an exact type test keeps `true` out.
    if type(version) is not int or version not in SUPPORTED_FORMAT_VERSIONS:
        raise InvalidDocument(
            [
                Issue(
                    "format.unsupported_version",
                    "/format_version",
                    f"supported format versions: {sorted(SUPPORTED_FORMAT_VERSIONS)}",
                )
            ]
        )


def _schema_issues(exc: ValidationError, raw: dict[str, Any]) -> list[Issue]:
    return [
        Issue(f"schema.{error['type']}", _pointer_into(raw, error["loc"]), error["msg"])
        for error in exc.errors(include_url=False)
    ]


def _pointer_into(raw: Any, loc: tuple[int | str, ...]) -> str:
    """Translate a pydantic error location into a JSON Pointer into the input.

    Pydantic locations contain extra segments (union tags, ``[key]`` markers)
    that do not exist in the input; they are skipped by following the actual
    data. A final segment absent from the data (a missing field) is kept.
    """
    parts: list[str | int] = []
    node: Any = raw
    for index, segment in enumerate(loc):
        if _has_child(node, segment):
            parts.append(segment)
            node = node[segment]
        elif index == len(loc) - 1 and isinstance(node, dict) and segment != "[key]":
            parts.append(segment)
    return json_pointer(*parts)


def _has_child(node: Any, segment: int | str) -> bool:
    if isinstance(node, dict):
        return isinstance(segment, str) and segment in node
    if isinstance(node, list):
        return isinstance(segment, int) and 0 <= segment < len(node)
    return False
