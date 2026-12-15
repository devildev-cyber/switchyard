"""Write the OpenAPI document and the TypeScript types generated from it.

    uv run python scripts/gen_api.py

A test fails when the committed files differ from what this script writes.
"""

from __future__ import annotations

from pathlib import Path

from switchyard.api.app import openapi_document
from switchyard.api.typescript import openapi_text, typescript_declarations

TARGET = Path(__file__).resolve().parent.parent / "frontend" / "src" / "api"


def main() -> None:
    document = openapi_document()
    for name, text in (
        ("openapi.json", openapi_text(document)),
        ("types.ts", typescript_declarations(document)),
    ):
        path = TARGET / name
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
