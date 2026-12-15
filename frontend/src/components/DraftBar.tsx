import { useWorkbench } from "../state/controller";
import { defaultLabel, describeOperation } from "../state/draft";
import { formatTimetableTime } from "../time";
import { formatDelta, VerdictBadge } from "./common";

export function DraftBar() {
  const {
    state,
    dispatch,
    draft,
    preview,
    previewCurrent,
    editable,
    busy,
    locked,
    commit,
    reload,
    headRev,
  } = useWorkbench();
  const sid = state.scenarioId;
  if (sid === null) {
    return null;
  }
  const aside = state.setAside[sid];
  const ops = draft.operations;

  return (
    <div className="draft-area">
      {locked !== null && (
        <div className="banner lock" role="status" data-testid="lock">
          <span className="spinner" aria-hidden="true" />
          <span>{locked}</span>
          <button type="button" onClick={() => void reload()}>
            Retry
          </button>
        </div>
      )}
      {aside !== undefined && (
        <div className="banner aside" role="status" data-testid="set-aside">
          <span>
            A draft of {aside.draft.operations.length} change{aside.draft.operations.length === 1 ? "" : "s"} made on
            revision {aside.baseRev} was set aside because the scenario is now at revision {headRev}.
          </span>
          <button
            type="button"
            disabled={ops.length > 0}
            title={ops.length > 0 ? "Apply or discard the current draft first" : "Preview it on the latest revision"}
            onClick={() => {
              dispatch({ type: "replace-draft", sid, draft: aside.draft });
              dispatch({ type: "set-aside", sid, value: null });
            }}
          >
            Review on revision {headRev}
          </button>
          <button type="button" onClick={() => dispatch({ type: "set-aside", sid, value: null })}>
            Discard it
          </button>
        </div>
      )}
      {ops.length > 0 && (
        <section className="draft-bar" aria-label="Draft" data-testid="draft">
          <div className="draft-ops">
            <span className="draft-title">Draft</span>
            {ops.map((op, i) => (
              <span className="chip" key={`${i}/${op.op}`} data-testid="draft-op">
                {describeOperation(op, formatTimetableTime)}
                <button
                  type="button"
                  className="icon"
                  aria-label="Remove this change"
                  disabled={busy || locked !== null}
                  onClick={() => dispatch({ type: "remove-operation", sid, index: i })}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
          <div className="draft-outcome" aria-live="polite">
            {preview.status === "pending" && <span className="muted">Checking the draft…</span>}
            {preview.status === "error" && preview.problem !== null && (
              <div className="draft-error" data-testid="draft-error">
                <strong>{preview.problem.detail}</strong>
                {preview.problem.errors.length > 0 && (
                  <ul>
                    {preview.problem.errors.slice(0, 6).map((e, i) => (
                      <li key={i}>{e.message}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {preview.result !== null && preview.status !== "error" && (
              <PreviewSummary />
            )}
          </div>
          <div className="draft-actions">
            <input
              aria-label="Change description"
              className="label-input"
              placeholder={defaultLabel(ops, formatTimetableTime)}
              value={draft.label}
              maxLength={200}
              onChange={(e) => dispatch({ type: "set-label", sid, label: e.target.value })}
            />
            <button type="button" disabled={busy || locked !== null} onClick={() => dispatch({ type: "discard-draft", sid })}>
              Discard
            </button>
            <button
              type="button"
              className="primary"
              data-testid="apply"
              disabled={!previewCurrent || !editable}
              title={
                state.viewRev !== null
                  ? "Return to the latest revision to apply"
                  : previewCurrent
                    ? "Save the draft as a new revision (Ctrl+Enter)"
                    : "Waiting for the preview of this draft"
              }
              onClick={() => void commit()}
            >
              {busy ? "Applying…" : "Apply"}
            </button>
          </div>
        </section>
      )}
    </div>
  );
}

function PreviewSummary() {
  const { preview } = useWorkbench();
  const result = preview.result;
  if (result === null) {
    return null;
  }
  const c = result.comparison;
  const delay = c.destination_delay;
  return (
    <div className={`preview-summary ${preview.status === "pending" ? "updating" : ""}`} data-testid="preview-summary">
      <VerdictBadge verdict={c.a.verdict} />
      <span aria-hidden="true">→</span>
      <VerdictBadge verdict={c.b.verdict} />
      <span>
        <strong>{c.conflicts.resolved.length}</strong> resolved · <strong>{c.conflicts.introduced.length}</strong> new ·{" "}
        {result.validation.conflicts.length} remaining
      </span>
      <span>
        destination delay {formatDelta(delay.total_s)} over {delay.trains_delayed} train{delay.trains_delayed === 1 ? "" : "s"}
      </span>
    </div>
  );
}
