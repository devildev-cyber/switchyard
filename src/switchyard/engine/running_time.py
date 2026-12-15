"""Minimum running times of section traversals (docs/rules.md §4.2)."""

from __future__ import annotations

from collections.abc import Iterable

from switchyard.model.schema import Section, StockType


def ceil_div(numerator: int, denominator: int) -> int:
    """Exact ceiling division for integers with a positive denominator."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return -(-numerator // denominator)


def travel_time_s(length_m: int, speed_kmh: int) -> int:
    """⌈length_m / (speed_kmh / 3.6)⌉, computed as ⌈length_m · 18 / (5 · speed_kmh)⌉."""
    if length_m < 1 or speed_kmh < 1:
        raise ValueError("length and speed must be positive")
    return ceil_div(length_m * 18, 5 * speed_kmh)


def minimum_traversal_s(
    section: Section,
    stock: StockType,
    *,
    starts_from_stop: bool,
    ends_at_stop: bool,
    restriction_speeds_kmh: Iterable[int] = (),
    restriction_extra_s: int = 0,
) -> int:
    """Minimum running time ``w`` of one section on one leg.

    ``starts_from_stop`` is true for the first section of a leg that begins at
    a stop; ``ends_at_stop`` for the last section of a leg that ends at a stop.
    """
    speed = min(section.line_speed_kmh, stock.max_speed_kmh, *restriction_speeds_kmh)
    time = travel_time_s(section.length_m, speed)
    if starts_from_stop:
        time += stock.accel_s
    if ends_at_stop:
        time += stock.brake_s
    return time + restriction_extra_s
