"""The synthetic regional network: validity, determinism and modelled relationships."""

from __future__ import annotations

from functools import cache
from itertools import pairwise

import pytest

from switchyard.engine.running_time import minimum_traversal_s
from switchyard.model import Scenario, document_bytes, document_hash, parse_document
from switchyard.model.schema import DAY_S, CallElement, SectionElement
from switchyard.synth import generate_regional
from switchyard.synth.prng import SplitMix64

# Pinned so that any change to generated content is deliberate. Update the
# value only together with a change to the generator.
SEED_1_HASH = "2332b58d93b560fc513625369c6ad332b11e0a55cf2136dca1adee56586bc503"


@cache
def _regional(seed: int) -> Scenario:
    return generate_regional(seed)


# --- PRNG ---------------------------------------------------------------------------------


def test_splitmix64_reference_sequence() -> None:
    rng = SplitMix64(0)
    assert [rng.next_u64() for _ in range(3)] == [
        0xE220A8397B1DCDAF,
        0x6E789E6AA1B965F4,
        0x06C45D188009454F,
    ]


def test_randint_is_bounded_and_deterministic() -> None:
    a, b = SplitMix64(9), SplitMix64(9)
    values = [a.randint(-3, 3) for _ in range(500)]
    assert values == [b.randint(-3, 3) for _ in range(500)]
    assert set(values) == set(range(-3, 4))
    with pytest.raises(ValueError, match="empty"):
        a.randint(1, 0)


# --- validity and determinism ---------------------------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2, 7, 42, 2**63])
def test_generated_scenario_survives_strict_round_trip(seed: int) -> None:
    scenario = _regional(seed)
    raw = document_bytes(scenario)
    assert parse_document(raw) == scenario


def test_generation_is_deterministic_and_seed_dependent() -> None:
    assert document_hash(generate_regional(1)) == document_hash(_regional(1))
    assert len({document_hash(_regional(s)) for s in (1, 2, 7)}) == 3


def test_seed_1_content_is_pinned() -> None:
    assert document_hash(_regional(1)) == SEED_1_HASH


# --- modelled railway relationships ------------------------------------------------------------


def test_network_contains_required_infrastructure() -> None:
    infra = _regional(1).infrastructure
    kinds = {loc.kind for loc in infra.locations.values()}
    assert {"station", "loop", "junction", "block_post"} <= kinds
    single = [s for s in infra.sections.values() if s.directions == "both"]
    double = [s for s in infra.sections.values() if s.directions in ("ab", "ba")]
    assert len(single) == 3
    assert len(double) == 10
    terminus_platforms = [
        t for t in infra.station_tracks.values() if t.location == "KGB" and t.platform
    ]
    assert len(terminus_platforms) == 4


def test_flat_junction_diamond_separates_conflicting_routes() -> None:
    connections = _regional(1).infrastructure.connections
    claims = {
        frozenset(e.id for e in c.ends): set(c.zones)
        for c in connections.values()
        if c.location == "HWJ"
    }
    main_east = claims[frozenset({"MLB-HWJ.E", "HWJ-KST.E"})]
    branch_west = claims[frozenset({"HWJ-CDW", "MLB-HWJ.W"})]
    main_west = claims[frozenset({"HWJ-KST.W", "MLB-HWJ.W"})]
    branch_east = claims[frozenset({"MLB-HWJ.E", "HWJ-CDW"})]
    assert main_east & branch_west == {"HWJ.DM"}
    assert not main_west & branch_east  # parallel moves


def test_services_cross_midnight() -> None:
    trains = _regional(1).trains.values()
    times = [(c.arr, c.dep) for t in trains for _, c in t.calls()]
    assert any(t is not None and t >= DAY_S for pair in times for t in pair)
    running_over_midnight = [
        t
        for t in trains
        if (dep := t.calls()[0][1].dep) is not None
        and dep < DAY_S
        and (arr := t.calls()[-1][1].arr) is not None
        and arr > DAY_S
    ]
    assert running_over_midnight


def test_turnbacks_keep_track_and_stock() -> None:
    scenario = _regional(1)
    assert scenario.turnbacks
    for turnback in scenario.turnbacks.values():
        inbound = scenario.trains[turnback.inbound]
        outbound = scenario.trains[turnback.outbound]
        assert inbound.stock == outbound.stock
        last, first = inbound.calls()[-1][1], outbound.calls()[0][1]
        assert last.track == first.track
        stock = scenario.stock_types[inbound.stock]
        assert last.arr is not None
        assert first.dep is not None
        assert first.dep - last.arr >= max(stock.min_turnaround_s, stock.min_reversal_s)


def test_scheduled_running_times_respect_minimums() -> None:
    scenario = _regional(1)
    sections = scenario.infrastructure.sections
    for tid, train in scenario.trains.items():
        stock = scenario.stock_types[train.stock]
        calls = train.calls()
        for (i, start), (j, end) in pairwise(calls):
            leg = [e for e in train.path[i + 1 : j] if isinstance(e, SectionElement)]
            minimum = sum(
                minimum_traversal_s(
                    sections[e.section],
                    stock,
                    starts_from_stop=start.activity != "pass" and n == 0,
                    ends_at_stop=end.activity != "pass" and n == len(leg) - 1,
                )
                for n, e in enumerate(leg)
            )
            assert start.dep is not None
            assert end.arr is not None
            assert end.arr - start.dep >= minimum, (tid, start.id)


def test_stops_fit_tracks_and_platforms() -> None:
    scenario = _regional(1)
    tracks = scenario.infrastructure.station_tracks
    for train in scenario.trains.values():
        length = scenario.stock_types[train.stock].length_m
        for element in train.path:
            if not isinstance(element, CallElement) or element.activity == "pass":
                continue
            track = tracks[element.track]
            assert length <= track.usable_length_m
            if element.activity == "passenger":
                assert track.platform is not None
                assert length <= track.platform.length_m


def test_freight_passes_fenwick_where_it_does_not_fit() -> None:
    scenario = _regional(1)
    freight = [t for t in scenario.trains.values() if t.category == "freight"]
    assert len(freight) == 4
    for train in freight:
        fenwick = [c for _, c in train.calls() if c.track.startswith("FNW.")]
        assert fenwick
        assert all(c.activity == "pass" for c in fenwick)
    fenwick_track = scenario.infrastructure.station_tracks["FNW.1"]
    assert scenario.stock_types["FRT"].length_m > fenwick_track.usable_length_m


def test_generation_is_independent_of_hash_randomization() -> None:
    import os
    import subprocess
    import sys

    program = (
        "from switchyard.synth import generate_regional;"
        "from switchyard.model import document_hash;"
        "print(document_hash(generate_regional(1)))"
    )
    digests = {
        subprocess.run(
            [sys.executable, "-c", program],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for seed in ("0", "4242")
    }
    assert digests == {SEED_1_HASH}
