import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { embedRaw } from "../api/client";
import type { Revision, ScenarioInfo } from "../api/model";
import { api, keys } from "../api/queries";
import { useWorkbench } from "../state/controller";

function when(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const KIND_LABEL: Record<Revision["kind"], string> = {
  create: "Created",
  import: "Imported",
  branch: "Branched",
  edit: "Edit",
  undo: "Undo",
  redo: "Redo",
};

/** Create, import, rename and open scenarios. */
export function ScenarioDialog({
  scenarios,
  onClose,
  closable,
}: {
  scenarios: ScenarioInfo[];
  onClose: () => void;
  closable: boolean;
}) {
  const { state, dispatch, notifyProblem } = useWorkbench();
  const queryClient = useQueryClient();
  const [name, setName] = useState("Regional network");
  const [seed, setSeed] = useState(1);
  const [busy, setBusy] = useState(false);
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDivElement>(null);

  useEffect(() => {
    dialog.current?.querySelector<HTMLElement>("input, button")?.focus();
  }, []);

  const opened = async (sid: number, text: string) => {
    await queryClient.invalidateQueries({ queryKey: keys.scenarios });
    dispatch({ type: "open-scenario", sid });
    dispatch({ type: "notify", notice: { tone: "success", text } });
    onClose();
  };

  const createSample = async () => {
    setBusy(true);
    try {
      const commit = await api().call("POST /api/scenarios", {
        body: { name: name.trim() || "Regional network", source: { kind: "sample", generator: "regional", seed } },
      });
      await opened(commit.scenario_id, `Created “${name.trim() || "Regional network"}”`);
    } catch (error) {
      notifyProblem("Could not create the scenario", error);
    } finally {
      setBusy(false);
    }
  };

  const importFile = async (file: File) => {
    setBusy(true);
    try {
      const raw = new Uint8Array(await file.arrayBuffer());
      const title = file.name.replace(/\.json$/i, "").slice(0, 120) || "Imported scenario";
      // The file's bytes are sent unchanged, so the server parses exactly what is on disk.
      const body = embedRaw(
        `{"name":${JSON.stringify(title)},"source":{"kind":"document","document":`,
        raw,
        "}}",
      );
      const commit = await api().call("POST /api/scenarios", { rawBody: body });
      await opened(commit.scenario_id, `Imported ${file.name}`);
    } catch (error) {
      notifyProblem(`${file.name} was not imported`, error);
    } finally {
      setBusy(false);
    }
  };

  const rename = async () => {
    if (renaming === null || renaming.name.trim() === "") {
      return;
    }
    try {
      await api().call("PATCH /api/scenarios/{scenario_id}", {
        path: { scenario_id: renaming.id },
        body: { name: renaming.name.trim() },
      });
      await queryClient.invalidateQueries({ queryKey: keys.scenarios });
      await queryClient.invalidateQueries({ queryKey: keys.history(renaming.id) });
      setRenaming(null);
    } catch (error) {
      notifyProblem("Could not rename the scenario", error);
    }
  };

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => closable && e.target === e.currentTarget && onClose()}>
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="scenario-dialog-title"
        ref={dialog}
        onKeyDown={(e) => closable && e.key === "Escape" && onClose()}
      >
        <div className="dialog-head">
          <h2 id="scenario-dialog-title">{closable ? "Scenarios" : "Welcome to Switchyard"}</h2>
          {closable && (
            <button type="button" className="icon" aria-label="Close" onClick={onClose}>
              ×
            </button>
          )}
        </div>
        {!closable && (
          <p className="muted">
            Plan timetable changes around disruptions: inspect conflicts, retime trains, reassign platforms and compare
            the outcome before saving it. Start with a sample network or import a scenario file.
          </p>
        )}
        {scenarios.length > 0 && (
          <table className="scenario-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Revision</th>
                <th>Origin</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {scenarios.map((s) => (
                <tr key={s.id} className={s.id === state.scenarioId ? "current" : ""}>
                  <td>
                    {renaming?.id === s.id ? (
                      <form
                        className="inline-form"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void rename();
                        }}
                      >
                        <input
                          aria-label="New name"
                          value={renaming.name}
                          maxLength={200}
                          onChange={(e) => setRenaming({ id: s.id, name: e.target.value })}
                        />
                        <button type="submit">Save</button>
                        <button type="button" onClick={() => setRenaming(null)}>
                          Cancel
                        </button>
                      </form>
                    ) : (
                      <>
                        <strong>{s.name}</strong>
                        <div className="muted small">created {when(s.created_at)}</div>
                      </>
                    )}
                  </td>
                  <td>{s.head_rev}</td>
                  <td className="muted">
                    {s.origin === null
                      ? "—"
                      : `${scenarios.find((o) => o.id === s.origin?.scenario_id)?.name ?? `#${s.origin.scenario_id}`} r${s.origin.rev}`}
                  </td>
                  <td className="actions">
                    <button type="button" onClick={() => setRenaming({ id: s.id, name: s.name })}>
                      Rename
                    </button>
                    <button
                      type="button"
                      className="primary"
                      onClick={() => {
                        dispatch({ type: "open-scenario", sid: s.id });
                        onClose();
                      }}
                    >
                      Open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="dialog-columns">
          <section>
            <h3>New sample network</h3>
            <p className="muted small">
              A generated regional network with a main line, a branch and a full day of passenger and freight trains.
            </p>
            <label>
              Name
              <input aria-label="Scenario name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
            </label>
            <label>
              Seed
              <input type="number" min={0} max={1_000_000} value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
            </label>
            <button type="button" className="primary" disabled={busy} onClick={() => void createSample()}>
              Create
            </button>
          </section>
          <section>
            <h3>Import a scenario file</h3>
            <p className="muted small">
              A Switchyard scenario document (.json). It is checked strictly; nothing is changed or repaired on import.
            </p>
            <button type="button" disabled={busy} onClick={() => fileInput.current?.click()}>
              Choose file…
            </button>
            <input
              ref={fileInput}
              type="file"
              accept=".json,application/json"
              hidden
              data-testid="import-file"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file !== undefined) {
                  void importFile(file);
                }
              }}
            />
          </section>
        </div>
      </div>
    </div>
  );
}

