# Switchyard railway rules

This document is the normative definition of what Switchyard checks. The
validation engine (`switchyard.engine`) and the independent reference checker
(`switchyard.verify`) are both implemented from this text. Where code and this
document disagree, the code has a defect.

"Must" marks a requirement. Codes in `UPPER_CASE` are operational findings
(§9, §10). Codes in `lower.dotted` form are structural errors (§2).

Switchyard is an offline planning tool. It checks a timetable against
explicitly modelled infrastructure constraints. It is not signalling or
train-control software and does not certify safety.

---

## 1. Conventions

### 1.1 Time

- All times are integer seconds since the scenario epoch. The epoch is
  00:00 nominal local time on the operating day.
- Times may exceed 86 400. For example, 01:10 on the following day is
  `90600`, shown as `25:10:00`. No rule ever reduces a time modulo one day.
  Wrapping happens only in display formatting.
- Nominal timetable time is used. Daylight-saving transitions are not
  modelled: every operating day has 86 400 seconds.
- All durations, lengths (metres), speeds (km/h) and chainages (metres) are
  integers. No rule uses floating-point arithmetic.

### 1.2 Intervals

- Every interval is half-open: `[start, end)`.
- Two intervals `[a, b)` and `[c, d)` intersect if and only if `a < d` and
  `c < b`.
- Intervals that touch (`b == c`) do not intersect.

### 1.3 Division

- `⌊x / y⌋` is mathematical floor division and `⌈x / y⌉` is ceiling
  division, for integers with `y > 0`.
- Both are exact for negative `x`. Python's `//` operator has these
  semantics.

---

## 2. Structural validity

A scenario document is either structurally valid or rejected as a whole. A
rejected document is never stored, analysed or partly applied.

Structural rules cover only what makes a document meaningless or ambiguous.
A conflicted or operationally broken timetable is structurally valid and can
be saved while it is being repaired (§9, §10).

Errors carry a JSON Pointer (RFC 6901) to the offending value where one can
be determined.

### 2.1 JSON layer

| Code | Rule |
|---|---|
| `json.too_large` | The document must not exceed 32 MiB. |
| `json.encoding` | The document must be UTF-8 without a byte-order mark. |
| `json.syntax` | The document must be syntactically valid JSON, and its top level must be an object. |
| `json.too_deep` | Nesting must not exceed the parser's depth limit. |
| `json.duplicate_key` | No object may contain the same key twice. |
| `json.float` | Numbers must be integers. A fraction or exponent is rejected, including `1.0` and `1e3`. |
| `json.non_finite` | `NaN`, `Infinity` and `-Infinity` are rejected. |
| `json.integer_range` | Every integer `n` must satisfy `|n| ≤ 2^53 − 1`, so JavaScript reads it exactly. Fields have narrower bounds (§2.3). |
| `json.string_surrogate` | Strings and keys must not contain unpaired UTF-16 surrogates. |
| `json.string_control` | Strings and keys must not contain control characters (Unicode category `Cc`). |
| `json.string_not_nfc` | Strings and keys must be in Unicode Normalization Form C. |

### 2.2 Format layer

| Code | Rule |
|---|---|
| `format.unknown` | `format` must equal `"switchyard.scenario"`. |
| `format.unsupported_version` | `format_version` must be a version this build reads. The current version is `1`. |

### 2.3 Schema layer

The document must match the schema in [scenario-format.md](scenario-format.md):

- Every field is required. Optional values are an explicit `null`.
- Unknown fields are rejected.
- Values are never coerced: `"5"` is not an integer, and `true` is not an
  integer.
- Identifiers match `^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$`.

Schema errors use the code `schema.<kind>`, for example `schema.missing`,
`schema.extra_forbidden`, `schema.int_type` or `schema.less_than_equal`.

### 2.4 Structure layer

