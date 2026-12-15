import { useMemo, useRef } from "react";
import type { ResourceKind, Scenario, ValidationReport } from "../api/model";
import { useWorkbench } from "../state/controller";
import { useSize } from "./hooks";

const PAD = 70;
const SPACING = 7;

interface Point {
  x: number;
  y: number;
}

export function Schematic({ document, report }: { document: Scenario; report: ValidationReport | null }) {
  const { state, dispatch } = useWorkbench();
  const box = useRef<HTMLDivElement>(null);
  const { width, height } = useSize(box);
  const infra = document.infrastructure;
  const selected = state.selection;

  const place = useMemo(() => {
    const points = Object.values(infra.locations).map((l) => l.schematic);
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const k = Math.min(
      (width - 2 * PAD) / Math.max(1, x1 - x0),
      (height - 2 * PAD) / Math.max(1, y1 - y0),
    );
    const ox = (width - k * (x1 - x0)) / 2;
    const oy = (height - k * (y1 - y0)) / 2;
    return (id: string): Point => {
      const p = infra.locations[id]?.schematic ?? { x: 0, y: 0 };
      return { x: ox + (p.x - x0) * k, y: oy + (p.y - y0) * k };
    };
  }, [infra, width, height]);

  // Resource states shown on the drawing.
  const closed = new Set<string>();
  const restricted = new Set<string>();
  for (const d of Object.values(document.disruptions)) {
    if (d.kind === "closure") {
      closed.add(`${d.resource.kind}/${d.resource.id}`);
    } else if (d.kind === "speed_restriction") {
      restricted.add(`section/${d.section}`);
    }
  }
  const conflicted = new Set((report?.conflicts ?? []).map((c) => `${c.resource.kind}/${c.resource.id}`));
  const onPath = new Set<string>();
  const unchecked = new Set<string>();
  const train = selected.train !== null ? document.trains[selected.train] : undefined;
  for (const element of train?.path ?? []) {
    onPath.add(element.kind === "call" ? `station_track/${element.track}` : `section/${element.section}`);
  }
  const locationOf = (kind: ResourceKind, id: string): string[] => {
    if (kind === "section") {
      const s = infra.sections[id];
      return s === undefined ? [] : [s.a, s.b];
    }
    const located = kind === "station_track" ? infra.station_tracks[id] : infra.zones[id];
    return located === undefined ? [] : [located.location];
  };
  for (const item of report?.coverage ?? []) {
    const path = document.trains[item.train]?.path ?? [];
    const index = Number.parseInt(item.position, 10);
    for (const element of [path[index], item.position.endsWith(":c") ? path[index + 1] : undefined]) {
      if (element !== undefined) {
        const [kind, id] = element.kind === "call" ? (["station_track", element.track] as const) : (["section", element.section] as const);
        for (const loc of locationOf(kind, id)) {
          unchecked.add(loc);
        }
      }
    }
  }
  const zoneMarks = new Map<string, string[]>();
  for (const key of [...closed, ...conflicted]) {
    const [kind, id] = key.split("/") as [string, string];
    if (kind === "zone") {
      const loc = infra.zones[id]?.location;
      if (loc !== undefined) {
        zoneMarks.set(loc, [...(zoneMarks.get(loc) ?? []), key]);
      }
    }
  }

  const classes = (kind: ResourceKind, id: string) => {
    const key = `${kind}/${id}`;
    return [
      closed.has(key) ? "closed" : "",
      restricted.has(key) ? "restricted" : "",
      conflicted.has(key) ? "conflicted" : "",
      onPath.has(key) ? "on-path" : "",
      selected.resource?.kind === kind && selected.resource.id === id ? "selected" : "",
    ].join(" ");
  };
  const select = (kind: ResourceKind, id: string) => {
    dispatch({ type: "select", selection: { resource: { kind, id }, conflict: null } });
    dispatch({ type: "set-panel", panel: "disruptions" });
  };

  // Parallel sections between the same two locations are drawn side by side.
  const groups = new Map<string, string[]>();
  for (const [id, s] of Object.entries(infra.sections).sort(([a], [b]) => (a < b ? -1 : 1))) {
    const pair = [s.a, s.b].sort().join("|");
    groups.set(pair, [...(groups.get(pair) ?? []), id]);
  }
  const tracksAt = new Map<string, string[]>();
  for (const [id, t] of Object.entries(infra.station_tracks).sort(([a], [b]) => (a < b ? -1 : 1))) {
    tracksAt.set(t.location, [...(tracksAt.get(t.location) ?? []), id]);
  }

  return (
    <div className="diagram" ref={box} data-testid="schematic">
      <svg width={width} height={height} role="img" aria-label="Infrastructure schematic">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5" markerHeight="5" orient="auto">
            <path d="M 0 0 L 10 5 L 0 10 z" className="arrow" />
          </marker>
        </defs>
        {[...groups.entries()].map(([pair, ids]) =>
          ids.map((id, i) => {
            const section = infra.sections[id];
            if (section === undefined) {
              return null;
            }
            const [first] = pair.split("|") as [string];
            const pa = place(section.a);
            const pb = place(section.b);
            const len = Math.hypot(pb.x - pa.x, pb.y - pa.y) || 1;
            // Offsets are measured in one fixed orientation per pair, so the order is stable.
            const sign = section.a === first ? 1 : -1;
            const off = (i - (ids.length - 1) / 2) * SPACING * sign;
            const nx = (-(pb.y - pa.y) / len) * off;
            const ny = ((pb.x - pa.x) / len) * off;
            const [sx, sy, ex, ey] = [pa.x + nx, pa.y + ny, pb.x + nx, pb.y + ny];
            const mid = { x: (sx + ex) / 2, y: (sy + ey) / 2 };
            const forward = section.directions === "ab";
            return (
              <g key={id} className={`section ${classes("section", id)}`} onClick={() => select("section", id)}>
                <line className="hit" x1={sx} y1={sy} x2={ex} y2={ey} />
                <line className="track-line" x1={sx} y1={sy} x2={ex} y2={ey} />
                {section.directions !== "both" && (
                  <line
                    className="direction"
                    x1={mid.x}
                    y1={mid.y}
                    x2={mid.x + ((forward ? 1 : -1) * (ex - sx)) / len}
                    y2={mid.y + ((forward ? 1 : -1) * (ey - sy)) / len}
                    markerEnd="url(#arrow)"
                  />
                )}
                <title>{`${section.label} (${id}) · ${section.length_m} m · ${section.line_speed_kmh} km/h · ${
                  section.directions === "both" ? "both directions" : `${section.directions} only`
                }`}</title>
              </g>
            );
          }),
        )}
        {Object.entries(infra.locations).map(([id, loc]) => {
          const p = place(id);
          const tracks = tracksAt.get(id) ?? [];
          return (
            <g key={id} className={`location ${loc.kind}`}>
              {unchecked.has(id) && <circle className="unchecked" cx={p.x} cy={p.y} r={16} />}
              {(zoneMarks.get(id) ?? []).length > 0 && <circle className="zone-mark" cx={p.x} cy={p.y} r={12} />}
              {tracks.map((tid, i) => {
                const track = infra.station_tracks[tid];
                const ty = p.y + (i - (tracks.length - 1) / 2) * 6;
                return (
                  <g key={tid} className={`station-track ${classes("station_track", tid)}`} onClick={() => select("station_track", tid)}>
                    <line className="hit" x1={p.x - 16} x2={p.x + 16} y1={ty} y2={ty} />
                    <line className="track-line" x1={p.x - 14} x2={p.x + 14} y1={ty} y2={ty} />
                    <title>{`${loc.name} ${track?.label ?? tid} (${tid})${track?.platform ? ` · platform ${track.platform.length_m} m` : ""}`}</title>
                  </g>
                );
              })}
              {tracks.length === 0 && <circle className="node" cx={p.x} cy={p.y} r={3.5} />}
              <text className="location-label" x={p.x} y={p.y - Math.max(12, tracks.length * 3 + 10)} textAnchor="middle">
                {loc.name}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="legend">
        <span className="key on-path">selected train</span>
        <span className="key closed">closed</span>
        <span className="key restricted">speed restriction</span>
        <span className="key conflicted">conflict</span>
        <span className="key unchecked">unchecked</span>
      </div>
    </div>
  );
}
