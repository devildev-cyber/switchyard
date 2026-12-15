import type { Comparison, ConflictItem, ValidationReport } from "../api/model";
import { useWorkbench } from "../state/controller";
import { formatTimetableTime } from "../time";
import { VerdictBadge } from "./common";

function focusWindow(current: [number, number] | null, start: number, end: number): [number, number] {
  const span = current === null ? 7200 : current[1] - current[0];
  const mid = (start + end) / 2;
  return [Math.max(0, mid - span / 2), Math.max(0, mid - span / 2) + span];
}

export function IssuesPanel({
  report,
  comparison,
  previewing,
}: {
  report: ValidationReport | null;
  comparison: Comparison | null;
  previewing: boolean;
}) {
  const { state, dispatch } = useWorkbench();
  if (report === null) {
    return <p className="muted">Loading the validation report…</p>;
  }
  const introduced = new Set(comparison?.conflicts.introduced.map((c) => c.key) ?? []);
  const resolved = comparison?.conflicts.resolved ?? [];

  const selectConflict = (c: ConflictItem) => {
    dispatch({
      type: "select",
      selection: {
        conflict: c.key,
        train: c.second.train,
        call: null,
        event: null,
        resource: c.resource,
      },
    });
    dispatch({
      type: "set-window",
      window: focusWindow(state.window, c.first_interval[0] ?? 0, c.second_interval[1] ?? 0),
    });
  };

  return (
    <div className="issues" data-testid="issues">
      <div className="panel-head">
        <VerdictBadge verdict={report.verdict} />
        <span className="muted">
          {previewing ? "with the draft" : "this revision"} · {report.conflicts.length} conflicts ·{" "}
          {report.findings.length} findings · {report.coverage.length} unchecked
        </span>
      </div>
      {report.verdict === "FEASIBLE" && (
        <p className="ok-note">Every conflict, rule and coverage check passes.</p>
      )}
      {resolved.length > 0 && (
        <p className="resolved-note">
          The draft resolves {resolved.length} conflict{resolved.length === 1 ? "" : "s"}.
        </p>
      )}
      {report.conflicts.length > 0 && <h3>Conflicts</h3>}
      <ul className="issue-list">
        {report.conflicts.map((c) => (
          <li
            key={c.key}
            className={`issue conflict ${c.key === state.selection.conflict ? "selected" : ""}`}
            data-testid="conflict"
          >
            <button type="button" onClick={() => selectConflict(c)}>
              <span className="issue-title">
                {introduced.has(c.key) && <span className="tag new">new</span>}
                {c.kind.replaceAll("_", " ")} · {c.resource.id}
              </span>
              <span className="issue-text">{c.message}</span>
              <span className="issue-meta">
                {c.first.services.join("→")} {formatTimetableTime(c.first_interval[0] ?? 0)}–
                {formatTimetableTime(c.first_interval[1] ?? 0)} · {c.second.services.join("→")}{" "}
                {formatTimetableTime(c.second_interval[0] ?? 0)}–
                {formatTimetableTime(c.second_interval[1] ?? 0)} · needs {c.gap_s} s, short by{" "}
                <strong>{c.deficit_s} s</strong>
              </span>
            </button>
          </li>
        ))}
      </ul>
      {report.findings.length > 0 && <h3>Rule findings</h3>}
      <ul className="issue-list">
        {report.findings.map((f, i) => (
          <li key={`${f.code}/${f.train}/${f.position}/${i}`} className="issue finding" data-testid="finding">
            <button
              type="button"
              onClick={() =>
                dispatch({
                  type: "select",
                  selection: { train: f.train, call: null, event: null, conflict: null },
                })
              }
            >
              <span className="issue-title">{f.code.replaceAll("_", " ").toLowerCase()}</span>
              <span className="issue-text">{f.message}</span>
              <span className="issue-meta">
                {f.services.join("→")}
                {f.deficit !== null && (
                  <>
                    {" "}
                    · short by{" "}
                    <strong>
                      {f.deficit} {f.unit}
                    </strong>
                  </>
                )}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {report.coverage.length > 0 && <h3>Not fully checked</h3>}
      <ul className="issue-list">
        {report.coverage.map((c, i) => (
          <li key={`${c.code}/${c.train}/${c.position}/${i}`} className="issue coverage">
            <button
              type="button"
              onClick={() => dispatch({ type: "select", selection: { train: c.train, conflict: null } })}
            >
              <span className="issue-title">{c.code.replaceAll("_", " ").toLowerCase()}</span>
              <span className="issue-text">{c.message}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
