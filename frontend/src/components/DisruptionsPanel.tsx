import { useMemo, useState } from "react";
import { type Disruption, isCall, type ResourceKind, type Scenario } from "../api/model";
import { useWorkbench } from "../state/controller";
import { formatTimetableTime } from "../time";
import { TimeInput } from "./common";

type Kind = Disruption["kind"];

function describe(d: Disruption, document: Scenario): string {
  const t = formatTimetableTime;
  if (d.kind === "closure") {
    const infra = document.infrastructure;
    const label =
      d.resource.kind === "section"
        ? infra.sections[d.resource.id]?.label
        : d.resource.kind === "station_track"
          ? `${infra.locations[infra.station_tracks[d.resource.id]?.location ?? ""]?.name ?? ""} ${infra.station_tracks[d.resource.id]?.label ?? ""}`
          : infra.zones[d.resource.id]?.label;
    return `Closed: ${label ?? d.resource.id} (${d.resource.id}), ${t(d.window.start)}–${t(d.window.end)}`;
  }
  if (d.kind === "speed_restriction") {
    return `${d.speed_kmh} km/h on ${document.infrastructure.sections[d.section]?.label ?? d.section}, ${t(d.window.start)}–${t(d.window.end)}${d.extra_s > 0 ? `, +${d.extra_s} s` : ""}`;
  }
  return `Delay: ${d.train} ${d.call} ${d.event === "arr" ? "arrival" : "departure"} not before ${t(d.not_before)}`;
}