| Code | Rule |
|---|---|
| `structure.unknown_reference` | Every reference must name an existing entity of the stated kind. |
| `structure.horizon` | `horizon.start < horizon.end`, and `horizon.end − horizon.start ≤ 259 200` (72 hours). |
| `structure.section_endpoints` | A section's `a` and `b` locations must differ. |
| `structure.track_location_kind` | Station tracks must not belong to `junction` or `block_post` locations. |
| `structure.margins` | For every section, station track and connection, `approach_s + release_s ≥ 1`. Every occupation therefore has positive length (§5.2). |
| `structure.connection_self` | A connection's two ends must belong to different elements. |
| `structure.connection_location` | Each connection end must lie at the connection's location. A station track lies at its location. Section end `a` lies at location `a`, and end `b` at location `b`. |
| `structure.connection_duplicate` | At most one connection may join any pair of elements. |
| `structure.zone_location` | A connection may claim only zones at its own location. |
| `structure.zone_spans_element` | No zone may be claimed both by a connection at end `a` and by a connection at end `b` of the same element. A zone is local to one end of an element. |
| `structure.unsorted_set` | Lists that represent sets (connection `ends`, connection `zones`) must be strictly ascending: sorted and without duplicates. Ends are ordered by `(kind, id, end)`. |
| `structure.corridor` | A corridor has at least two points. Its locations are distinct, and its chainages strictly increase. |
| `structure.path_shape` | A train path must start and end with a call. Every two consecutive calls must have at least one section between them. No section may appear twice in immediate succession. |
| `structure.call_id_duplicate` | Call ids are unique within their train. |
| `structure.call_activity` | The first and last calls of a path must not have activity `pass`. |
| `structure.call_times` | See §2.5. |
| `structure.turnback_endpoints` | A turnback's inbound and outbound trains differ. A train is the inbound train of at most one turnback and the outbound train of at most one turnback. |
| `structure.turnback_cycle` | Turnbacks must not form a cycle. |
| `structure.turnback_stock` | A turnback's inbound and outbound trains must have the same stock type (§7.1). |
| `structure.window` | A disruption window must satisfy `start < end`. |
| `structure.delay_event` | A delay must reference a call of its train, and that call's referenced event (`arr` or `dep`) must not be `null`. |

### 2.5 Call time presence (`structure.call_times`)

| Call | `arr` | `dep` |
|---|---|---|
| Intermediate call | required | required |
| Activity `pass` | required, and `arr == dep` | required |
| First call, train is not the outbound train of a turnback | required: when the train starts occupying the track | required |
| First call, train **is** the outbound train of a turnback | must be `null`: the inbound train's arrival defines it | required |
| Last call, train is not the inbound train of a turnback | required | required: when the train releases the track |
| Last call, train **is** the inbound train of a turnback | required | must be `null`: the outbound train's departure defines it |

In addition, a call with activity `pass` must have `min_dwell_s == 0`.

Only the presence of times is structural. Their order is operational: an
inverted pair is reported as `INVALID_INTERVAL` (§9.2) and does not cause
rejection.

---

## 3. Infrastructure model

- A **section** is one block section of open line between two locations.
  - It is the unit of exclusive occupation on the line.
  - A section has ends `a` and `b`. Traversal `a→b` is *forward* and `b→a`
    is *reverse*.
  - `directions` permits `ab`, `ba` or `both`.
  - A double-track line is two sets of sections, normally one direction each.
- A **station track** is a track at a station, halt or loop.
  - It has ends `a` and `b` with permitted `directions`.
  - It may carry a **platform**, an attribute with its own length. A platform
    is not a separate resource: two trains at one island platform on different
    tracks do not conflict.
- A **passing loop** is a location with two or more station tracks. A
  **terminus** is a station whose tracks are connected at one end only.
- A **conflict zone** is an area of a junction or station throat, such as
  turnouts or a diamond crossing.
  - A zone is local to one end of every element that touches it
    (`structure.zone_spans_element`). This keeps every passage of a train
    through a zone a separate, well-defined visit and prevents a train from
    conflicting with itself while it runs along an element.
  - **Limitation:** a conflict area that spans both ends of one element
    cannot be represented, for example the two interlocked turnouts of a very
    short connecting track. Such turnouts must be modelled as separate zones,
    and exclusion between routes at the two ends is then not modelled.
