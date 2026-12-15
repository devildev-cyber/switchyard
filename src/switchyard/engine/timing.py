"""Proportional timing of intermediate block boundaries (docs/rules.md §4.3)."""

from __future__ import annotations

from collections.abc import Sequence


def proportional_boundaries(departure: int, arrival: int, weights: Sequence[int]) -> list[int]:
    """Boundary times e₀ … eₙ of a leg through sections with minimum times ``weights``.

    eᵢ = d + ⌊cumᵢ · (a − d) / W⌋, so e₀ = d and eₙ = a exactly. Floor division
    is mathematical, so the result is defined for a < d as well.
    """
    if not weights or any(w < 1 for w in weights):
        raise ValueError("weights must be a non-empty sequence of positive integers")
    total = sum(weights)
    span = arrival - departure
    boundaries = [departure]
    cumulative = 0
    for weight in weights:
        cumulative += weight
        boundaries.append(departure + (cumulative * span) // total)
    return boundaries