export function DisruptionsPanel({ document }: { document: Scenario }) {
  const { state, editable, dispatch, draft } = useWorkbench();
  const sid = state.scenarioId;
  const infra = document.infrastructure;
  const picked = state.selection.resource;
  const [kind, setKind] = useState<Kind>("closure");
  const [resourceKind, setResourceKind] = useState<ResourceKind>(picked?.kind ?? "section");
  const [resource, setResource] = useState(picked?.id ?? "");
  const [start, setStart] = useState<number | null>(document.horizon.start + 6 * 3600);
  const [end, setEnd] = useState<number | null>(document.horizon.start + 8 * 3600);
  const [speed, setSpeed] = useState(40);
  const [extra, setExtra] = useState(0);
  const [train, setTrain] = useState(Object.keys(document.trains).sort()[0] ?? "");
  const [call, setCall] = useState("");
  const [event, setEvent] = useState<"arr" | "dep">("dep");
  const [notBefore, setNotBefore] = useState<number | null>(null);

  // A resource picked in the schematic or a diagram fills the form.
  const [lastPicked, setLastPicked] = useState(picked);
  if (picked !== lastPicked) {
    setLastPicked(picked);
    if (picked !== null) {
      setResourceKind(picked.kind);
      setResource(picked.id);
      if (picked.kind !== "section") {
        setKind("closure");
      }
    }
  }

  const resources = useMemo(() => {
    const source =
      resourceKind === "section"
        ? Object.entries(infra.sections).map(([id, s]) => [id, s.label] as const)
        : resourceKind === "station_track"
          ? Object.entries(infra.station_tracks).map(
              ([id, t]) => [id, `${infra.locations[t.location]?.name ?? t.location} ${t.label}`] as const,
            )
          : Object.entries(infra.zones).map(([id, z]) => [id, z.label] as const);
    return [...source].sort(([a], [b]) => (a < b ? -1 : 1));
  }, [infra, resourceKind]);
  const sections = useMemo(
    () => Object.entries(infra.sections).sort(([a], [b]) => (a < b ? -1 : 1)),
    [infra],
  );
  const trainCalls = (document.trains[train]?.path ?? []).filter(isCall);

  const pending = new Map<string, "put" | "remove">();
  for (const op of draft.operations) {
    if (op.op === "put_disruption") {
      pending.set(op.id, "put");
    } else if (op.op === "remove_disruption") {
      pending.set(op.id, "remove");
    }
  }

  const freeId = (prefix: string) => {
    const taken = new Set([...Object.keys(document.disruptions), ...pending.keys()]);
    let n = 1;
    while (taken.has(`${prefix}${n}`)) {
      n += 1;
    }
    return `${prefix}${n}`;
  };

  const chosenResource = kind === "speed_restriction" ? (resource !== "" && infra.sections[resource] ? resource : "") : resource;
  const windowOk = start !== null && end !== null && end > start;
  const canAdd =
    editable &&
    (kind === "delay"
      ? call !== "" && notBefore !== null
      : windowOk && chosenResource !== "" && (kind !== "speed_restriction" || speed > 0));

  const add = () => {
    if (sid === null || !canAdd) {
      return;
    }
    let disruption: Disruption;
    if (kind === "closure") {
      disruption = {
        kind: "closure",
        resource: { kind: resourceKind, id: resource },
        window: { start: start ?? 0, end: end ?? 0 },
      };
    } else if (kind === "speed_restriction") {
      disruption = {
        kind: "speed_restriction",
        section: chosenResource,
        window: { start: start ?? 0, end: end ?? 0 },
        speed_kmh: speed,
        extra_s: extra,
      };
    } else {
      disruption = { kind: "delay", train, call, event, not_before: notBefore ?? 0 };
    }
    const prefix = kind === "closure" ? "closure-" : kind === "speed_restriction" ? "tsr-" : "delay-";
    dispatch({ type: "add-operation", sid, op: { op: "put_disruption", id: freeId(prefix), disruption } });
  };

  return (
    <div className="disruptions" data-testid="disruptions">
      <h3>In this scenario</h3>
      {Object.keys(document.disruptions).length === 0 && <p className="muted">No disruptions.</p>}
      <ul className="disruption-list">
        {Object.entries(document.disruptions)
          .sort(([a], [b]) => (a < b ? -1 : 1))
          .map(([id, d]) => (
            <li key={id} className={pending.get(id) === "remove" ? "removed" : ""}>
              <span className={`dot ${d.kind}`} />
              <span>{describe(d, document)}</span>
              <button
                type="button"
                disabled={!editable || pending.get(id) === "remove"}
                onClick={() => sid !== null && dispatch({ type: "add-operation", sid, op: { op: "remove_disruption", id } })}
              >
                Remove
              </button>
            </li>
          ))}
      </ul>
      <h3>Add a disruption</h3>
      <div className="segmented" role="tablist">
        {(["closure", "speed_restriction", "delay"] as const).map((k) => (
          <button key={k} type="button" role="tab" aria-selected={kind === k} className={kind === k ? "active" : ""} onClick={() => setKind(k)}>
            {k === "closure" ? "Closure" : k === "speed_restriction" ? "Speed restriction" : "Delay"}
          </button>
        ))}
      </div>
      {kind === "closure" && (
        <div className="form-grid">
          <label>
            Resource type
            <select value={resourceKind} onChange={(e) => { setResourceKind(e.target.value as ResourceKind); setResource(""); }}>
              <option value="section">Section</option>
              <option value="station_track">Station track</option>
              <option value="zone">Conflict zone</option>
            </select>
          </label>
          <label>
            Resource
            <select aria-label="Closed resource" value={resource} onChange={(e) => setResource(e.target.value)}>
              <option value="">Choose…</option>
              {resources.map(([id, label]) => (
                <option key={id} value={id}>{`${label} (${id})`}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      {kind === "speed_restriction" && (
        <div className="form-grid">
          <label>
            Section
            <select aria-label="Restricted section" value={chosenResource} onChange={(e) => setResource(e.target.value)}>
              <option value="">Choose…</option>
              {sections.map(([id, s]) => (
                <option key={id} value={id}>{`${s.label} (${id})`}</option>
              ))}
            </select>
          </label>
          <label>
            Speed (km/h)
            <input type="number" min={1} max={500} value={speed} onChange={(e) => setSpeed(Number(e.target.value))} />
          </label>
          <label>
            Extra time (s)
            <input type="number" min={0} max={86400} value={extra} onChange={(e) => setExtra(Number(e.target.value))} />
          </label>
        </div>
      )}
      {kind !== "delay" && (
        <div className="form-grid">
          <label>
            From
            <TimeInput label="Disruption start" value={start} onChange={setStart} />
          </label>
          <label>
            Until
            <TimeInput label="Disruption end" value={end} onChange={setEnd} />
          </label>
          {!windowOk && <p className="error-text">The end must be after the start.</p>}
        </div>
      )}
      {kind === "delay" && (
        <div className="form-grid">
          <label>
            Train
            <select value={train} onChange={(e) => { setTrain(e.target.value); setCall(""); }}>
              {Object.keys(document.trains).sort().map((id) => (
                <option key={id} value={id}>{`${document.trains[id]?.headcode ?? ""} · ${id}`}</option>
              ))}
            </select>
          </label>
          <label>
            Call
            <select value={call} onChange={(e) => setCall(e.target.value)}>
              <option value="">Choose…</option>
              {trainCalls.map((c) => <option key={c.id} value={c.id}>{c.id}</option>)}
            </select>
          </label>
          <label>
            Event
            <select value={event} onChange={(e) => setEvent(e.target.value as "arr" | "dep")}>
              <option value="dep">departure</option>
              <option value="arr">arrival</option>
            </select>
          </label>
          <label>
            Not before
            <TimeInput label="Not before" value={notBefore} onChange={setNotBefore} />
          </label>
        </div>
      )}
      <button type="button" className="primary" disabled={!canAdd} onClick={add}>
        Add to draft
      </button>
      <p className="muted small">
        Disruptions are part of the scenario and are saved with the draft. A delay only sets a release time;
        use the train panel to inject a delay and shift the train in one change.
      </p>
    </div>
  );
}
