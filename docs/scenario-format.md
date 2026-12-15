# Scenario document format (version 1)

A scenario is one JSON document containing infrastructure, rolling stock,
trains, turnbacks and disruptions. This page defines every field.

- What makes a document valid: [rules.md §2](rules.md#2-structural-validity).
- What is checked operationally: the rest of [rules.md](rules.md).

## General rules

- **Every field is required.** A field without a value is `null`, and only
  fields marked *nullable* may be `null`.
- Unknown fields are rejected.
- **Numbers are integers.** Fractions, exponents and non-finite values are
  rejected. Booleans are never accepted as numbers, and strings are never
  converted.
- **Identifiers** match `^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$`. They are unique
  within their collection, and references name their kind explicitly.
- **Text** (`name`, `label`, `headcode`) is 1 to 200 characters, in Unicode
  NFC, without control characters.
- **Collections of entities** are objects keyed by identifier.
- **Sets** (`zones`, `ends`) are arrays in strictly ascending order.

### Units and bounds

| Quantity | Unit | Bounds |
|---|---|---|
| Time | seconds since 00:00 of the operating day; may exceed 86 400 | 0 to 604 800 |
| Duration | seconds | 0 to 86 400 |
| Margin | seconds | 0 to 3 600 |
| Length | metres | 1 to 1 000 000 |
| Speed | km/h | 1 to 500 |
| Chainage | metres | 0 to 10 000 000 |
| Schematic coordinate | drawing units | −1 000 000 to 1 000 000 |

### Canonical form

The canonical form is used for hashing and storage:

- UTF-8, compact separators, keys sorted, no trailing newline;
- non-ASCII characters are written directly, and only `"` and `\` are
  escaped.

The document hash is the SHA-256 of these bytes. Indented files parse to the
same document and hash. `switchyard canonicalize` rewrites a document in
canonical form.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `format` | `"switchyard.scenario"` | Document type |
| `format_version` | `1` | Format version |
| `horizon` | `{start: time, end: time}` | Analysis window `[start, end)`, at most 72 hours |
| `infrastructure` | object | See below |
| `stock_types` | id → StockType | Rolling stock characteristics |
| `trains` | id → Train | Services |
| `turnbacks` | id → Turnback | Consist continuations |
| `disruptions` | id → Disruption | Closures, restrictions, delays |

## Infrastructure

`infrastructure` has six collections: `locations`, `station_tracks`,
`sections`, `zones`, `connections` and `corridors`.

### Location

| Field | Type | Meaning |
|---|---|---|
| `name` | text | Display name |
| `kind` | `station` \| `halt` \| `loop` \| `junction` \| `block_post` | Junctions and block posts have no station tracks |
| `schematic` | `{x, y}` | Position in the infrastructure schematic |

### StationTrack

| Field | Type | Meaning |
|---|---|---|
| `location` | location id | Location of the track |
| `label` | text | Display label |
| `usable_length_m` | length | Longest train that fits when stopped |
| `platform` | `{label, length_m}`, nullable | Platform alongside the track; `null` for a track without one |
| `directions` | `ab` \| `ba` \| `both` | Permitted movements through the track |
| `approach_s`, `release_s` | margin | Occupation margins before entry and after exit. Their sum must be at least 1. |

### Section

| Field | Type | Meaning |
|---|---|---|
| `label` | text | Display label |
| `a`, `b` | location id | Locations at the two ends (different) |
| `length_m` | length | Length of the block section |
| `line_speed_kmh` | speed | Permitted line speed |
| `directions` | `ab` \| `ba` \| `both` | Permitted traversal directions |
| `approach_s`, `release_s` | margin | Occupation margins. Their sum must be at least 1. |
| `reversal_s` | margin | Extra separation between opposing movements |

### Zone

| Field | Type | Meaning |
|---|---|---|
| `location` | location id | Location of the turnout or crossing area |
| `label` | text | Display label |

### Connection

| Field | Type | Meaning |
|---|---|---|
| `location` | location id | Where the connection lies |
| `ends` | two `{kind, id, end}` | The joined element ends. `kind` is `section` or `station_track`; `end` is `a` or `b`. Sorted by `(kind, id, end)`. |
| `zones` | zone ids | Zones the route claims, sorted |
| `approach_s`, `release_s` | margin | Zone occupation margins around the passage time. Their sum must be at least 1. |

### Corridor

| Field | Type | Meaning |
|---|---|---|
| `name` | text | Display name |
| `points` | `[{location, chainage_m}]` | At least two distinct locations, with strictly increasing chainages |

## StockType

| Field | Type | Meaning |
|---|---|---|
| `name` | text | Display name |
| `length_m` | length | Train length |
| `max_speed_kmh` | speed | Maximum speed |
| `accel_s` | duration | Added to the first section after a stop |
| `brake_s` | duration | Added to the last section before a stop |
| `min_reversal_s` | duration | Minimum stop when the train leaves by the end it entered |
| `min_turnaround_s` | duration | Minimum time between arrival and departure across a turnback |

## Train

| Field | Type | Meaning |
|---|---|---|
| `headcode` | text | Service code for display (not an identity) |
| `category` | `passenger` \| `freight` \| `empty` | Service category |
| `stock` | stock type id | Rolling stock |
| `path` | array of elements | `call (section)+ call (section)+ … call` |

A path element is either a **call** or a **section**.

A **call** has `kind: "call"` and these fields:

| Field | Type | Meaning |
|---|---|---|
| `id` | id | Unique within the train and stable across edits |
| `track` | station track id | Track used |
| `activity` | `passenger` \| `operational` \| `pass` | Passenger stop, stop without passenger service, or pass without stopping |
| `arr`, `dep` | time, nullable | Arrival and departure. Which of them may be `null` is defined in [rules.md §2.5](rules.md#25-call-time-presence-structurecall_times). |
| `min_dwell_s` | duration | Minimum stop; `0` for a pass |

A **section** element has `kind: "section"` and `section` (a section id). It
carries no times; they are derived ([rules.md §4.3](rules.md#43-proportional-timing-of-intermediate-blocks)).

At an origin, `arr` is when the train starts occupying the track. At a
destination, `dep` is when it releases the track. With a turnback, both are
`null` and defined by the other train.

## Turnback

| Field | Type | Meaning |
|---|---|---|
| `inbound` | train id | Train whose consist continues |
| `outbound` | train id | Train formed by the same consist (same stock type) |

## Disruption

| `kind` | Fields | Meaning |
|---|---|---|
| `closure` | `resource {kind: section \| station_track \| zone, id}`, `window {start, end}` | The resource must not be occupied during the window |
| `speed_restriction` | `section`, `window`, `speed_kmh`, `extra_s` | Lower speed and extra time on the section during the window |
| `delay` | `train`, `call`, `event: arr \| dep`, `not_before` | The event may not take place before `not_before` |

## Example

A one-train fragment, indented for reading:

```json
{
  "format": "switchyard.scenario",
  "format_version": 1,
  "horizon": {"start": 0, "end": 86400},
  "infrastructure": {
    "locations": {
      "A": {"name": "Alpha", "kind": "station", "schematic": {"x": 0, "y": 0}},
      "B": {"name": "Bravo", "kind": "station", "schematic": {"x": 500, "y": 0}}
    },
    "station_tracks": {
      "A.1": {"location": "A", "label": "Platform 1", "usable_length_m": 250,
              "platform": {"label": "1", "length_m": 200}, "directions": "both",
              "approach_s": 30, "release_s": 30},
      "B.1": {"location": "B", "label": "Platform 1", "usable_length_m": 250,
              "platform": {"label": "1", "length_m": 200}, "directions": "both",
              "approach_s": 30, "release_s": 30}
    },
    "sections": {
      "S1": {"label": "Alpha – Bravo", "a": "A", "b": "B", "length_m": 5000,
             "line_speed_kmh": 100, "directions": "both",
             "approach_s": 30, "release_s": 15, "reversal_s": 60}
    },
    "zones": {
      "A.T": {"location": "A", "label": "Alpha throat"},
      "B.T": {"location": "B", "label": "Bravo throat"}
    },
    "connections": {
      "A.r1": {"location": "A",
               "ends": [{"kind": "section", "id": "S1", "end": "a"},
                        {"kind": "station_track", "id": "A.1", "end": "b"}],
               "zones": ["A.T"], "approach_s": 30, "release_s": 20},
      "B.r1": {"location": "B",
               "ends": [{"kind": "section", "id": "S1", "end": "b"},
                        {"kind": "station_track", "id": "B.1", "end": "a"}],
               "zones": ["B.T"], "approach_s": 30, "release_s": 20}
    },
    "corridors": {
      "line": {"name": "Alpha – Bravo",
               "points": [{"location": "A", "chainage_m": 0},
                          {"location": "B", "chainage_m": 5000}]}
    }
  },
  "stock_types": {
    "EMU": {"name": "Electric unit", "length_m": 90, "max_speed_kmh": 120,
            "accel_s": 30, "brake_s": 20, "min_reversal_s": 180, "min_turnaround_s": 300}
  },
  "trains": {
    "T1": {"headcode": "1A01", "category": "passenger", "stock": "EMU",
           "path": [
             {"kind": "call", "id": "c1", "track": "A.1", "activity": "passenger",
              "arr": 3000, "dep": 3600, "min_dwell_s": 0},
             {"kind": "section", "section": "S1"},
             {"kind": "call", "id": "c2", "track": "B.1", "activity": "passenger",
              "arr": 3900, "dep": 4500, "min_dwell_s": 0}
           ]}
  },
  "turnbacks": {},
  "disruptions": {}
}
```