- A **connection** joins one end of one element to one end of another
  element. It is undirected.
  - At a junction or throat, a connection is a route. It claims a set of
    zones.
  - Two routes are incompatible if and only if they claim a common zone.
  - An explicit incompatibility between two routes is represented as a zone
    claimed by both.
- A **corridor** is an ordered list of locations with chainages, used only
  for drawing time-distance diagrams. Corridors have no rule semantics.

Each resource carries an `approach_s` and a `release_s` margin. A section also
carries `reversal_s`. These margins stand for route setting, sighting, train
clearing and release. They are per resource, not per train. Train-length
clearing is represented conservatively by `release_s`.

---

## 4. Paths and derived times

### 4.1 Path

A train path is a sequence of elements:

```
call (section)+ call (section)+ … call
```

- A call is a timing point at a station track, with activity `passenger`,
  `operational` or `pass`.
- Passenger and operational calls are **stops**.
- Between consecutive elements the train passes the connection joining them,
  if one exists (§4.4).

**Positions.**

- Each path element has a position: its 0-based index in the path, written
  as a decimal string such as `"3"`.
- The connection passage between elements `i` and `i+1` has position `"i:c"`,
  for example `"3:c"`.
- Positions are ordered by `2i` for element `i` and `2i + 1` for passage
  `i:c`.

**Event times of a call.**

- `arr` and `dep` are the stored times.
- The **effective** times fill in the events that a turnback elides (§7.2):
  - the outbound train's first call takes the inbound train's last `arr` as
    its effective `arr`;
  - the inbound train's last call takes the outbound train's first `dep` as
    its effective `dep`.
- Every other effective time equals the stored time.

### 4.2 Minimum running time of a section traversal

For section `s` traversed by a train with stock type `k` on leg `L`:

```
v     = min(s.line_speed_kmh, k.max_speed_kmh, speed_kmh of every restriction applying to s on L)
w     = ⌈ s.length_m · 18 / (5 · v) ⌉
      + k.accel_s   if s is the first section of L and L starts at a stop
      + k.brake_s   if s is the last section of L and L ends at a stop
      + Σ extra_s   of every restriction applying to s on L
```

- `length_m · 18 / (5 · v)` equals `length_m / (v / 3.6)`, the time in seconds
  at speed `v`. Since `length_m ≥ 1`, `w ≥ 1`.
- The leg's minimum running time is `W = Σ wᵢ`.
- Restriction applicability is defined in §8.2.

### 4.3 Proportional timing of intermediate blocks

Let leg `L` run from a call with stored departure `d` to the next call with
stored arrival `a`, through sections `s₁ … sₙ` with minimum times `w₁ … wₙ`.
Both times are always present, by §2.5. Define `cumᵢ = Σ_{j ≤ i} wⱼ`, so
`cum₀ = 0` and `cumₙ = W`. The boundary times are:

```
eᵢ = d + ⌊ cumᵢ · (a − d) / W ⌋        for i = 0 … n
```

Then:

- `e₀ = d` and `eₙ = a` exactly.
- Section `sᵢ` is entered at `t_in = e_{i−1}` and left at `t_out = eᵢ`.
- A call is entered at `t_in` = effective `arr` and left at `t_out` =
  effective `dep`.
- Passage `i:c` occurs at the time element `i` is left, which is also the time
  element `i+1` is entered.

**Modelled timing assumption.**

- Within a leg, the train is assumed to use its running-time supplement in
  proportion to the minimum running time of each block.
- A real train with the same departure and arrival might run early and wait
  at an intermediate signal. It would then occupy the blocks at different
  times.
- Switchyard evaluates feasibility against the modelled trajectory only
  (§11).

### 4.4 Traversal direction

The direction of a traversal follows from the **ends** of the connections on
each side of the element.

- The **entry end** of element `i` is the end at which passage `(i−1):c`
  joins it.
- The **exit end** of element `i` is the end at which passage `i:c` joins it.
- An end is **unknown** when the corresponding connection does not exist
  (`PATH_DISCONNECTED`), or when the element is the first or last of the path.

