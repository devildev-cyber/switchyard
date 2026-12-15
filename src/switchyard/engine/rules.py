"""Per-train rules and validation coverage (docs/rules.md §7–§10)."""

from __future__ import annotations

from switchyard.engine.compile import (
    Compiled,
    CompiledTrain,
    Visit,
    section_orientation,
    stop_reverses,
)
from switchyard.engine.result import CoverageItem, Finding, element_position, passage_position
from switchyard.model.schema import CallElement, Closure, Delay, Scenario


def evaluate_trains(compiled: Compiled) -> tuple[list[Finding], list[CoverageItem]]:
    findings: list[Finding] = []
    coverage: list[CoverageItem] = []
    for train in compiled.trains.values():
        _path_rules(compiled.scenario, train, findings, coverage)
        _call_rules(compiled.scenario, train, findings)
        _timing_rules(train, findings)
    _turnback_rules(compiled, findings)
    _closures(compiled.scenario, compiled.visits, findings)
    _delays(compiled.scenario, findings)
    return findings, coverage


def _path_rules(
    scenario: Scenario,
    train: CompiledTrain,
    findings: list[Finding],
    coverage: list[CoverageItem],
) -> None:
    """PATH_DISCONNECTED, INVALID_SECTION_TRAVERSAL, DIRECTION_NOT_PERMITTED, coverage."""
    infra = scenario.infrastructure
    for i, passage in enumerate(train.passages):
        if passage is None:
            findings.append(Finding("PATH_DISCONNECTED", train.id, passage_position(i)))
            coverage.append(CoverageItem("UNCHECKED_CONNECTION", train.id, passage_position(i)))
    for element in train.elements:
        position = element_position(element.index)
        if element.kind == "section":
            orientation = section_orientation(element.entry, element.exit)
            if orientation is None:
                coverage.append(CoverageItem("UNCHECKED_DIRECTION", train.id, position))
            elif orientation == "invalid":
                findings.append(Finding("INVALID_SECTION_TRAVERSAL", train.id, position))
            elif infra.sections[element.ref].directions not in (orientation, "both"):
                findings.append(Finding("DIRECTION_NOT_PERMITTED", train.id, position))
        else:
            allowed = infra.station_tracks[element.ref].directions
            movements = []
            if element.entry is not None:
                movements.append("ab" if element.entry == "a" else "ba")
            if element.exit is not None:
                movements.append("ab" if element.exit == "b" else "ba")
            if any(allowed not in (m, "both") for m in movements):
                findings.append(Finding("DIRECTION_NOT_PERMITTED", train.id, position))


def _call_rules(scenario: Scenario, train: CompiledTrain, findings: list[Finding]) -> None:
    """Length, platform, horizon, dwell, reversal and call intervals."""
    infra = scenario.infrastructure
    horizon = scenario.horizon
    path = scenario.trains[train.id].path
    last = len(path) - 1
    for element in train.elements:
        call = path[element.index]
        if not isinstance(call, CallElement):
            continue
        position = element_position(element.index)
        track = infra.station_tracks[call.track]
        length = train.stock.length_m
        if call.activity != "pass":
            if length > track.usable_length_m:
                findings.append(
                    Finding(
                        "TRAIN_TOO_LONG",
                        train.id,
                        position,
                        deficit=length - track.usable_length_m,
                        unit="m",
                    )
                )
            dwell = element.t_out - element.t_in
            if dwell < call.min_dwell_s:
                findings.append(
                    Finding(
                        "MIN_DWELL",
                        train.id,
                        position,
                        deficit=call.min_dwell_s - dwell,
                        unit="s",
                    )
                )
        if call.activity == "passenger":
            if track.platform is None:
                findings.append(Finding("PLATFORM_REQUIRED", train.id, position))
            elif length > track.platform.length_m:
                findings.append(
                    Finding(
                        "PLATFORM_TOO_SHORT",
                        train.id,
                        position,
                        deficit=length - track.platform.length_m,
                        unit="m",
                    )
                )
        for event, value in (("arr", call.arr), ("dep", call.dep)):
            if value is not None and not horizon.start <= value < horizon.end:
                findings.append(
                    Finding("OUTSIDE_HORIZON", train.id, position, event=event)  # type: ignore[arg-type]
                )
        is_turnback_endpoint = (element.index == 0 and train.outbound_turnback is not None) or (
            element.index == last and train.inbound_turnback is not None
        )
        if not is_turnback_endpoint and element.t_out < element.t_in:
            findings.append(
                Finding(
                    "INVALID_INTERVAL",
                    train.id,
                    position,
                    deficit=element.t_in - element.t_out,
                    unit="s",
                )
            )
        if 0 < element.index < last and call.activity == "pass":
            if element.entry is not None and element.entry == element.exit:
                findings.append(Finding("PASS_REVERSAL", train.id, position))
        elif 0 < element.index < last and stop_reverses(element.entry, element.exit):
            dwell = element.t_out - element.t_in
            if dwell < train.stock.min_reversal_s:
                findings.append(
                    Finding(
                        "MIN_REVERSAL",
                        train.id,
                        position,
                        deficit=train.stock.min_reversal_s - dwell,
                        unit="s",
                    )
                )