/** The revisions of the open scenario, newest first. */
export function HistoryPanel() {
  const { state, dispatch, history, headRev, rev, notifyProblem } = useWorkbench();
  const queryClient = useQueryClient();
  const [branching, setBranching] = useState<{ rev: number; name: string } | null>(null);
  if (history === undefined) {
    return <p className="muted">Loading the history…</p>;
  }
  const sid = history.scenario.id;
  const revisions = [...history.revisions].reverse();

  const branch = async () => {
    if (branching === null) {
      return;
    }
    try {
      const commit = await api().call("POST /api/scenarios/{scenario_id}/branch", {
        path: { scenario_id: sid },
        body: { rev: branching.rev, name: branching.name.trim() || `${history.scenario.name} (branch)` },
      });
      await queryClient.invalidateQueries({ queryKey: keys.scenarios });
      setBranching(null);
      dispatch({ type: "open-scenario", sid: commit.scenario_id });
      dispatch({
        type: "notify",
        notice: { tone: "success", text: `Branched revision ${branching.rev} into a new scenario` },
      });
    } catch (error) {
      notifyProblem("Could not branch", error);
    }
  };

  return (
    <div className="history" data-testid="history">
      <div className="panel-head">
        <strong>{history.scenario.name}</strong>
        <span className="muted">{history.revisions.length} revisions</span>
      </div>
      {history.scenario.description !== "" && <p className="muted small">{history.scenario.description}</p>}
      <ol className="revision-list">
        {revisions.map((r) => {
          const isHead = r.rev === headRev;
          const shown = r.rev === rev;
          return (
            <li key={r.rev} className={`revision ${shown ? "shown" : ""}`} data-testid={`revision-${r.rev}`}>
              <div className="revision-head">
                <span className="rev-number">r{r.rev}</span>
                <span className={`kind kind-${r.kind}`}>{KIND_LABEL[r.kind]}</span>
                {isHead && <span className="tag">latest</span>}
                <span className="muted small when">{when(r.created_at)}</span>
              </div>
              <div className="revision-summary">{r.summary}</div>
              {r.operations !== null && (
                <div className="muted small">
                  {r.operations} change{r.operations === 1 ? "" : "s"}
                </div>
              )}
              <div className="revision-actions">
                {!shown && (
                  <button
                    type="button"
                    onClick={() => dispatch({ type: "view-revision", rev: isHead ? null : r.rev })}
                  >
                    {isHead ? "Back to latest" : "View"}
                  </button>
                )}
                {!isHead && (
                  <button
                    type="button"
                    onClick={() => {
                      dispatch({ type: "set-compare-base", base: { sid, rev: r.rev } });
                      dispatch({ type: "view-revision", rev: null });
                      dispatch({ type: "set-view", view: "compare" });
                    }}
                  >
                    Compare with latest
                  </button>
                )}
                <button type="button" onClick={() => setBranching({ rev: r.rev, name: `${history.scenario.name} from r${r.rev}` })}>
                  Branch…
                </button>
              </div>
              {branching?.rev === r.rev && (
                <form
                  className="inline-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void branch();
                  }}
                >
                  <input
                    aria-label="Branch name"
                    value={branching.name}
                    maxLength={200}
                    onChange={(e) => setBranching({ rev: r.rev, name: e.target.value })}
                  />
                  <button type="submit" className="primary">
                    Create branch
                  </button>
                  <button type="button" onClick={() => setBranching(null)}>
                    Cancel
                  </button>
                </form>
              )}
            </li>
          );
        })}
      </ol>
      {state.viewRev !== null && (
        <p className="note">Older revisions are read-only. Branch from one to continue planning from it.</p>
      )}
    </div>
  );
}
