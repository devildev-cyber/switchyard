# Switchyard user guide

This guide is for planners who use the Switchyard workbench to work out how a
timetable recovers from a disruption. It covers installing and starting the
workbench, then each task in the order a planner usually meets it.

Switchyard checks a timetable against the infrastructure and rules modelled in
the scenario ([rules.md](rules.md)). It is a planning tool: it does not
certify safety and does not control trains.

---

## 1. Installing and starting

### From the release bundle

The bundle needs Python 3.12 and nothing else, not even a network connection.

```sh
tar -xzf switchyard-0.1.0-linux_x86_64.tar.gz
cd switchyard-0.1.0-linux_x86_64
./install.sh                                 # creates ./switchyard-env
switchyard-env/bin/switchyard serve plan.sqlite
```

`install.sh` accepts a target directory, and `PYTHON=/path/to/python3.12`
selects the interpreter.

### From the source tree

```sh
uv sync --locked
scripts/install-node.sh && (cd frontend && npm ci && npm run build)
uv run switchyard serve plan.sqlite
```

### The store file

`serve` opens the workbench in the browser at `http://127.0.0.1:8765/`. Use
`--port` to change the port and `--no-browser` to open the page yourself.

- Everything you plan is kept in the store file, here `plan.sqlite`, with the
  full history of every scenario.
- Stop the server with Ctrl+C.
- Start it again on the same file to carry on where you left off, then reload
  the page.
- The workbench is served only to this computer. A new launch uses a new
  access token, so pages left open from an earlier launch must be reloaded.

---

## 2. The workbench at a glance

