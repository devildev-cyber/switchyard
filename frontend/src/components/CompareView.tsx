import { useState } from "react";
import type { Comparison, ScenarioInfo } from "../api/model";
import { api, useComparison, useHistory } from "../api/queries";
import { useWorkbench } from "../state/controller";
import { saveBlob, formatDelta, VerdictBadge } from "./common";

type End = { sid: number; rev: number };

export function defaultCompareBase(info: ScenarioInfo, rev: number): End {
  if (info.origin !== null) {
    return { sid: info.origin.scenario_id, rev: info.origin.rev };
  }
  return { sid: info.id, rev: rev > 1 ? 1 : rev };
}

function Kpi({ label, value, detail, tone }: { label: string; value: string; detail?: string | undefined; tone?: "good" | "bad" | undefined }) {
  return (
    <div className={`kpi ${tone ?? ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {detail !== undefined && <div className="kpi-detail">{detail}</div>}
    </div>
  );
}

function changeList(title: string, items: string[]) {
  return items.length === 0 ? null : (
    <div className="entity-change">
      <span className="muted">{title}</span> {items.join(", ")}
    </div>
  );
}

function EntitySection({ c }: { c: Comparison }) {
  const rows: [string, { added: string[]; removed: string[]; changed: string[] }][] = [
    ["Disruptions", c.disruptions],
    ...Object.entries(c.infrastructure).map(
      ([kind, changes]) => [kind.replaceAll("_", " "), changes] as [string, typeof changes],
    ),
    ["Stock types", c.stock_types],
    ["Turnbacks", c.turnbacks],
  ];
  const visible = rows.filter(([, ch]) => ch.added.length + ch.removed.length + ch.changed.length > 0);
  const trains = c.trains;
  const trainChanges = trains.added.length + trains.removed.length + trains.path_changed.length + trains.changed.length;
  if (visible.length === 0 && trainChanges === 0) {
    return <p className="muted">The scenarios have the same trains, infrastructure and disruptions.</p>;
  }
  return (
    <div className="entities">
      {trainChanges > 0 && (
        <div className="entity">
          <h4>Trains</h4>
          {changeList("added", trains.added)}
          {changeList("removed", trains.removed)}
          {changeList("rerouted", trains.path_changed)}
          {changeList("retimed or changed", trains.changed)}
        </div>
      )}
      {visible.map(([name, ch]) => (
        <div className="entity" key={name}>
          <h4>{name.charAt(0).toUpperCase() + name.slice(1)}</h4>
          {changeList("added", ch.added)}
          {changeList("removed", ch.removed)}
          {changeList("changed", ch.changed)}
        </div>
      ))}
    </div>
  );
}

export function CompareView({ scenarios }: { scenarios: ScenarioInfo[] }) {
  const { state, dispatch, history, rev, notifyProblem } = useWorkbench();
  const sid = state.scenarioId;
  const info = history?.scenario;
  const base: End | null =
    state.compareBase ?? (info !== undefined && rev !== null ? defaultCompareBase(info, rev) : null);
  const target: End | null = sid !== null && rev !== null ? { sid, rev } : null;
  const baseHistory = useHistory(base?.sid ?? null);
  const comparison = useComparison(base, target);
  const [showAllCalls, setShowAllCalls] = useState(false);

  if (info === undefined || base === null || target === null) {
    return <p className="muted pad">Open a scenario to compare it.</p>;
  }
  const baseName = scenarios.find((s) => s.id === base.sid)?.name ?? `#${base.sid}`;
  const baseRevs = baseHistory.data?.revisions.map((r) => r.rev) ?? [base.rev];

  const downloadReport = async () => {
    try {
      const blob = await api().download(
        `/api/scenarios/${target.sid}/revisions/${target.rev}/export.html?compare_scenario=${base.sid}&compare_rev=${base.rev}`,
      );
      saveBlob(blob, `switchyard-${target.sid}-r${target.rev}-vs-${base.sid}-r${base.rev}.html`);
    } catch (error) {
      notifyProblem("Export failed", error);
    }
  };

  const c = comparison.data;
  const perTrain = c === undefined ? [] : [...c.destination_delay.per_train].sort((a, b) => b.delta_s - a.delta_s);
  const calls = c?.calls ?? [];
  const shownCalls = showAllCalls ? calls : calls.slice(0, 40);

  return (
    <div className="compare pad" data-testid="compare">
      <div className="compare-ends">
        <div className="compare-end">
          <span className="muted small">Before</span>
          <div className="form-row">
            <select
              aria-label="Comparison base scenario"
              value={base.sid}
              onChange={(e) => {
                const other = scenarios.find((s) => s.id === Number(e.target.value));
                if (other !== undefined) {
                  dispatch({ type: "set-compare-base", base: { sid: other.id, rev: other.head_rev } });
                }
              }}
            >
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Comparison base revision"
              value={base.rev}
              onChange={(e) => dispatch({ type: "set-compare-base", base: { sid: base.sid, rev: Number(e.target.value) } })}
            >
              {baseRevs.map((r) => (
                <option key={r} value={r}>
                  revision {r}
                </option>
              ))}
            </select>
          </div>
          {c !== undefined && <VerdictBadge verdict={c.a.verdict} />}
        </div>
        <div className="compare-arrow" aria-hidden="true">
          →
        </div>
        <div className="compare-end">
          <span className="muted small">After</span>
          <div className="compare-target">
            <strong>{info.name}</strong> revision {target.rev}
          </div>
          {c !== undefined && <VerdictBadge verdict={c.b.verdict} />}
        </div>
        <div className="compare-tools">
          <label className="check">
            <input type="checkbox" checked={state.overlay} onChange={() => dispatch({ type: "toggle-overlay" })} />
            Show “before” in the time–distance diagram
          </label>
          <button type="button" onClick={() => void downloadReport()}>
            Download comparison report
          </button>
        </div>
      </div>
      {comparison.isError && <p className="error-text">The comparison could not be computed.</p>}
      {c === undefined && !comparison.isError && <p className="muted">Comparing {baseName} r{base.rev}…</p>}
      {c !== undefined && (
        <>
          <div className="kpis" data-testid="kpis">
            <Kpi
              label="Conflicts"
              value={`${c.conflicts.resolved.length} resolved · ${c.conflicts.introduced.length} new`}
              detail={`${c.conflicts.persisting.length} unchanged keys persist`}
              tone={c.conflicts.introduced.length > 0 ? "bad" : c.conflicts.resolved.length > 0 ? "good" : undefined}
            />
            <Kpi
              label="Destination delay"
              value={formatDelta(c.destination_delay.total_s)}
              detail={`${c.destination_delay.trains_delayed} trains late · max ${formatDelta(c.destination_delay.max_s)}`}
              tone={c.destination_delay.total_s > 0 ? "bad" : c.destination_delay.total_s < 0 ? "good" : undefined}
            />
            <Kpi
              label="Passenger arrival delay"
              value={formatDelta(c.passenger_arrival_delay.total_s)}
              detail={`${c.passenger_arrival_delay.calls_delayed} stops later · max ${formatDelta(c.passenger_arrival_delay.max_s)}`}
              tone={c.passenger_arrival_delay.total_s > 0 ? "bad" : undefined}
            />
            <Kpi
              label="Calls changed"
              value={String(c.calls.length)}
              detail={`${c.trains.changed.length + c.trains.path_changed.length} trains changed`}
            />
          </div>
          <div className="compare-grid">
            <section>
              <h3>Conflict changes</h3>
              {c.conflicts.resolved.length + c.conflicts.introduced.length + c.conflicts.persisting.length === 0 && (
                <p className="muted">No conflicts on either side.</p>
              )}
              <ul className="plain-list">
                {c.conflicts.resolved.map((x) => (
                  <li key={`r/${x.key}`}>
                    <span className="tag good">resolved</span> {x.kind.replaceAll("_", " ")} <code>{x.key}</code>
                  </li>
                ))}
                {c.conflicts.introduced.map((x) => (
                  <li key={`i/${x.key}`}>
                    <span className="tag new">new</span> {x.kind.replaceAll("_", " ")} <code>{x.key}</code>
                  </li>
                ))}
                {c.conflicts.persisting.map((x) => (
                  <li key={`p/${x.key}`}>
                    <span className="tag">persists</span> {x.kind.replaceAll("_", " ")} <code>{x.key}</code>
                    {x.deficit_delta_s !== 0 && <span className="muted"> · shortfall {formatDelta(x.deficit_delta_s)}</span>}
                  </li>
                ))}
              </ul>
              <h3>Scenario changes</h3>
              <EntitySection c={c} />
            </section>
            <section>
              <h3>Destination delay by train</h3>
              {perTrain.length === 0 ? (
                <p className="muted">No train reaches its destination at a different time.</p>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Train</th>
                      <th className="num">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {perTrain.map((t) => (
                      <tr key={t.train}>
                        <td>
                          <button
                            type="button"
                            className="link"
                            onClick={() => {
                              dispatch({ type: "select", selection: { train: t.train, call: null, event: null } });
                              dispatch({ type: "set-panel", panel: "train" });
                            }}
                          >
                            {t.train}
                          </button>
                        </td>
                        <td className={`num ${t.delta_s > 0 ? "late" : "early"}`}>{formatDelta(t.delta_s)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <h3>Call changes</h3>
              {calls.length === 0 ? (
                <p className="muted">No call changed.</p>
              ) : (
                <table className="data-table" data-testid="call-changes">
                  <thead>
                    <tr>
                      <th>Train</th>
                      <th>Call</th>
                      <th className="num">Arr</th>
                      <th className="num">Dep</th>
                      <th>Track / activity</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shownCalls.map((x) => (
                      <tr key={`${x.train}/${x.call}`}>
                        <td>{x.train}</td>
                        <td>{x.call}</td>
                        {"added" in x ? (
                          <td colSpan={3} className="muted">
                            added
                          </td>
                        ) : "removed" in x ? (
                          <td colSpan={3} className="muted">
                            removed
                          </td>
                        ) : (
                          <>
                            <td className="num">{x.arr_delta_s === null ? "" : formatDelta(x.arr_delta_s)}</td>
                            <td className="num">{x.dep_delta_s === null ? "" : formatDelta(x.dep_delta_s)}</td>
                            <td>
                              {x.track !== null && `${x.track[0]} → ${x.track[1]}`}
                              {x.track !== null && x.activity !== null && " · "}
                              {x.activity !== null && `${x.activity[0]} → ${x.activity[1]}`}
                            </td>
                          </>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {calls.length > shownCalls.length && (
                <button type="button" className="link" onClick={() => setShowAllCalls(true)}>
                  Show all {calls.length} call changes
                </button>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