**Section.** A section is open line. A train cannot reverse on it, so a valid
traversal enters at one end and leaves at the other.

| Entry end | Exit end | Orientation |
|---|---|---|
| `a` | `b` or unknown | `ab` (forward) |
| `b` | `a` or unknown | `ba` (reverse) |
| unknown | `b` | `ab` |
| unknown | `a` | `ba` |
| `a` | `a`, or `b` and `b` | **contradictory**: `INVALID_SECTION_TRAVERSAL` |
| unknown | unknown | **unknown**: `UNCHECKED_DIRECTION` (§10) |

When both ends are known, both are used. A contradiction is never resolved by
preferring one of them. A contradictory traversal has no direction, so
`DIRECTION_NOT_PERMITTED` is not evaluated for it.

**Station track.**

- The entering movement is `ab` if the entry end is `a`, and `ba` if it is
  `b`.
- The leaving movement is `ab` if the exit end is `b`, and `ba` if it is `a`.
- A call **reverses** when its entry end equals its exit end.
- When either end of a **stop** is unknown, the stop is treated as reversing
  (conservative). A reversing stop is subject to `MIN_REVERSAL` (§9.3).
- A **pass** cannot reverse: a train that passes a track without stopping
  cannot change direction there. A pass whose entry and exit ends are both
  known and equal is reported as `PASS_REVERSAL` (§9.1), whatever the stock
  type's `min_reversal_s`.
- A pass with an unknown end is not assumed to reverse. Its unknown end is
  already reported as `UNCHECKED_CONNECTION`.
- A first call has no entry end and a last call has no exit end. Turnback
  endpoints are treated in §7.3.

---

## 5. Occupations

### 5.1 Claims and visits

A **visit** is one claim of one movement on one resource:

- each section element of a path claims its section;
- each call claims its station track;
- each connection passage claims each zone of the connection, one visit per
  zone.

**Identity.** A visit is identified by `(train, position)`.

- The identity is determined by the physical movement sequence, never by
  times. The resource follows from the position.
- Visits are never merged because their intervals overlap or touch.
- Changing margins or times can never merge two visits or split one.

**The only merge.** For a turnback whose two endpoints use the same track,
the inbound train's last call and the outbound train's first call form **one**
visit (§7.2). It is identified by the inbound train and the position of its
last call.

Consequences:

- The arrival and departure of one stop are one element, and therefore one
  visit. They cannot conflict with each other.
- Passages on opposite ends of one element never share a zone, because of
  `structure.zone_spans_element`. Passages on the same end of a station
  track, which happens when the train reverses there, may share a zone. They
  are separate visits and are checked against each other.
- Consecutive linear elements are different resources, because of
  `structure.path_shape` and the connection rules.
- A movement that returns to a resource later forms a separate visit and is
  checked against the earlier one (§6.4). This applies after a reversal and
  also on a circular route without reversal.

### 5.2 Blocking interval

| Visit | Blocking interval `B` |
|---|---|
| Linear element | `[t_in − r.approach_s, t_out + r.release_s)` |
| Passage at time `t`, for each claimed zone | `[t − c.approach_s, t + c.release_s)` |

Here `r` is the section or station track, and `c` is the connection.

**Valid and invalid timing.**

- A section visit has valid timing if `t_out > t_in`.
- A station-track visit has valid timing if `t_out ≥ t_in`. A pass has
  `t_in = t_out`.
- A visit with invalid timing is reported as `INVALID_INTERVAL` (§9.2). It is
  still checked, using the **envelope**:
  `B = [min(t_in, t_out) − pre, max(t_in, t_out) + post)`.

By `structure.margins`, every blocking interval, including an envelope, has
positive length. **No occupation is ever empty, and none is ever dropped.**

---

## 6. Pair rule

### 6.1 Separation

For two distinct visits `p` and `q` on the same resource `r`:

```
clear(p, q)  ⇔  B(p).end + gap(p, q) ≤ B(q).start   OR   B(q).end + gap(p, q) ≤ B(p).start
```

`gap(p, q)` takes these values:

