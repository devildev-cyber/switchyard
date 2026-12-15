"""Property and metamorphic tests of the engine (docs/rules.md §6, §12)."""

from __future__ import annotations

import copy
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from builders import minimal, shift_train
from mutations import REGIONAL, SMALL, mutated_data
from switchyard.engine import validate
from switchyard.engine.compile import Visit
from switchyard.engine.conflicts import detect_conflicts, pair_gap
from switchyard.engine.result import VisitId
from switchyard.model import InvalidDocument, Scenario, validate_data
from switchyard.model.schema import TIME_MAX_S

INFRA = validate_data(minimal()).infrastructure  # S1: reversal 60; A.T: a zone
SETTINGS = settings(
    deadline=None,
    max_examples=200,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)
ORIENTATIONS = st.sampled_from(["ab", "ba", "invalid", None])


@st.composite
def visits(draw: Any, resource: tuple[str, str] = ("section", "S1"), train: str = "T") -> Visit:
    start = draw(st.integers(0, 120))
    end = start + draw(st.integers(1, 60))
    t_in = draw(st.integers(start, end))
    return Visit(
        resource_kind=resource[0],  # type: ignore[arg-type]
        resource_id=resource[1],
        id=VisitId(train, str(draw(st.integers(0, 50)))),
        t_in=t_in,
        t_out=draw(st.integers(t_in, end)),
        start=start,
        end=end,
        orientation=draw(ORIENTATIONS) if resource[0] == "section" else None,
        chain=draw(st.integers(0, 2)),
    )


def _grid_conflict(p: Visit, q: Visit, gap: int) -> bool:
    """Per-second oracle: each visit blocks every second of [start, end + gap)."""
    return bool(set(range(p.start, p.end + gap)) & set(range(q.start, q.end + gap)))


@SETTINGS
@given(visits(train="P"), visits(train="Q"))
def test_pair_rule_matches_the_per_second_grid(p: Visit, q: Visit) -> None:
    gap = pair_gap(p, q, INFRA)
    expected_gap = 0 if p.orientation in ("ab", "ba") and p.orientation == q.orientation else 60
    assert gap == expected_gap
    found = detect_conflicts([p, q], INFRA)
    assert bool(found) == _grid_conflict(p, q, gap)
    if found:
        (conflict,) = found
        first, second = (p, q) if (p.start, "P") <= (q.start, "Q") else (q, p)
        assert (conflict.first.train, conflict.first.position) == (
            first.id.train,
            first.id.position,
        )
        # The deficit is the smallest delay of the second visit that clears the pair.
        delay = conflict.deficit_s
        assert delay > 0
        moved = [range(second.start + d, second.end + d + gap) for d in (delay - 1, delay)]
        blocked = range(first.start, first.end + gap)
        assert set(moved[0]) & set(blocked)
        assert not set(moved[1]) & set(blocked)


@SETTINGS
@given(
    st.lists(visits(("section", "S1")), max_size=8).flatmap(
        lambda a: st.lists(visits(("zone", "A.T")), max_size=8).map(lambda b: a + b)
    )
)
def test_sweep_equals_all_pairs(raw: list[Visit]) -> None:
    # Give every visit a distinct identity, as compilation does.
    pool = [
        Visit(
            v.resource_kind,
            v.resource_id,
            VisitId(f"T{n}", "1"),
            v.t_in,
            v.t_out,
            v.start,
            v.end,
            v.orientation,
            v.chain,
        )
        for n, v in enumerate(raw)
    ]
    expected = {
        frozenset((p.id, q.id))
        for i, p in enumerate(pool)
        for q in pool[i + 1 :]
        if p.resource_id == q.resource_id and _grid_conflict(p, q, pair_gap(p, q, INFRA))
    }
    found = {
        frozenset(VisitId(s.train, s.position) for s in (c.first, c.second))
        for c in detect_conflicts(pool, INFRA)
    }
    assert found == expected


# --- metamorphic properties ------------------------------------------------------------


def _scenario(data: dict[str, Any]) -> Scenario | None:
    try:
        return validate_data(data)
    except InvalidDocument:
        return None


def _result(data: dict[str, Any]) -> dict[str, Any] | None:
    scenario = _scenario(data)
    return None if scenario is None else validate(scenario).result.to_json()


def _translate(data: dict[str, Any], delta: int) -> dict[str, Any]:
    out = copy.deepcopy(data)
    out["horizon"] = {k: v + delta for k, v in out["horizon"].items()}
    for tid in out["trains"]:
        shift_train(out, tid, delta)
    for d in out["disruptions"].values():
        if "window" in d:
            d["window"] = {k: v + delta for k, v in d["window"].items()}
        else:
            d["not_before"] += delta
    return out


