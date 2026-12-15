"""TypeScript declarations generated from the OpenAPI document.

The generator covers the JSON Schema that the API's models produce: objects,
arrays, unions, enums, constants and string-keyed maps. Output is
deterministic, so a test can check that the committed file is current.
"""

from __future__ import annotations

import json
import re
from typing import Any

HEADER = "// Generated from openapi.json by scripts/gen_api.py. Do not edit.\n"
_METHODS = ("get", "post", "patch", "put", "delete")
_IDENT = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def _name(ref: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", ref.rsplit("/", 1)[-1])


def _key(name: str) -> str:
    return name if _IDENT.match(name) else json.dumps(name)


def _union(parts: list[str]) -> str:
    unique = list(dict.fromkeys(parts))
    return " | ".join(unique) if unique else "never"


def _comment(text: str | None, indent: str) -> str:
    if not text:
        return ""
    lines = text.strip().splitlines()
    if len(lines) == 1:
        return f"{indent}/** {lines[0].strip()} */\n"
    body = "".join(f"{indent} * {line.rstrip()}\n".replace(" * \n", " *\n") for line in lines)
    return f"{indent}/**\n{body}{indent} */\n"


def ts_type(schema: dict[str, Any], indent: str = "") -> str:
    """The TypeScript type of a schema."""
    if "$ref" in schema:
        return _name(schema["$ref"])
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return _union([json.dumps(v) for v in schema["enum"]])
    for combinator in ("anyOf", "oneOf"):
        if combinator in schema:
            return _union([ts_type(s, indent) for s in schema[combinator]])
    kind = schema.get("type")
    if kind in ("integer", "number"):
        return "number"
    if kind == "string":
        return "string"
    if kind == "boolean":
        return "boolean"
    if kind == "null":
        return "null"
    if kind == "array":
        items = schema.get("items")
        return f"{_wrap(ts_type(items, indent))}[]" if items else "unknown[]"
    if kind == "object" or "properties" in schema:
        return _object(schema, indent)
    return "unknown"


def _wrap(text: str) -> str:
    """Parenthesize a union, so that it can be an array element or a union member."""
    depth = 0
    for index, char in enumerate(text):
        if char in "([{<":
            depth += 1
        elif char in ")]}>":
            depth -= 1
        elif depth == 0 and text.startswith(" | ", index):
            return f"({text})"
    return text


def _object(schema: dict[str, Any], indent: str) -> str:
    properties: dict[str, Any] = schema.get("properties", {})
    if properties:
        required = set(schema.get("required", []))
        inner = indent + "  "
        lines = []
        for name, prop in properties.items():
            optional = "" if name in required else "?"
            lines.append(
                _comment(prop.get("description"), inner)
                + f"{inner}{_key(name)}{optional}: {ts_type(prop, inner)};\n"
            )
        return "{\n" + "".join(lines) + indent + "}"
    values = [
        *(schema.get("patternProperties") or {}).values(),
        *(
            [schema["additionalProperties"]]
            if isinstance(schema.get("additionalProperties"), dict)
            else []
        ),
    ]
    if values:
        return f"Record<string, {_union([ts_type(v, indent) for v in values])}>"
    return "Record<string, unknown>"


def _declaration(name: str, schema: dict[str, Any]) -> str:
    text = _comment(schema.get("description"), "")
    body = ts_type(schema)
    if body.startswith("{"):
        return f"{text}export interface {name} {body}\n"
    return f"{text}export type {name} = {body};\n"


def _endpoint(path: str, method: str, operation: dict[str, Any]) -> str:
    parameters = operation.get("parameters", [])
    groups = []
    for where in ("path", "query"):
        params = [p for p in parameters if p["in"] == where]
        if not params:
            groups.append(f"    {where}: Record<string, never>;\n")
            continue
        fields = "".join(
            f"      {_key(p['name'])}{'' if p.get('required') else '?'}: "
            f"{ts_type(p['schema'], '      ')};\n"
            for p in params
        )
        groups.append(f"    {where}: {{\n{fields}    }};\n")
    content = operation.get("requestBody", {}).get("content", {}).get("application/json")
    body = ts_type(content["schema"]) if content else "never"
    success = sorted(code for code in operation["responses"] if code.startswith("2"))
    responses = [
        operation["responses"][code].get("content", {}).get("application/json", {}).get("schema")
        for code in success
    ]
    response = _union([ts_type(r) if r else "unknown" for r in responses])
    status = _union(success) if success else "never"
    return (
        f"  {json.dumps(method.upper() + ' ' + path)}: {{\n"
        + "".join(groups)
        + f"    body: {body};\n"
        + f"    status: {status};\n"
        + f"    response: {response};\n"
        + "  };\n"
    )


def typescript_declarations(openapi: dict[str, Any]) -> str:
    """Declarations for every component schema, and an ``Endpoints`` map."""
    parts = [HEADER]
    for name, schema in sorted(openapi["components"]["schemas"].items()):
        parts.append("\n" + _declaration(_name(name), schema))
    parts.append(
        "\n/** Every endpoint: its parameters, request body, success status and response. */\n"
        "export interface Endpoints {\n"
    )
    for path, item in sorted(openapi["paths"].items()):
        for method in _METHODS:
            if method in item:
                parts.append(_endpoint(path, method, item[method]))
    parts.append("}\n")
    return "".join(parts)


def openapi_text(openapi: dict[str, Any]) -> str:
    """The OpenAPI document as committed: indented JSON with a final newline."""
    return json.dumps(openapi, indent=2, ensure_ascii=False) + "\n"