| Case | `gap` |
|---|---|
| `r` is a section, and `p` and `q` have opposite orientations | `r.reversal_s` |
| `r` is a section, and the orientation of `p` or `q` is unknown or contradictory (§4.4) | `r.reversal_s` (conservative) |
| Otherwise | `0` |

Equivalently, each visit blocks `[B.start, B.end + gap)`. The pair is clear
exactly when these two extended intervals are disjoint.

A pair that is not clear is a **conflict**. Every pair of distinct visits on
the same resource is evaluated, including two visits of the same train or
turnback chain.

### 6.2 Headways derived from the pair rule

For a follower `F` behind a leader `L` on section `r`:

- **Same direction** (same orientation):
  `F.t_in − L.t_out ≥ r.approach_s + r.release_s`.
  - The equivalent entry-to-entry headway is
    `(L.t_out − L.t_in) + r.approach_s + r.release_s`.
  - The follower may enter a block only after the leader has cleared it,
    which is fixed-block working.
- **Opposing direction:**
  `F.t_in − L.t_out ≥ r.approach_s + r.release_s + r.reversal_s`.

### 6.3 Boundaries and simultaneity

- Equality is permitted: `B(p).end + gap == B(q).start` is clear.
- One second less is a conflict with a deficit of 1.
- Two visits that begin at the same instant always conflict, because both
  intervals have positive length.
- No tie-breaking is needed to decide **whether** a conflict exists, because
  `clear` is symmetric.

### 6.4 Classification

Each conflicting pair produces exactly one conflict record. Its kind is the
first applicable row:

| # | Condition | Kind |
|---|---|---|
| 1 | Both visits belong to the same train, or to trains joined by turnbacks | `SELF_REOCCUPATION` |
| 2 | Section, opposite orientations | `OPPOSING_MOVEMENT` |
| 3 | Section, same orientation, and `(p.t_in − q.t_in) · (p.t_out − q.t_out) < 0` | `INVALID_OVERTAKING` |
| 4 | Section, any other case (same orientation, or unknown or contradictory orientation) | `HEADWAY` |
| 5 | Station track with a platform | `PLATFORM_OCCUPATION` |
| 6 | Station track without a platform | `TRACK_OCCUPATION` |
| 7 | Zone | `ROUTE_CONFLICT` |

- Row 3 uses the derived `t_in` and `t_out` of the visits, not their blocking
  intervals.
- The kind describes the current circumstances. Retiming can change it, for
  example from `HEADWAY` to `INVALID_OVERTAKING`. The conflict's identity
  stays the same (§6.6).

### 6.5 Presentation order and deficit

- The **first** visit of the pair is the one that comes first in scheduled
  order, by `(B.start, train id, position order)`.
- The deficit is `deficit_s = B(first).end + gap − B(second).start`, which is
  always greater than 0. It is the delay to the second visit that would clear
  the pair while keeping the scheduled order.
- Retiming can change which visit is first and therefore the deficit. Neither
  is part of the conflict's identity.

### 6.6 Conflict identity

A conflict's identity depends only on the resource and on the two visits'
**occurrences**, never on times, kind or scheduled order.

- The occurrence number of a visit is `n` when it is the train's `n`-th visit
  to that resource, counting from 1 in position order. A merged turnback visit
  counts as a visit of the inbound train only.
- Within one train and one resource, occurrences increase with position, so
  `(train, occurrence)` identifies a visit as precisely as `(train,
  position)`.

```
key = "<resource kind>/<resource id>/<train A>#<occurrence A>/<train B>#<occurrence B>"
```

`A` is the smaller of the two visits under `(train id, occurrence)`,
regardless of which visit is scheduled first. Identifiers cannot contain `/`
or `#`, so keys are unambiguous.

Comparisons between revisions use keys to report conflicts as resolved,
introduced or persisting. A conflict whose kind or scheduled order changed is
**persisting**.

