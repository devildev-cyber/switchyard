import { useEffect, useMemo, useState } from "react";
import type { TimeDistanceView } from "./api/model";
import {
  useDocument,
  useOccupation,
  useScenarios,
  useTimeDistance,
  useValidation,
} from "./api/queries";
import { CompareView, defaultCompareBase } from "./components/CompareView";
import { DisruptionsPanel } from "./components/DisruptionsPanel";
import { DraftBar } from "./components/DraftBar";
import { IssuesPanel } from "./components/IssuesPanel";
import { Notices } from "./components/Notices";
import { Occupation } from "./components/Occupation";
import { HistoryPanel, ScenarioDialog } from "./components/ScenarioPanel";
import { Schematic } from "./components/Schematic";
import { TimeDistance } from "./components/TimeDistance";
import { TopBar } from "./components/TopBar";
import { TrainPanel } from "./components/TrainPanel";
import { useWorkbench } from "./state/controller";
import type { Operation } from "./state/draft";
import type { SidePanel } from "./state/workbench";

const PANELS: [SidePanel, string][] = [
  ["issues", "Issues"],
  ["train", "Train"],
  ["disruptions", "Disruptions"],
  ["history", "History"],
];

/** The trains a draft changes, drawn highlighted with their current lines as ghosts. */
function touchedTrains(operations: readonly Operation[]): Set<string> {
  const trains = new Set<string>();
  for (const op of operations) {
    if ("train" in op && typeof op.train === "string") {
      trains.add(op.train);
    } else if (op.op === "put_disruption" && op.disruption.kind === "delay") {
      trains.add(op.disruption.train);
    }
  }
  return trains;
}

function scenarioFromHash(): number | null {
  const value = new URLSearchParams(window.location.hash.slice(1)).get("scenario");
  return value !== null && /^\d+$/.test(value) ? Number(value) : null;
}

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName))
  );
}

