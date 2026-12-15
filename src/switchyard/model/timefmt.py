"""Timetable time formatting.

Times are integer seconds since the scenario epoch and may exceed one day.
The textual form continues hours past 24 (``25:10:00``) and never wraps.
"""

from __future__ import annotations

import re

_TIME_RE = re.compile(r"^(\d{2,3}):([0-5]\d):([0-5]\d)$")


def format_time(seconds: int) -> str:
    """Format as ``HH:MM:SS``; hours continue past 24."""
    if type(seconds) is not int or seconds < 0:
        raise ValueError(f"not a timetable time: {seconds!r}")
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def parse_time(text: str) -> int:
    """Parse ``HH:MM:SS`` (two or three hour digits) into seconds."""
    match = _TIME_RE.match(text)
    if match is None:
        raise ValueError(f"not a timetable time: {text!r}")
    hours, minutes, secs = (int(g) for g in match.groups())
    return hours * 3600 + minutes * 60 + secs
