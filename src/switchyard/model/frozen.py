"""Immutable containers for validated documents.

A validated ``Scenario`` is deeply immutable: its models are frozen, its
sequences are tuples and its mappings are ``FrozenDict`` instances. Code that
holds a scenario can therefore share it, cache derived data keyed by its hash
and hand it to other components without defensive copies.

``owned_copy`` is the copy boundary on the way in: validation works on a fresh
copy of the caller's data, so the caller's objects are never retained or
modified.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, NoReturn, Self


class FrozenDict[K, V](dict[K, V]):
    """A ``dict`` that refuses every mutation after construction.

    It stays a ``dict`` subclass so that serialization, equality and pydantic
    dumping behave exactly as for a plain dictionary.
    """

    __slots__ = ()

    def _immutable(self, *_args: object, **_kwargs: object) -> NoReturn:
        raise TypeError(f"{type(self).__name__} is immutable")

    __setitem__ = _immutable
    __delitem__ = _immutable
    __ior__ = _immutable
    clear = _immutable
    pop = _immutable
    popitem = _immutable
    setdefault = _immutable
    update = _immutable

    def __reduce__(self) -> tuple[type[Self], tuple[dict[K, V]]]:
        return (type(self), (dict(self),))

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, _memo: dict[int, Any]) -> Self:
        # Values are themselves immutable (frozen models, tuples, scalars).
        return self

    def __repr__(self) -> str:
        return f"FrozenDict({dict.__repr__(self)})"


def freeze_mapping[K, V](value: Mapping[K, V] | Iterable[tuple[K, V]]) -> FrozenDict[K, V]:
    """Validator hook: the validated mapping as a ``FrozenDict``."""
    if isinstance(value, FrozenDict):
        return value
    return FrozenDict(value)


def owned_copy(value: Any) -> Any:
    """A deep copy of JSON-like data with every list turned into a tuple.

    Dictionaries are copied as plain dictionaries and scalars are shared (they
    are immutable). The result shares no mutable object with ``value``.
    """
    if isinstance(value, dict):
        return {key: owned_copy(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return tuple(owned_copy(item) for item in value)
    return value