def _max_time(data: dict[str, Any]) -> int:
    times = [data["horizon"]["end"]]
    for train in data["trains"].values():
        times += [
            e[k]
            for e in train["path"]
            if e["kind"] == "call"
            for k in ("arr", "dep")
            if e[k] is not None
        ]
    times += [d["window"]["end"] for d in data["disruptions"].values() if "window" in d]
    return int(max(times))


@SETTINGS
@given(mutated_data(SMALL), st.integers(1, 3 * 86_400))
def test_translation_in_time_translates_the_result(data: dict[str, Any], delta: int) -> None:
    before = _result(data)
    if before is None or _max_time(data) + delta > TIME_MAX_S:
        return
    after = _result(_translate(data, delta))
    assert after is not None
    for conflict in before["conflicts"]:
        for side in ("first_interval", "second_interval"):
            conflict[side] = [t + delta for t in conflict[side]]
    assert after == before


@SETTINGS
@given(mutated_data(SMALL))
def test_insertion_order_and_order_preserving_renaming(data: dict[str, Any]) -> None:
    before = _result(data)
    if before is None:
        return
    reordered = copy.deepcopy(data)
    for collection in (reordered["trains"], reordered["disruptions"], reordered["turnbacks"]):
        items = list(collection.items())[::-1]
        collection.clear()
        collection.update(items)
    infra = reordered["infrastructure"]
    infra["connections"] = dict(list(infra["connections"].items())[::-1])
    assert _result(reordered) == before

    renamed = copy.deepcopy(data)
    renamed["trains"] = {f"x.{tid}": t for tid, t in renamed["trains"].items()}
    for tb in renamed["turnbacks"].values():
        tb["inbound"], tb["outbound"] = f"x.{tb['inbound']}", f"x.{tb['outbound']}"
    for d in renamed["disruptions"].values():
        if d["kind"] == "delay":
            d["train"] = f"x.{d['train']}"
    after = _result(renamed)
    assert after is not None
    for conflict in before["conflicts"]:
        for side in ("first", "second"):
            conflict[side]["train"] = f"x.{conflict[side]['train']}"
        kind, rid, a, b = conflict["key"].split("/")
        conflict["key"] = f"{kind}/{rid}/x.{a}/x.{b}"
    for item in before["findings"] + before["coverage"]:
        item["train"] = f"x.{item['train']}"
    assert after == before


@st.composite
def _with_extra_train(draw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    data = draw(mutated_data(SMALL + REGIONAL[:1], max_mutations=4))
    source = draw(st.sampled_from(sorted(data["trains"])))
    extra = copy.deepcopy(data)
    clone = copy.deepcopy(extra["trains"][source])
    if clone["path"][0]["arr"] is None:
        clone["path"][0]["arr"] = max(0, clone["path"][0]["dep"] - 300)
    if clone["path"][-1]["dep"] is None:
        clone["path"][-1]["dep"] = clone["path"][-1]["arr"] + 300
    extra["trains"]["zz.extra"] = clone
    shift_train(extra, "zz.extra", draw(st.integers(-900, 900)))
    return data, extra


def _involves(key: str, train: str) -> bool:
    _, _, a, b = key.split("/")
    return train in (a.split("#")[0], b.split("#")[0])


@SETTINGS
@given(_with_extra_train())
def test_adding_a_train_keeps_every_result_and_removing_it_restores_them(
    pair: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    data, extra = pair
    before, after = _result(data), _result(extra)
    if before is None or after is None:
        return
    # Adding a train never removes or changes a conflict or a finding ...
    assert all(c in after["conflicts"] for c in before["conflicts"])
    assert all(f in after["findings"] for f in before["findings"])
    # ... and the new ones all involve the added train, so removing it
    # removes exactly its own conflicts.
    added = [c for c in after["conflicts"] if c not in before["conflicts"]]
    assert all(_involves(c["key"], "zz.extra") for c in added)
    assert all(f["train"] == "zz.extra" for f in after["findings"] if f not in before["findings"])


@SETTINGS
@given(
    mutated_data(SMALL),
    st.sampled_from(["sections", "station_tracks", "connections"]),
    st.data(),
)
def test_increasing_a_margin_never_removes_a_conflict(
    data: dict[str, Any], kind: str, draw: Any
) -> None:
    before = _result(data)
    infra = data["infrastructure"]
    if before is None or not infra[kind]:
        return
    rid = draw.draw(st.sampled_from(sorted(infra[kind])))
    fields = ["approach_s", "release_s"] + (["reversal_s"] if kind == "sections" else [])
    field = draw.draw(st.sampled_from(fields))
    infra[kind][rid][field] = min(3600, infra[kind][rid][field] + draw.draw(st.integers(1, 600)))
    after = _result(data)
    assert after is not None
    after_kinds = {c["key"]: c["kind"] for c in after["conflicts"]}
    for conflict in before["conflicts"]:
        assert after_kinds.get(conflict["key"]) == conflict["kind"]
