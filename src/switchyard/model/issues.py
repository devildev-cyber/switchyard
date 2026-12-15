"""Structural validation issues and the exception that carries them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


def json_pointer(*parts: str | int) -> str:
    """Build an RFC 6901 JSON Pointer from path segments."""
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


@dataclass(frozen=True, slots=True)
class Issue:
    """A reason why a document is structurally invalid.

    ``pointer`` locates the offending value as a JSON Pointer; ``None`` when the
    location cannot be determined (for example, a JSON syntax error).
    """

    code: str
    pointer: str | None
    message: str

    def sort_key(self) -> tuple[str, str, str]:
        return (self.pointer if self.pointer is not None else "", self.code, self.message)

    def to_json(self) -> dict[str, str | None]:
        return {"code": self.code, "pointer": self.pointer, "message": self.message}


def sorted_issues(issues: Iterable[Issue]) -> tuple[Issue, ...]:
    return tuple(sorted(set(issues), key=Issue.sort_key))


class InvalidDocument(Exception):
    """Raised when a document is rejected. Carries every issue found at the failing layer."""

    def __init__(self, issues: Iterable[Issue]) -> None:
        self.issues = sorted_issues(issues)
        if not self.issues:
            raise ValueError("InvalidDocument requires at least one issue")
        first = self.issues[0]
        where = f" at {first.pointer}" if first.pointer else ""
        more = f" (and {len(self.issues) - 1} more)" if len(self.issues) > 1 else ""
        super().__init__(f"{first.code}{where}: {first.message}{more}")
