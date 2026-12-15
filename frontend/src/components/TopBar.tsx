import { useRef, useState } from "react";
import { ApiError } from "../api/client";
import type { ScenarioInfo, Verdict } from "../api/model";
import { api } from "../api/queries";
import { useWorkbench } from "../state/controller";
import type { MainView } from "../state/workbench";
import { saveBlob, VerdictBadge } from "./common";

const VIEWS: [MainView, string][] = [
  ["time-distance", "Time–distance"],
  ["occupation", "Occupation"],
  ["schematic", "Network"],
  ["compare", "Compare"],
];

function exportUrl(sid: number, rev: number, ext: "json" | "csv" | "html"): string {
  return `/api/scenarios/${sid}/revisions/${rev}/export.${ext}`;
}

export function TopBar({
  scenarios,
  verdict,
  onScenarios,
}: {
  scenarios: ScenarioInfo[];
  verdict: Verdict | null;
  onScenarios: () => void;
}) {
  const { state, dispatch, history, headRev, rev, draft, busy, locked, undo, redo, notifyProblem } =
    useWorkbench();
  const sid = state.scenarioId;
  const info = history?.scenario;
  const [menu, setMenu] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const hasDraft = draft.operations.length > 0;
  const following = state.viewRev === null;
  const blockReason = hasDraft
    ? "Apply or discard the draft first"
    : !following
      ? "Return to the latest revision first"
      : locked !== null
        ? locked
        : "";
  const canUndo = info?.undo.available === true && blockReason === "" && !busy;
  const canRedo = info?.redo.available === true && blockReason === "" && !busy;

  const download = async (ext: "json" | "csv" | "html") => {
    setMenu(false);
    if (sid === null || rev === null) {
      return;
    }
    try {
      const blob = await api().download(exportUrl(sid, rev, ext));
      saveBlob(blob, `switchyard-${sid}-r${rev}.${ext}`);
    } catch (error) {
      notifyProblem("Export failed", error);
    }
  };

  const importRetime = async (file: File) => {
    if (sid === null || headRev === null) {
      return;
    }
    try {
      const csv = await file.text();
      const request = await api().call("POST /api/scenarios/{scenario_id}/retime", {
        path: { scenario_id: sid },
        body: { base_rev: headRev, label: `Retime from ${file.name}`.slice(0, 200), csv },
      });
      dispatch({ type: "add-operations", sid, ops: request.operations });
      if (draft.label === "") {
        dispatch({ type: "set-label", sid, label: request.label });
      }
      dispatch({
        type: "notify",
        notice: {
          tone: "info",
          text: `${request.operations.length} time change${request.operations.length === 1 ? "" : "s"} from ${file.name} added to the draft. Review the preview, then apply.`,
        },
      });
    } catch (error) {
      if (error instanceof ApiError && error.problem.type.endsWith(":retime-rejected")) {
        notifyProblem(`${file.name} was not imported`, error);
      } else {
        notifyProblem("Retime import failed", error);
      }
    }
  };

  return (
    <header className="topbar">
      <div className="brand" aria-label="Switchyard">
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path d="M3 18 L10 6 M8 18 L15 6 M13 18 L21 6" />
          <path d="M2 14 H22" className="rail" />
        </svg>
        <span>Switchyard</span>
      </div>
      <div className="scenario-picker">
        <select
          aria-label="Scenario"
          value={sid ?? ""}
          onChange={(e) => dispatch({ type: "open-scenario", sid: Number(e.target.value) })}
        >
          {sid === null && <option value="">No scenario</option>}
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <button type="button" onClick={onScenarios} title="Create, import, rename and branch scenarios">
          Scenarios…
        </button>
      </div>
      {info !== undefined && (
        <div className="rev-state" data-testid="revision">
          {following ? (
            <span className="rev">
              Revision <strong>{headRev}</strong>
            </span>
          ) : (
            <span className="rev old">
              Viewing revision <strong>{rev}</strong> of {headRev}
              <button type="button" className="link" onClick={() => dispatch({ type: "view-revision", rev: null })}>
                Back to latest
              </button>
            </span>
          )}
          <VerdictBadge verdict={verdict} />
        </div>
      )}
      <div className="history-buttons">
        <button
          type="button"
          onClick={() => void undo()}
          disabled={!canUndo}
          title={blockReason || (info?.undo.available ? `Undo to revision ${info.undo.target_rev}` : "Nothing to undo")}
        >
          ↶ Undo
        </button>
        <button
          type="button"
          onClick={() => void redo()}
          disabled={!canRedo}
          title={blockReason || (info?.redo.available ? `Redo revision ${info.redo.target_rev}` : "Nothing to redo")}
        >
          ↷ Redo
        </button>
      </div>
      <nav className="view-tabs" aria-label="Views">
        {VIEWS.map(([view, label]) => (
          <button
            key={view}
            type="button"
            className={state.mainView === view ? "active" : ""}
            aria-pressed={state.mainView === view}
            onClick={() => dispatch({ type: "set-view", view })}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="file-actions">
        <button
          type="button"
          disabled={sid === null || !following || locked !== null}
          onClick={() => fileInput.current?.click()}
          title="Import arrival and departure times from an edited timetable CSV"
        >
          Import times…
        </button>
        <input
          ref={fileInput}
          type="file"
          accept=".csv,text/csv"
          hidden
          data-testid="retime-file"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file !== undefined) {
              void importRetime(file);
            }
          }}
        />
        <div className="menu">
          <button type="button" disabled={sid === null || rev === null} onClick={() => setMenu(!menu)} aria-expanded={menu}>
            Export ▾
          </button>
          {menu && (
            <div className="menu-items" role="menu" onMouseLeave={() => setMenu(false)}>
              <button type="button" role="menuitem" onClick={() => void download("html")}>
                Report (HTML)
              </button>
              <button type="button" role="menuitem" onClick={() => void download("csv")}>
                Timetable (CSV)
              </button>
              <button type="button" role="menuitem" onClick={() => void download("json")}>
                Scenario (JSON)
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
