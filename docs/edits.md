# Editing and comparison

A scenario is changed only through **edit batches**: lists of typed domain
operations that are applied together or not at all. This document defines the
batch format, the operations, how a batch is rejected, the editing
alternatives Switchyard suggests, and how two scenarios are compared.

The same code applies a batch everywhere: the `switchyard apply` command, the
store, edit previews and commits through the API. A retimed timetable CSV can
be turned into a batch of `set_times` operations
([exchange.md §2](exchange.md#2-retime-import)).

---

## 1. Batch format

```json
{
  "label": "Hold 2E03 for the late 2K02",
  "operations": [
    {"op": "shift", "train": "2E03-0600", "from_call": "MLB", "from_event": "dep", "delta_s": 120}
  ]
}
```

- `label`: 1–200 characters, shown in the history.
- `operations`: 1–10 000 operations, applied in order.

A batch for a stored scenario also carries `base_rev`, the revision it was
prepared against (see [architecture.md §5.3](architecture.md#53-edits-atomicity-and-concurrency)):

```json
{"base_rev": 7, "label": "…", "operations": […]}
```

Batches are parsed exactly like documents
([rules.md §2.1–§2.3](rules.md#21-json-layer)): strict JSON, every field
required, no unknown fields, no coercion.

---

## 2. Operations

Calls are addressed by `(train, call id)`, never by path position.

| `op` | Fields | Effect |
|---|---|---|
| `set_times` | `train`, `call`, `arr`, `dep` | Sets the call's stored arrival and departure exactly. `null` is allowed where [rules.md §2.5](rules.md#25-call-time-presence-structurecall_times) allows it. |
| `shift` | `train`, `from_call`, `from_event` (`arr` or `dep`), `delta_s` (±86 400) | Adds `delta_s` to the named event and to every later stored event of the train. With `from_event: "dep"`, the call's arrival stays where it is, so its dwell changes. Elided turnback events stay `null`. |
| `set_track` | `train`, `call`, `track` | Moves the call to another station track. |
| `set_activity` | `train`, `call`, `activity`, `min_dwell_s` | Sets the activity and minimum dwell. A `pass` needs `arr == dep` and a minimum dwell of 0, so combine this with `set_times` in one batch. |
| `replace_segment` | `train`, `from_call`, `to_call`, `elements` | Replaces the path elements strictly between two calls with `elements` (sections and calls, as in a document). Used to reroute a train. |
| `add_turnback` | `id`, `inbound`, `outbound` | Joins two trains by a turnback. The inbound train's last departure and the outbound train's first arrival become `null` ([rules.md §7.2](rules.md#72-endpoint-events-and-occupation)). |
| `remove_turnback` | `id` | Removes a turnback. The elided events are restored conservatively: the inbound train's last departure takes the outbound train's first departure, and the outbound train's first arrival takes the inbound train's last arrival ([rules.md §7.4](rules.md#74-turnbacks-and-delays)). |
| `put_disruption` | `id`, `disruption` | Adds a closure, speed restriction or delay, or replaces the disruption with that id. |
| `remove_disruption` | `id` | Removes a disruption. |

Infrastructure is imported with the scenario and is not edited. Trains are
not added or cancelled by edits, and passenger stops are not removed: a
reroute keeps every passenger stop at its station (§3).

---

## 3. Rejection

A batch is applied to a private copy of the document. If any step fails, the
batch is rejected as a whole and nothing changes.

**Operation errors** point into the batch:

| Code | Meaning |
|---|---|
| `edit.unknown_train` | No train with that id. |
| `edit.unknown_call` | The train has no call with that id. |
| `edit.unknown_turnback`, `edit.unknown_disruption` | Nothing with that id to remove. |
| `edit.duplicate_id` | A turnback with that id already exists. |
| `edit.call_order` | `to_call` does not follow `from_call`. |
| `edit.time_range` | A shift would move a time outside 0 … 7 days. |
| `edit.stop_removed` | The operation would remove a passenger stop: `set_activity` turning one into another activity, `set_track` moving one to another station, or `replace_segment` with elements that do not keep every passenger stop in the replaced range (same call id, a track at the same station, still a passenger stop, in the same order). |

Example: `edit.unknown_call` at `/operations/2/call`.

**Document errors.** After all operations, the result must be a structurally
valid document ([rules.md §2.4](rules.md#24-structure-layer)). Otherwise the
batch is rejected with the structural issues, which point into the resulting
document, for example `structure.call_times` at `/trains/T1/path/2/arr`.

Operational problems never reject a batch. A conflicted timetable can be
saved while it is being repaired.

---

## 4. Editing alternatives

Switchyard suggests alternatives for the two edits that need knowledge of the
infrastructure. Suggestions are only a starting point: the resulting batch is
validated like any other.

**Tracks** for a call: every station track at the call's location, with:

- `connected_before`, `connected_after`: a connection joins the track to the
  neighbouring path elements;
- `direction_permitted`: the entering and leaving movements are permitted;
- `length_ok`: the train fits the usable length (stops only);
- `platform_ok`: for passenger stops, the track has a platform long enough;
- `suitable`: all of the above hold.

**Routes** between two calls of a train, shortest first:

- A route is a sequence of sections and station tracks joined by
  connections. It respects the permitted directions of every element and
  never reverses on the way. A route can leave its first call in either
  direction if that call is a stop.
- Every passenger stop between the two calls is kept, in order, at its
  station. The route reaches the station on one of its tracks, and the call
  keeps its id, times and dwell. A route that cannot do this is not offered.
  `stops` lists the kept calls.
- Other station tracks on the way become `pass` calls. Their times divide the
  time between the neighbouring fixed calls (the two calls and the kept
  stops) in proportion to minimum running times
  ([rules.md §4.3](rules.md#43-proportional-timing-of-intermediate-blocks)).
- `minimum_running_s` and `available_s` are summed over the legs between
  fixed calls; `fits` holds when every leg's minimum running time fits its
  available time.
- `elements` can be used directly in a `replace_segment` operation.

---

## 5. Comparison

Any two documents can be compared, including two revisions of different
scenarios.

| Part | Content |
|---|---|
| `a`, `b` | Document hash and verdict of each side. |
| `trains` | Trains added, removed, changed and rerouted. |
| `calls` | For each call present in both, matched by `(train, call id)`: arrival and departure deltas and track or activity changes. Added and removed calls. |
| `destination_delay` | The arrival delta at each common train's last call; the number of late trains, the total and the maximum lateness. |
| `passenger_arrival_delay` | Positive arrival deltas at calls that are passenger stops in both documents: count, total and maximum. |
| `conflicts` | Resolved, introduced and persisting conflicts, matched by key. A persisting conflict reports the change in its deficit. |
| `findings` | Finding counts by code on each side. |
| `infrastructure`, `stock_types`, `turnbacks`, `disruptions` | Entities added, removed and changed, by id. |

The two delay measures are never combined.

Every list is sorted, so the same two documents always give byte-identical
comparison results.

**Limitations.**

- Conflicts are matched by key. Keys survive retiming and most reroutes. A
  reroute that adds or removes an earlier visit of the same train to the same
  resource renumbers that resource's later occurrences, so the conflict may
  appear as resolved and introduced
  ([rules.md §6.6](rules.md#66-conflict-identity)).
- Findings are compared by count per code, not matched individually: their
  positions follow the path and change when a train is rerouted.
- Trains and calls are matched by id. Renaming one appears as a removal and
  an addition.