def _timing_rules(train: CompiledTrain, findings: list[Finding]) -> None:
    """MIN_RUNNING_TIME per leg and INVALID_INTERVAL per section."""
    for leg in train.legs:
        run = leg.arrival - leg.departure
        if run < leg.minimum_s:
            findings.append(
                Finding(
                    "MIN_RUNNING_TIME",
                    train.id,
                    element_position(leg.dep_index),
                    deficit=leg.minimum_s - run,
                    unit="s",
                )
            )
    for element in train.elements:
        if element.kind == "section" and element.t_out <= element.t_in:
            findings.append(
                Finding(
                    "INVALID_INTERVAL",
                    train.id,
                    element_position(element.index),
                    deficit=element.t_in - element.t_out + 1,
                    unit="s",
                )
            )


def _turnback_rules(compiled: Compiled, findings: list[Finding]) -> None:
    """§7.3: track match, turnaround and the turnback interval."""
    for tb_id, turnback in compiled.scenario.turnbacks.items():
        inbound = compiled.trains[turnback.inbound]
        outbound = compiled.trains[turnback.outbound]
        last, first = inbound.elements[-1], outbound.elements[0]
        position = element_position(last.index)
        arrival, departure = last.t_in, first.t_out
        same_track = last.ref == first.ref
        if not same_track:
            findings.append(Finding("TURNBACK_TRACK_MISMATCH", inbound.id, position, ref=tb_id))
        reverses = (
            not same_track or last.entry is None or first.exit is None or last.entry == first.exit
        )
        stock = inbound.stock
        required = (
            max(stock.min_turnaround_s, stock.min_reversal_s)
            if reverses
            else stock.min_turnaround_s
        )
        if departure - arrival < required:
            findings.append(
                Finding(
                    "MIN_TURNAROUND",
                    inbound.id,
                    position,
                    ref=tb_id,
                    deficit=required - (departure - arrival),
                    unit="s",
                )
            )
        if departure < arrival:
            findings.append(
                Finding(
                    "INVALID_INTERVAL",
                    inbound.id,
                    position,
                    ref=tb_id,
                    deficit=arrival - departure,
                    unit="s",
                )
            )


def _closures(scenario: Scenario, visits: tuple[Visit, ...], findings: list[Finding]) -> None:
    """§8.1: every visit whose blocking interval meets a closure window."""
    closures = [(cid, d) for cid, d in scenario.disruptions.items() if isinstance(d, Closure)]
    if not closures:
        return
    by_resource: dict[tuple[str, str], list[tuple[str, Closure]]] = {}
    for cid, closure in closures:
        key = (closure.resource.kind, closure.resource.id)
        by_resource.setdefault(key, []).append((cid, closure))
    for visit in visits:
        for cid, closure in by_resource.get((visit.resource_kind, visit.resource_id), ()):
            if visit.start < closure.window.end and closure.window.start < visit.end:
                findings.append(
                    Finding("CLOSED_RESOURCE", visit.id.train, visit.id.position, ref=cid)
                )


def _delays(scenario: Scenario, findings: list[Finding]) -> None:
    """§8.3: BEFORE_RELEASE against the stored event time."""
    for did, delay in scenario.disruptions.items():
        if not isinstance(delay, Delay):
            continue
        for i, call in scenario.trains[delay.train].calls():
            if call.id != delay.call:
                continue
            value = call.arr if delay.event == "arr" else call.dep
            assert value is not None, "guaranteed by structure.delay_event"
            if value < delay.not_before:
                findings.append(
                    Finding(
                        "BEFORE_RELEASE",
                        delay.train,
                        element_position(i),
                        event=delay.event,
                        ref=did,
                        deficit=delay.not_before - value,
                        unit="s",
                    )
                )
