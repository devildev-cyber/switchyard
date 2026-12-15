"""The built workbench loads nothing from outside the local server (docs/architecture.md §10)."""

from __future__ import annotations

import re

import pytest

from switchyard.api.server import frontend_dir

DIST = frontend_dir()
pytestmark = pytest.mark.skipif(
    not (DIST / "index.html").is_file(), reason="the workbench is not built (npm run build)"
)

# A reference that a browser would follow: attributes, CSS url() and @import.
_REFERENCE = re.compile(
    r"""(?:src|href|action|poster)\s*=\s*["']?\s*(?P<a>[^"'\s>]+)"""
    r"""|url\(\s*["']?(?P<b>[^"')]+)"""
    r"""|@import\s+["'](?P<c>[^"']+)""",
    re.IGNORECASE,
)


def _references(text: str) -> list[str]:
    return [m.group("a") or m.group("b") or m.group("c") for m in _REFERENCE.finditer(text)]


def test_the_page_and_styles_reference_only_local_files() -> None:
    files = [DIST / "index.html", *sorted((DIST / "assets").glob("*.css"))]
    assert len(files) > 1
    for path in files:
        for ref in _references(path.read_text(encoding="utf-8")):
            assert not re.match(r"^(?:[a-z][a-z0-9+.-]*:)?//", ref, re.IGNORECASE), (path.name, ref)
            assert not ref.lower().startswith(("http:", "https:")), (path.name, ref)


def test_scripts_open_no_connections_of_their_own() -> None:
    scripts = sorted((DIST / "assets").glob("*.js"))
    assert scripts
    for path in scripts:
        text = path.read_text(encoding="utf-8")
        assert "WebSocket(" not in text
        assert "EventSource(" not in text
        assert not re.search(r"""fetch\(\s*["'`]https?:""", text), path.name