| Area | What it holds |
|---|---|
| Top bar | The open scenario, its revision and verdict, Undo and Redo, the four views, and Import times and Export |
| Main view | **Time–distance** diagram, **Occupation** chart, **Network** schematic or **Compare** view |
| Side panel | **Issues** (conflicts and findings), **Train** (one train's calls), **Disruptions**, **History** |
| Draft bar | Appears at the bottom while you have unsaved changes |

The **verdict** sums up a revision:

| Verdict | Meaning |
|---|---|
| Feasible | Every conflict, rule and coverage check passes |
| Conflicted | At least one conflict or rule violation was found |
| Incomplete | No conflict was found, but some part could not be checked |

### Drafts and Apply

Every change you make goes into the **draft** first. While there is a draft:

- the diagrams, the issues and the verdict show the timetable *as it would be
  with the draft*, with the trains you changed highlighted and their current
  lines drawn dashed;
- the draft bar lists each change (remove one with its ×) and summarises the
  outcome: the verdict before and after, conflicts resolved and introduced,
  and the change in destination delay;
- **Apply** saves the draft as a new revision. It is enabled only once the
  outcome shown belongs to exactly the changes listed, so you always save what
  you previewed;
- **Discard** drops the draft.

An optional description in the draft bar becomes the revision's summary.
Without one, Switchyard describes the first change.

---

## 3. Scenarios

**Scenarios…** in the top bar lists the scenarios in the store. From there you
can:

- create a sample network, a generated regional network with a full day of
  passenger and freight trains;
- import a scenario file (`.json`), which is checked strictly. A file with
  problems is refused with a list of what is wrong, and nothing is repaired
  silently;
- rename a scenario;
- open a scenario.

The scenario list in the top bar switches scenarios. Each scenario keeps its
own draft.

---

## 4. Introducing a disruption

| Disruption | Where | Effect |
|---|---|---|
| Delay | **Train** panel, *Inject a delay* | The train may not depart (or arrive) before the delayed time. With *Shift the rest of the train*, the rest of its run is shifted by the same amount in the same change. |
| Closure | **Disruptions** panel | A section, station track or conflict zone is unavailable for a time window |
| Speed restriction | **Disruptions** panel | Trains on a section run at no more than the given speed during a window, with optional extra time |

Clicking a section or track in the **Network** view selects it and opens the
Disruptions panel with that resource filled in. Existing disruptions are listed
there and can be removed (as a draft change, like any other).

A delay only states when a train can run. Moving the train is a separate
decision, which is why the delay form offers the shift as an option.

---

## 5. Inspecting conflicts

The **Issues** panel lists:

- **conflicts**: two trains needing the same resource too close together.
  Each shows the kind (for example *headway* or *opposing movement*), the
  resource, the two trains and their blocked intervals, the separation needed
  and the shortfall;
- **findings**: rules a single train breaks, such as running faster than the
  line allows, dwelling too briefly or using a closed resource;
- **coverage**: parts that could not be checked, for example a missing
  connection.

Click a conflict to select it. The diagrams scroll to it and mark it, and the
Network view highlights the resource. In a draft, conflicts the draft
introduces are tagged **new**, and the panel says how many it resolves.

In the time–distance diagram a red box marks each conflict. Clicking a train
line selects the train and shows its blocking times, the stretches of line it
reserves.

---

## 6. Repairing the timetable

### Retiming in the time–distance diagram

Select a train (click its line, or choose it in the Train panel). Its calls
get handles: an open circle for an arrival, a filled one for a departure.

| Action | Effect |
|---|---|
| Drag a handle | Changes that time only |
| Shift-drag a handle | Shifts the train from that event onward |
| ←/→ | Nudges the selected time by 10 s (with Shift: 60 s) |
| Alt+←/→ | Shifts the train from the selected event by 10 s (with Shift: 60 s) |

Drags snap to a step that suits the zoom level, and a label shows the new time
while dragging. Repeated nudges add up within one change.

Navigation: the mouse wheel zooms, dragging the background pans, a
double-click or **Fit** shows the whole timetable. **Blocking times of all
trains** shows every train's reservations.

### Retiming in the Train panel

The Train panel lists the selected train's calls with their track, arrival
and departure. Type a time (`6:05`, `06:05:30`, and for the next day `25:10`
or `01:10+1`) and press Enter. This changes that call only.

### Platform reassignment

- In the **Occupation** view, choose *Station tracks* and a station, then drag
  a train's bar onto another track of the same station. While dragging, the
  tracks are shaded by suitability: connected to the route, long enough,
  allowed in that direction and, for passenger stops, a platform.
- In the Train panel, pick another track for a call. Unsuitable tracks are
  marked with the reason.

### Rerouting

*Route alternatives* in the Train panel lists other routes between two calls
of the train, with their running time and whether they fit the time
available. Passenger stops in between are always kept. **Use** puts the route
into the draft.

---

## 7. Validating

Switchyard validates every revision and every draft automatically. The
verdict in the top bar belongs to the revision on display. In a draft, the
draft bar shows the verdict with the draft. A repair is complete when the
verdict reads **Feasible** and the Issues panel says that every check passes.

---

## 8. History, undo and redo

The **History** panel lists the revisions of the open scenario, newest first.

- **View** shows an older revision, read-only. A banner leads back to the
  latest.
- **Compare with latest** opens the Compare view against that revision.
- **Branch…** copies the scenario as it was at that revision into a new
  scenario, to try another repair without touching this one.

**Undo** and **Redo** (Ctrl+Z, Ctrl+Shift+Z or Ctrl+Y) add a revision that
restores an earlier state, so nothing is ever lost and both survive a restart.
They are available when there is no draft.

---

## 9. Comparing

The **Compare** view sets a *before* timetable against the revision on
display. Pick any scenario and revision as *before*. It starts at the
scenario's origin for a branch, otherwise at the first revision.

| Item | Content |
|---|---|
| Conflicts | Resolved and new conflicts, and those that persist |
| Destination delay | Change in arrival time at each train's destination, in total and per train |
| Passenger arrival delay | Arrivals at passenger stops that became later |
| Call changes | Each changed call with its arrival and departure deltas, track and activity |
| Scenario changes | Added, removed and changed trains, disruptions and infrastructure |

*Show "before" in the time–distance diagram* draws the before timetable as
grey dashed lines under the current one. **Download comparison report** saves
a printable HTML report with the comparison.

---

## 10. Exporting and importing times

**Export** saves the revision on display:

| Export | Content |
|---|---|
| Report (HTML) | Printable: verdict, conflicts, findings and timetable |
| Timetable (CSV) | One row per call, for spreadsheets |
| Scenario (JSON) | The full scenario document, which can be imported again |

**Import times…** reads a timetable CSV, for example an exported one with
times changed in a spreadsheet. Every call whose times differ becomes a change
in the draft, to review and apply like any other. A file with problems is
refused with the row and column of each one. [exchange.md](exchange.md)
describes the formats.

---

## 11. Working safely

- **Two windows or the command line.** If the scenario changes elsewhere while
  you have a draft, your draft is set aside, not applied to a timetable you
  have not seen. A banner offers to **Review** it on the latest revision or
  discard it.
- **Lost connection.** If the server cannot confirm whether a change was
  saved, the workbench locks editing, reloads the history and works out
  whether the change was saved before you can continue.
- **Restarting.** The store file holds everything; reopening it restores all
  scenarios, revisions, undo and redo.

---

## 12. Keyboard shortcuts

| Key | Action |
|---|---|
| Ctrl+Enter | Apply the draft |
| Ctrl+Z / Ctrl+Shift+Z or Ctrl+Y | Undo / redo |
| ←/→, Shift+←/→ | Nudge the selected time by 10 s / 60 s |
| Alt+←/→, Alt+Shift+←/→ | Shift the selected train by 10 s / 60 s |
| Escape | Clear the selection |
