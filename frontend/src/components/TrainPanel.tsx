import { useMemo, useState } from "react";
import { type CallElement, isCall, type Scenario } from "../api/model";
import { usePathOptions, useTrackOptions } from "../api/queries";
import { useWorkbench } from "../state/controller";
import type { Operation } from "../state/draft";
import { formatTimetableTime } from "../time";
import { formatDelta, TimeInput } from "./common";

/** The times a draft sets for a call, if it does. */
function draftTimes(operations: Operation[], train: string, call: string) {
  let found: { arr: number | null; dep: number | null } | null = null;
  for (const op of operations) {
    if (op.op === "set_times" && op.train === train && op.call === call) {
      found = { arr: op.arr, dep: op.dep };
    }
  }
  return found;
}

function draftTrack(operations: Operation[], train: string, call: string): string | null {
  let found: string | null = null;
  for (const op of operations) {
    if (op.op === "set_track" && op.train === train && op.call === call) {
      found = op.track;
    }
  }
  return found;
}

function TrackCell({ train, call, track }: { train: string; call: CallElement; track: string }) {
  const { state, rev, editable, dispatch } = useWorkbench();
  const [open, setOpen] = useState(false);
  const options = useTrackOptions(open ? state.scenarioId : null, rev, train, call.id);
  const sid = state.scenarioId;
  const list = options.data ?? [];
  return (
    <select
      aria-label={`Track for ${call.id}`}
      value={track}
      disabled={!editable}
      onFocus={() => setOpen(true)}
      onMouseDown={() => setOpen(true)}
      onChange={(e) => {
        if (sid !== null) {
          dispatch({ type: "add-operation", sid, op: { op: "set_track", train, call: call.id, track: e.target.value } });
        }
      }}
    >
      {list.length === 0 && <option value={track}>{track}</option>}
      {list.map((o) => {
        const problems = [
          o.connected_before && o.connected_after ? null : "not connected",
          o.direction_permitted ? null : "direction",
          o.length_ok ? null : "too short",
          o.platform_ok === false ? "platform" : null,
        ].filter((p) => p !== null);
        return (
          <option key={o.track} value={o.track}>
            {`${o.suitable ? "✓" : "✗"} ${o.label} (${o.track})${problems.length > 0 ? ` — ${problems.join(", ")}` : ""}`}
          </option>
        );
      })}
    </select>
  );
}