Occurrences, unlike positions, survive path edits elsewhere in the path:
inserting or removing sections or calls earlier in a train's path shifts
positions but leaves the occurrence numbers of other resources unchanged.
**Limitation:** an edit that adds or removes an earlier visit of the same
train to the **same** resource renumbers that resource's later occurrences.
A comparison across such an edit pairs visits by their new numbers and may
report a persisting conflict as resolved and introduced.

---

## 7. Turnbacks

### 7.1 Stock compatibility

The inbound and outbound trains of a turnback form one consist, so their stock
types must be identical (`structure.turnback_stock`).

### 7.2 Endpoint events and occupation

For turnback `T` with inbound train `I` and outbound train `O`:

- `I`'s last call has no stored `dep`, and `O`'s first call has no stored
  `arr` (§2.5).
- Their effective times are `I.arr` (arrival of `I`'s last call) and `O.dep`
  (departure of `O`'s first call), for **both** calls (§4.1).
- **Same track.** The two calls form one visit on that track, with
  `t_in = I.arr` and `t_out = O.dep`.
  - No other train can use the track in between without conflicting.
  - No self-conflict can arise between `I` and `O`.
- **Different tracks** (`TURNBACK_TRACK_MISMATCH`). Each call forms its own
  visit on its own track, both with `t_in = I.arr` and `t_out = O.dep`.
  Coverage stays conservative.

### 7.3 Turnback rules

Each rule below uses the effective times. No rule is skipped because a stored
time is `null`.

| Code | Rule |
|---|---|
| `TURNBACK_TRACK_MISMATCH` | `O`'s first call must use the same station track as `I`'s last call. |
| `MIN_TURNAROUND` | `O.dep − I.arr ≥ required`. `required = max(k.min_turnaround_s, k.min_reversal_s)` when the consist reverses, otherwise `k.min_turnaround_s`. |
| `MIN_DWELL` | Checked once for each of the two calls, with that call's own `min_dwell_s`: `O.dep − I.arr ≥ min_dwell_s`. |
| `INVALID_INTERVAL` | Reported once for the turnback when `O.dep < I.arr`. Its visit or visits use the envelope (§5.2). |

**Reversal.** The consist reverses when `I`'s entry end on its last track
equals `O`'s exit end on its first track. It is treated as reversing in two
cases:

- either end is unknown;
- the tracks differ.

`MIN_REVERSAL` (§9.3) does not apply separately to turnback endpoints. Their
reversal requirement is part of `MIN_TURNAROUND`.

**Direction.** `DIRECTION_NOT_PERMITTED` checks `I`'s entering movement at its
last call and `O`'s leaving movement at its first call.

### 7.4 Turnbacks and delays

- A delay can reference only an event that is stored
  (`structure.delay_event`). With a turnback, `I`'s last departure and `O`'s
  first arrival are not stored. Adding a turnback over a delay that references
  either event is therefore rejected unless the same edit batch removes or
  changes the delay.
- Removing a turnback restores the elided events, conservatively:
  `I.last.dep := O.first.dep` and `O.first.arr := I.last.arr`.
- Delays never transfer between trains. The consequence of a delay to `I` for
  `O` comes from the `MIN_TURNAROUND` precedence (§9.3).

---

## 8. Disruptions

### 8.1 Closures

A closure of resource `r` over window `[ws, we)` is violated by every visit to
`r` whose blocking interval intersects the window (`CLOSED_RESOURCE`).

- A closed resource remains in conflict detection.
- A merged turnback visit is reported against the inbound train.

### 8.2 Speed restrictions

A restriction on section `s` over window `[ws, we)` applies to leg `L` when
both of these hold:

- `L` traverses `s`;
- `L`'s span intersects `[ws, we)`.

The span of a leg with departure `d` and arrival `a` is:

- `[d, a)` when `a > d`;
- `[a, max(d, a + 1))` otherwise.

When several restrictions apply to `s` on `L`, every one of them contributes
to §4.2: the lowest speed counts, and all extras are added.

An applying restriction changes `w` for `s` (§4.2), and therefore both the
leg's minimum running time and the proportional timing (§4.3). Applicability
depends only on stored call times, never on derived times, so there is no
circularity.

### 8.3 Delays

A delay `(train, call, event, not_before)` requires the referenced event's
stored time to be at least `not_before` (`BEFORE_RELEASE`).

Injecting a delay into a timetable is an edit batch that both adds the delay
and moves the train.

---

## 9. Per-train rules

### 9.1 Path rules

| Code | Rule |
|---|---|
| `PATH_DISCONNECTED` | A connection must exist between consecutive elements. |
| `INVALID_SECTION_TRAVERSAL` | A section must not be entered and left through the same end (§4.4). |
| `PASS_REVERSAL` | A pass must not be entered and left through the same end of its station track (§4.4). |
| `DIRECTION_NOT_PERMITTED` | Each traversal with a known direction must be permitted by the element's `directions`. For a station track, the entering and leaving movements are checked, and one finding is reported if either fails. |
| `TRAIN_TOO_LONG` | At every stop (passenger or operational), `k.length_m ≤ track.usable_length_m`. Passes are exempt. |
| `PLATFORM_REQUIRED` | Every passenger stop must be at a track with a platform. |
| `PLATFORM_TOO_SHORT` | At every passenger stop, `k.length_m ≤ platform.length_m`. |
| `TURNBACK_TRACK_MISMATCH` | See §7.3. |
| `CLOSED_RESOURCE` | See §8.1. |
| `OUTSIDE_HORIZON` | Every stored event time `t` satisfies `horizon.start ≤ t < horizon.end`. |

An operational stop needs no platform, for example a freight train crossing
another train at a loop. A passenger stop needs both a platform and a track
that are long enough.

### 9.2 Timing intervals

`INVALID_INTERVAL` is reported in each of these cases:

| Case | Deficit |
|---|---|
| a section visit with `t_out ≤ t_in` | `t_in − t_out + 1` |
| a call that is not a turnback endpoint, with effective `dep < arr` | `arr − dep` |
| a turnback with `O.dep < I.arr` | `I.arr − O.dep` |

### 9.3 Precedences

Each timing rule is a precedence `(from event, to event, minimum lag)` over
event identities `(train, call id, arr | dep)`, using effective times. `zero` is
a virtual event at time 0.

A precedence is violated when `time(to) − time(from) < lag`. Its deficit is
`lag − (time(to) − time(from))`.

| Code | From | To | Lag | Applies to |
|---|---|---|---|---|
| `MIN_RUNNING_TIME` | departure of call *k* | arrival of call *k+1* | `W` of the leg (§4.2) | every leg |
| `MIN_DWELL` | arrival of a stop | departure of the same stop | the call's `min_dwell_s` | every stop, including first and last calls (preparation and release) and both turnback endpoints (§7.3) |
| `MIN_REVERSAL` | arrival of a reversing stop | departure of the same stop | `k.min_reversal_s` | every stop except the first and last calls of a path (§4.4) |
| `MIN_TURNAROUND` | `I` last arrival | `O` first departure | §7.3 | every turnback |
| `BEFORE_RELEASE` | `zero` | the delayed event | `not_before` | every delay |

---

## 10. Validation coverage

Every path element produces at least one visit (§5.2). Two situations
prevent complete evaluation. Each is reported as an explicit coverage item,
never silently skipped:

| Item | Position | Cause | Conservative treatment |
|---|---|---|---|
| `UNCHECKED_CONNECTION` | `i:c` | Elements `i` and `i+1` have no connection (`PATH_DISCONNECTED`), so the zones the movement would cross are unknown. | No zone visits are produced for that passage. Adjacent stops are treated as reversing (§4.4). |
| `UNCHECKED_DIRECTION` | `i` | The orientation of section `i` is unknown (§4.4). | `gap = reversal_s` against all other visits (§6.1). `DIRECTION_NOT_PERMITTED` is not evaluated for that element. |

A contradictory section traversal is evaluated and reported as a finding
(`INVALID_SECTION_TRAVERSAL`), not as a coverage item.

---

## 11. Verdict and meaning of feasibility

| Verdict | Condition |
|---|---|
| `FEASIBLE` | No conflicts, no per-train findings, no coverage items. |
| `INCOMPLETE` | At least one coverage item. |
| `CONFLICTED` | No coverage items, but at least one conflict or per-train finding. |

`INCOMPLETE` takes precedence over `CONFLICTED`. A timetable that cannot be
fully evaluated is never reported as feasible.

`FEASIBLE` means precisely the following:

- Under the modelled trajectory (§4.3), with the per-resource margins as given,
  no two visits on any resource violate the pair rule.
- No timing, path, platform, closure, horizon or release rule is violated.
- Every element and connection was evaluated.

It does **not** mean:

- that every trajectory with the same call times is conflict-free (§4.3);
- that train-length effects beyond the conservative margins are accounted
  for;
- that anything outside the modelled infrastructure, such as signalling
  detail, crew or passenger connections, is feasible.

---

## 12. Determinism

- Rule evaluation uses no floating-point arithmetic, wall-clock time or
  random numbers.
- Outputs are sorted by explicit keys, never by hash or insertion order.
- The same document always produces byte-identical validation output from
  the same engine version.

---

## 13. Result format

The engine and the reference checker both produce this JSON object, and the
two outputs must be equal. The engine's report adds metadata and human-readable
messages around it.

```
{
  "verdict":   "FEASIBLE" | "CONFLICTED" | "INCOMPLETE",
  "conflicts": [Conflict, …],
  "findings":  [Finding, …],
  "coverage":  [CoverageItem, …]
}
```

**Conflict**

```
{"key": str, "kind": str,
 "resource": {"kind": "section" | "station_track" | "zone", "id": str},
 "first":  Side, "first_interval":  [start, end],
 "second": Side, "second_interval": [start, end],
 "gap_s": int, "deficit_s": int}

Side = {"train": str, "position": str, "occurrence": int}
```

- `first` and `second` follow the presentation order (§6.5).
- The intervals are the blocking intervals `B`.

**Finding**

```
{"code": str, "train": str | null, "position": str | null,
 "event": "arr" | "dep" | null, "ref": str | null,
 "deficit": int | null, "unit": "s" | "m" | null}
```

`deficit` is the amount by which the rule is missed, in `unit`: seconds for
timing rules, metres for length rules. Both are `null` for rules without a
measure.

Each finding is identified by `(code, train, position, event, ref)`:

| Code | `train`, `position` | `event` | `ref` | `deficit`, `unit` |
|---|---|---|---|---|
| `PATH_DISCONNECTED` | train, `i:c` | – | – | – |
| `INVALID_SECTION_TRAVERSAL`, `DIRECTION_NOT_PERMITTED` | train, element | – | – | – |
| `PASS_REVERSAL` | train, call | – | – | – |
| `TRAIN_TOO_LONG`, `PLATFORM_TOO_SHORT` | train, call | – | – | excess length, `m` |
| `PLATFORM_REQUIRED` | train, call | – | – | – |
| `INVALID_INTERVAL` | train, element (for a turnback: the inbound train and its last call) | – | turnback id or – | §9.2, `s` |
| `MIN_RUNNING_TIME` | train, departure call of the leg | – | – | §9.3, `s` |
| `MIN_DWELL`, `MIN_REVERSAL` | train, call | – | – | §9.3, `s` |
| `MIN_TURNAROUND`, `TURNBACK_TRACK_MISMATCH` | inbound train, its last call | – | turnback id | §9.3 and `s`, or – for a mismatch |
| `CLOSED_RESOURCE` | train, visit position | – | closure id | – |
| `OUTSIDE_HORIZON` | train, call | `arr` or `dep` | – | – |
| `BEFORE_RELEASE` | train, call | the delayed event | delay id | §9.3, `s` |

**CoverageItem**

```
{"code": "UNCHECKED_CONNECTION" | "UNCHECKED_DIRECTION", "train": str, "position": str}
```

**Ordering.**

- Conflicts are sorted by `key`.
- Findings are sorted by `(code, train, position order, event, ref)`.
- Coverage items are sorted by `(code, train, position order)`.
- `null` sorts before any value.
