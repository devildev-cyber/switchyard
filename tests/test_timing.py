from __future__ import annotations

from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from switchyard.engine.running_time import ceil_div, minimum_traversal_s, travel_time_s
from switchyard.engine.timing import proportional_boundaries
from switchyard.model.schema import Section, StockType
from switchyard.model.timefmt import format_time, parse_time

# --- running time (rules §4.2) --------------------------------------------------------


@pytest.mark.parametrize(
    ("length_m", "speed_kmh", "expected"),
    [
        (1000, 36, 100),  # exactly 10 m/s
        (1001, 36, 101),  # 100.1 s rounds up
        (999, 36, 100),  # 99.9 s rounds up
        (1, 500, 1),  # never below one second
        (4200, 100, 152),  # 151.2 s
    ],
)
def test_travel_time_is_exact_ceiling(length_m: int, speed_kmh: int, expected: int) -> None:
    assert travel_time_s(length_m, speed_kmh) == expected


@given(st.integers(1, 1_000_000), st.integers(1, 500))
def test_travel_time_matches_rational_definition(length_m: int, speed_kmh: int) -> None:
    t = travel_time_s(length_m, speed_kmh)
    # t is the least integer with t · v / 3.6 ≥ length, i.e. 5·v·t ≥ 18·length.
    assert 5 * speed_kmh * t >= 18 * length_m > 5 * speed_kmh * (t - 1)


def test_ceil_div_rejects_non_positive_denominator() -> None:
    with pytest.raises(ValueError, match="positive"):
        ceil_div(1, 0)


_SECTION = Section(
    label="S",
    a="A",
    b="B",
    length_m=3000,
    line_speed_kmh=100,
    directions="both",
    approach_s=30,
    release_s=15,
    reversal_s=60,
)
_STOCK = StockType(
    name="Unit",
    length_m=90,
    max_speed_kmh=80,
    accel_s=30,
    brake_s=20,
    min_reversal_s=180,
    min_turnaround_s=300,
)


def test_minimum_traversal_uses_lowest_speed_and_allowances() -> None:
    base = travel_time_s(3000, 80)  # stock is slower than the line
    assert minimum_traversal_s(_SECTION, _STOCK, starts_from_stop=False, ends_at_stop=False) == base
    assert (
        minimum_traversal_s(_SECTION, _STOCK, starts_from_stop=True, ends_at_stop=True) == base + 50
    )
    restricted = minimum_traversal_s(
        _SECTION,
        _STOCK,
        starts_from_stop=False,
        ends_at_stop=False,
        restriction_speeds_kmh=[60, 40],
        restriction_extra_s=45,
    )
    assert restricted == travel_time_s(3000, 40) + 45


# --- proportional timing (rules §4.3) ---------------------------------------------------


def test_proportional_boundaries_example() -> None:
    # 12 minutes over three equal blocks: four minutes each.
    assert proportional_boundaries(0, 720, [100, 100, 100]) == [0, 240, 480, 720]
    # Floor division: 10 s over weights 1, 2 gives 3 (⌊10/3⌋) then 10.
    assert proportional_boundaries(100, 110, [1, 2]) == [100, 103, 110]


@given(
    st.integers(0, 200_000),
    st.integers(-3_000, 20_000),
    st.lists(st.integers(1, 2_000), min_size=1, max_size=8),
)
def test_proportional_boundaries_properties(departure: int, span: int, weights: list[int]) -> None:
    arrival = departure + span
    b = proportional_boundaries(departure, arrival, weights)
    assert len(b) == len(weights) + 1
    assert b[0] == departure
    assert b[-1] == arrival
    pairs = list(pairwise(b))
    if span >= 0:
        assert all(x <= y for x, y in pairs)
    else:
        assert all(x >= y for x, y in pairs)
    # Shifting the leg shifts every boundary by the same amount.
    assert proportional_boundaries(departure + 86_400, arrival + 86_400, weights) == [
        t + 86_400 for t in b
    ]


@pytest.mark.parametrize("weights", [[], [0], [3, -1]])
def test_proportional_boundaries_rejects_bad_weights(weights: list[int]) -> None:
    with pytest.raises(ValueError, match="positive"):
        proportional_boundaries(0, 10, weights)


# --- time formatting ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "00:00:00"),
        (86_399, "23:59:59"),
        (86_400, "24:00:00"),
        (90_600, "25:10:00"),
        (604_800, "168:00:00"),
    ],
)
def test_time_text_round_trip(seconds: int, text: str) -> None:
    assert format_time(seconds) == text
    assert parse_time(text) == seconds


@pytest.mark.parametrize(
    "bad", ["1:00:00", "10:60:00", "10:00:60", "10:00", "-01:00:00", "1000:00:00", " 10:00:00"]
)
def test_parse_time_rejects(bad: str) -> None:
    with pytest.raises(ValueError, match="timetable time"):
        parse_time(bad)


@pytest.mark.parametrize("bad", [-1, True, 1.5])
def test_format_time_rejects(bad: object) -> None:
    with pytest.raises(ValueError, match="timetable time"):
        format_time(bad)  # type: ignore[arg-type]