export function App() {
  const scenarios = useScenarios();
  const wb = useWorkbench();
  const { state, dispatch, rev, preview, draft, history } = wb;
  const sid = state.scenarioId;
  const [dialog, setDialog] = useState(false);
  const list = useMemo(() => scenarios.data ?? [], [scenarios.data]);

  // Open the scenario named in the address, or else the most recent one.
  useEffect(() => {
    if (scenarios.data === undefined || scenarios.data.length === 0) {
      return;
    }
    if (sid !== null && scenarios.data.some((s) => s.id === sid)) {
      return;
    }
    const wanted = scenarioFromHash();
    const pick =
      scenarios.data.find((s) => s.id === wanted) ??
      scenarios.data.reduce((a, b) => (b.id > a.id ? b : a));
    dispatch({ type: "open-scenario", sid: pick.id });
  }, [scenarios.data, sid, dispatch]);

  useEffect(() => {
    if (sid !== null) {
      window.history.replaceState(null, "", `#scenario=${sid}`);
    }
  }, [sid]);

  const documentQuery = useDocument(sid, rev);
  const validation = useValidation(sid, rev);
  const doc = documentQuery.data;

  // Follow the scenario's first corridor until the planner picks one.
  const corridors = useMemo(() => Object.keys(doc?.infrastructure.corridors ?? {}).sort(), [doc]);
  useEffect(() => {
    if (doc !== undefined && (state.corridor === null || !corridors.includes(state.corridor))) {
      dispatch({ type: "set-corridor", corridor: corridors[0] ?? null });
    }
  }, [doc, corridors, state.corridor, dispatch]);

  const previewing = state.viewRev === null && draft.operations.length > 0 && preview.result !== null;
  const report = previewing && preview.result !== null ? preview.result.validation : (validation.data ?? null);
  const shownVerdict = validation.data?.verdict ?? null;
  const touched = useMemo(() => touchedTrains(draft.operations), [draft.operations]);

  const timeDistance = useTimeDistance(sid, rev, state.corridor);
  const occupation = useOccupation(sid, rev, state.occupationKind, state.occupationLocation);
  const info = history?.scenario;
  const compareBase =
    state.compareBase ?? (info !== undefined && rev !== null ? defaultCompareBase(info, rev) : null);
  const overlay = useTimeDistance(
    state.overlay ? (compareBase?.sid ?? null) : null,
    compareBase?.rev ?? null,
    state.corridor,
  );

  const tdShown = previewing ? (preview.result?.time_distance ?? timeDistance.data) : timeDistance.data;
  const occShown = previewing ? (preview.result?.occupation ?? occupation.data) : occupation.data;
  const tdBase: TimeDistanceView | null = useMemo(() => {
    if (state.overlay && overlay.data !== undefined) {
      return overlay.data;
    }
    if (previewing && timeDistance.data !== undefined) {
      return { ...timeDistance.data, trains: timeDistance.data.trains.filter((t) => touched.has(t.train)) };
    }
    return null;
  }, [state.overlay, overlay.data, previewing, timeDistance.data, touched]);

  // The schematic draws disruptions from the document; with a draft it shows the
  // disruptions the draft would leave, to match the previewed report.
  const schematicDocument = useMemo(() => {
    if (doc === undefined || !previewing) {
      return doc;
    }
    let disruptions = { ...doc.disruptions };
    for (const op of draft.operations) {
      if (op.op === "put_disruption") {
        disruptions[op.id] = op.disruption;
      } else if (op.op === "remove_disruption") {
        disruptions = Object.fromEntries(Object.entries(disruptions).filter(([id]) => id !== op.id));
      }
    }
    return { ...doc, disruptions };
  }, [doc, previewing, draft.operations]);

  const categories = useMemo(() => {
    const result: Record<string, string> = {};
    for (const [id, train] of Object.entries(doc?.trains ?? {})) {
      result[id] = `cat-${train.category}`;
    }
    return result;
  }, [doc]);

  const occupationLocations = useMemo(() => {
    const infra = doc?.infrastructure;
    if (infra === undefined) {
      return [];
    }
    const withTracks = new Set(Object.values(infra.station_tracks).map((t) => t.location));
    return [...withTracks]
      .map((id) => [id, infra.locations[id]?.name ?? id] as const)
      .sort((a, b) => a[1].localeCompare(b[1]));
  }, [doc]);

  // Keyboard shortcuts that do not interfere with typing.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const mod = event.ctrlKey || event.metaKey;
      if (mod && event.key === "Enter") {
        event.preventDefault();
        if (wb.previewCurrent && wb.editable) {
          void wb.commit();
        }
        return;
      }
      if (isTyping(event.target)) {
        return;
      }
      const quiet = draft.operations.length === 0 && state.viewRev === null && wb.locked === null && !wb.busy;
      if (mod && !event.shiftKey && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (quiet && info?.undo.available === true) {
          void wb.undo();
        }
      } else if (mod && (event.key.toLowerCase() === "y" || (event.shiftKey && event.key.toLowerCase() === "z"))) {
        event.preventDefault();
        if (quiet && info?.redo.available === true) {
          void wb.redo();
        }
      } else if (event.key === "Escape") {
        dispatch({ type: "clear-selection" });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [wb, draft.operations.length, state.viewRev, info, dispatch]);

  if (scenarios.isError) {
    return (
      <div className="fatal">
        <h1>Switchyard</h1>
        <p>The Switchyard server cannot be reached. Start it with <code>switchyard serve</code> and reload this page.</p>
      </div>
    );
  }

  const noScenarios = scenarios.data !== undefined && scenarios.data.length === 0;

  return (
    <div className="app">
      <TopBar scenarios={list} verdict={shownVerdict} onScenarios={() => setDialog(true)} />
      {state.viewRev !== null && (
        <div className="banner old-revision" role="status">
          You are viewing revision {state.viewRev}, which is read-only.
          <button type="button" onClick={() => dispatch({ type: "view-revision", rev: null })}>
            Back to the latest revision
          </button>
        </div>
      )}
      <div className="workspace">
        <main className="main-view">
          {state.mainView === "time-distance" && (
            <>
              <div className="toolbar">
                <label>
                  Corridor
                  <select
                    value={state.corridor ?? ""}
                    onChange={(e) => dispatch({ type: "set-corridor", corridor: e.target.value })}
                  >
                    {corridors.map((id) => (
                      <option key={id} value={id}>
                        {doc?.infrastructure.corridors[id]?.name ?? id}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="check">
                  <input type="checkbox" checked={state.showBlocks} onChange={() => dispatch({ type: "toggle-blocks" })} />
                  Blocking times of all trains
                </label>
                <label className="check">
                  <input type="checkbox" checked={state.overlay} onChange={() => dispatch({ type: "toggle-overlay" })} />
                  Compare overlay
                </label>
                <button type="button" onClick={() => dispatch({ type: "set-window", window: null })}>
                  Fit
                </button>
                <span className="hint">
                  Wheel to zoom · drag the background to pan · select a train, then drag its time handles (Shift moves
                  the whole train)
                </span>
              </div>
              {tdShown !== undefined ? (
                <TimeDistance view={tdShown} base={tdBase} updating={preview.status === "pending"} touched={touched} />
              ) : (
                <div className="loading">Loading the diagram…</div>
              )}
            </>
          )}
          {state.mainView === "occupation" && (
            <>
              <div className="toolbar">
                <label>
                  Resources
                  <select
                    value={state.occupationKind}
                    onChange={(e) =>
                      dispatch({
                        type: "set-occupation",
                        kind: e.target.value as typeof state.occupationKind,
                        location: null,
                      })
                    }
                  >
                    <option value="station_track">Station tracks</option>
                    <option value="section">Sections</option>
                    <option value="zone">Conflict zones</option>
                  </select>
                </label>
                {state.occupationKind === "station_track" && (
                  <label>
                    Station
                    <select
                      aria-label="Station"
                      value={state.occupationLocation ?? ""}
                      onChange={(e) =>
                        dispatch({ type: "set-occupation", kind: "station_track", location: e.target.value || null })
                      }
                    >
                      <option value="">All stations</option>
                      {occupationLocations.map(([id, name]) => (
                        <option key={id} value={id}>
                          {name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <button type="button" onClick={() => dispatch({ type: "set-window", window: null })}>
                  Fit
                </button>
                <span className="hint">Drag a platform visit onto another track of its station to reassign it</span>
              </div>
              {occShown !== undefined && doc !== undefined ? (
                <Occupation view={occShown} document={doc} categories={categories} />
              ) : (
                <div className="loading">Loading the occupation chart…</div>
              )}
            </>
          )}
          {state.mainView === "schematic" &&
            (schematicDocument !== undefined ? (
              <Schematic document={schematicDocument} report={report} />
            ) : (
              <div className="loading">Loading the network…</div>
            ))}
          {state.mainView === "compare" && <CompareView scenarios={list} />}
        </main>
        <aside className="side">
          <div className="side-tabs" role="tablist">
            {PANELS.map(([panel, label]) => (
              <button
                key={panel}
                type="button"
                role="tab"
                aria-selected={state.panel === panel}
                className={state.panel === panel ? "active" : ""}
                onClick={() => dispatch({ type: "set-panel", panel })}
              >
                {label}
                {panel === "issues" && report !== null && report.conflicts.length > 0 && (
                  <span className="count">{report.conflicts.length}</span>
                )}
              </button>
            ))}
          </div>
          <div className="side-body">
            {state.panel === "issues" && (
              <IssuesPanel report={report} comparison={previewing ? (preview.result?.comparison ?? null) : null} previewing={previewing} />
            )}
            {state.panel === "train" && doc !== undefined && <TrainPanel document={doc} />}
            {state.panel === "disruptions" && doc !== undefined && <DisruptionsPanel document={doc} />}
            {state.panel === "history" && <HistoryPanel />}
          </div>
        </aside>
      </div>
      <DraftBar />
      <Notices />
      {(dialog || noScenarios) && (
        <ScenarioDialog scenarios={list} closable={!noScenarios} onClose={() => setDialog(false)} />
      )}
    </div>
  );
}
