"""SplitMix64: a small pseudo-random generator with a fixed, documented algorithm.

Used instead of ``random`` so that generated scenarios depend only on this
code, never on the interpreter's library implementation.
"""

from __future__ import annotations

_MASK = (1 << 64) - 1


class SplitMix64:
    def __init__(self, seed: int) -> None:
        self._state = seed & _MASK

    def next_u64(self) -> int:
        self._state = (self._state + 0x9E3779B97F4A7C15) & _MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
        return z ^ (z >> 31)

    def randint(self, low: int, high: int) -> int:
        """Uniform integer in [low, high], by rejection sampling."""
        if high < low:
            raise ValueError("empty range")
        span = high - low + 1
        limit = ((1 << 64) // span) * span
        while True:
            value = self.next_u64()
            if value < limit:
                return low + value % span