function Reroute({ train, calls }: { train: string; calls: CallElement[] }) {
  const { state, rev, editable, dispatch } = useWorkbench();
  const sid = state.scenarioId;
  const [from, setFrom] = useState(calls[0]?.id ?? "");
  const [to, setTo] = useState(calls[calls.length - 1]?.id ?? "");
  const [asked, setAsked] = useState(false);
  const options = usePathOptions(asked ? sid : null, rev, train, from, to);
  return (
    <section className="subsection">
      <h3>Route alternatives</h3>
      <div className="form-row">
        <label>
          From
          <select value={from} onChange={(e) => { setFrom(e.target.value); setAsked(false); }}>
            {calls.map((c) => <option key={c.id} value={c.id}>{c.id}</option>)}
          </select>
        </label>
        <label>
          to
          <select value={to} onChange={(e) => { setTo(e.target.value); setAsked(false); }}>
            {calls.map((c) => <option key={c.id} value={c.id}>{c.id}</option>)}
          </select>
        </label>
        <button type="button" onClick={() => setAsked(true)}>Find routes</button>
      </div>
      {asked && options.isError && <p className="error-text">{options.error.message}</p>}
      {asked && options.data !== undefined && options.data.length === 0 && (
        <p className="muted">No route keeps every passenger stop between these calls.</p>
      )}
      <ul className="route-list">
        {options.data?.map((o, i) => (
          <li key={i} className={o.current ? "current" : ""}>
            <div>
              <strong>{o.via.join(" · ")}</strong>
              <span className="muted">
                {" "}
                {o.sections} sections · needs {formatDelta(o.minimum_running_s).replace("+", "")} of{" "}
                {formatDelta(o.available_s).replace("+", "")}
                {o.fits ? "" : " · too slow for the times"}
                {o.stops.length > 0 ? ` · keeps ${o.stops.join(", ")}` : ""}
              </span>
            </div>
            {o.current ? (
              <span className="tag">current</span>
            ) : (
              <button
                type="button"
                disabled={!editable || sid === null}
                onClick={() =>
                  sid !== null &&
                  dispatch({
                    type: "add-operation",
                    sid,
                    op: { op: "replace_segment", train, from_call: from, to_call: to, elements: o.elements },
                  })
                }
              >
                Use
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function DelayForm({ train, calls, document }: { train: string; calls: CallElement[]; document: Scenario }) {
  const { state, editable, dispatch, draft } = useWorkbench();
  const sid = state.scenarioId;
  const first = calls.find((c) => c.dep !== null) ?? calls[0];
  const [call, setCall] = useState(first?.id ?? "");
  const [event, setEvent] = useState<"arr" | "dep">("dep");
  const [minutes, setMinutes] = useState(5);
  const [shift, setShift] = useState(true);
  const target = calls.find((c) => c.id === call);
  const time = target === undefined ? null : event === "arr" ? target.arr : target.dep;
  const apply = () => {
    if (sid === null || time === null || target === undefined || minutes <= 0) {
      return;
    }
    const taken = new Set([
      ...Object.keys(document.disruptions),
      ...draft.operations.flatMap((o) => (o.op === "put_disruption" ? [o.id] : [])),
    ]);
    let n = 1;
    while (taken.has(`delay-${train}-${n}`)) {
      n += 1;
    }
    const ops: Operation[] = [
      {
        op: "put_disruption",
        id: `delay-${train}-${n}`,
        disruption: { kind: "delay", train, call, event, not_before: time + minutes * 60 },
      },
    ];
    if (shift) {
      ops.push({ op: "shift", train, from_call: call, from_event: event, delta_s: minutes * 60 });
    }
    dispatch({ type: "add-operations", sid, ops });
    if (draft.label === "") {
      dispatch({
        type: "set-label",
        sid,
        label: `${train} ${minutes} min late at ${call}${shift ? ", train shifted" : ""}`,
      });
    }
  };
  return (
    <section className="subsection">
      <h3>Inject a delay</h3>
      <div className="form-row">
        <select aria-label="Delayed call" value={call} onChange={(e) => setCall(e.target.value)}>
          {calls.map((c) => <option key={c.id} value={c.id}>{c.id}</option>)}
        </select>
        <select aria-label="Delayed event" value={event} onChange={(e) => setEvent(e.target.value as "arr" | "dep")}>
          <option value="dep">departure</option>
          <option value="arr">arrival</option>
        </select>
        <label>
          <input
            type="number"
            min={1}
            max={600}
            aria-label="Delay in minutes"
            value={minutes}
            onChange={(e) => setMinutes(Number(e.target.value))}
          />
          min
        </label>
      </div>
      <label className="check">
        <input type="checkbox" checked={shift} onChange={(e) => setShift(e.target.checked)} />
        Shift the rest of the train by the same amount
      </label>
      <p className="muted small">
        {time === null
          ? "This event has no stored time."
          : `Not before ${formatTimetableTime(time + minutes * 60)} (planned ${formatTimetableTime(time)}).`}
      </p>
      <button type="button" disabled={!editable || time === null} onClick={apply}>
        Add delay to draft
      </button>
    </section>
  );
}

export function TrainPanel({ document }: { document: Scenario }) {
  const { state, dispatch, editable, draft } = useWorkbench();
  const sid = state.scenarioId;
  const trainIds = useMemo(() => Object.keys(document.trains).sort(), [document]);
  const trainId = state.selection.train !== null && document.trains[state.selection.train] ? state.selection.train : null;
  const train = trainId === null ? undefined : document.trains[trainId];
  const infra = document.infrastructure;
  const calls = (train?.path ?? []).filter(isCall);
  const touchedByShift = draft.operations.some((o) => o.op === "shift" && o.train === trainId);
  const turnbacks = Object.entries(document.turnbacks).filter(
    ([, t]) => t.inbound === trainId || t.outbound === trainId,
  );

  return (
    <div className="train-panel" data-testid="train-panel">
      <div className="panel-head">
        <select
          aria-label="Train"
          value={trainId ?? ""}
          onChange={(e) => dispatch({ type: "select", selection: { train: e.target.value || null, call: null, event: null } })}
        >
          <option value="">Choose a train…</option>
          {trainIds.map((id) => (
            <option key={id} value={id}>
              {document.trains[id]?.headcode} · {id}
            </option>
          ))}
        </select>
      </div>
      {train === undefined || trainId === null ? (
        <p className="muted">Select a train in a diagram or choose one above.</p>
      ) : (
        <>
          <p className="muted small">
            {train.category} · {document.stock_types[train.stock]?.name ?? train.stock}
            {turnbacks.map(([id, t]) => ` · turnback ${id}: ${t.inbound} → ${t.outbound}`)}
          </p>
          {touchedByShift && <p className="note">The draft shifts this train; the times below are before the shift.</p>}
          <table className="calls">
            <thead>
              <tr>
                <th>Call</th>
                <th>Station</th>
                <th>Track</th>
                <th>Arr</th>
                <th>Dep</th>
              </tr>
            </thead>
            <tbody>
              {calls.map((call) => {
                const pending = draftTimes(draft.operations, trainId, call.id);
                const track = draftTrack(draft.operations, trainId, call.id) ?? call.track;
                const location = infra.station_tracks[call.track]?.location ?? "";
                const setTimes = (arr: number | null, dep: number | null) =>
                  sid !== null &&
                  dispatch({ type: "add-operation", sid, op: { op: "set_times", train: trainId, call: call.id, arr, dep } });
                const arr = pending?.arr ?? call.arr;
                const dep = pending?.dep ?? call.dep;
                return (
                  <tr
                    key={call.id}
                    className={state.selection.call === call.id ? "selected" : ""}
                    onClick={() => dispatch({ type: "select", selection: { call: call.id } })}
                  >
                    <td>
                      {call.id}
                      <span className={`activity ${call.activity}`}>{call.activity === "passenger" ? "stop" : call.activity}</span>
                    </td>
                    <td>{infra.locations[location]?.name ?? location}</td>
                    <td>
                      <TrackCell train={trainId} call={call} track={track} />
                    </td>
                    <td>
                      <TimeInput
                        label={`Arrival at ${call.id}`}
                        value={arr}
                        changed={pending !== null && pending.arr !== call.arr}
                        disabled={!editable || call.arr === null}
                        onChange={(v) => setTimes(v, call.activity === "pass" ? v : dep)}
                      />
                    </td>
                    <td>
                      <TimeInput
                        label={`Departure from ${call.id}`}
                        value={dep}
                        changed={pending !== null && pending.dep !== call.dep}
                        disabled={!editable || call.dep === null || call.activity === "pass"}
                        onChange={(v) => setTimes(arr, v)}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="muted small">
            Times apply on Enter. In the time–distance diagram, drag a call's handle to retime it, Shift-drag
            to shift the train from there, or use ←/→ (Shift: 60 s) on a selected call.
          </p>
          <DelayForm train={trainId} calls={calls} document={document} />
          <Reroute key={trainId} train={trainId} calls={calls} />
        </>
      )}
    </div>
  );
}
