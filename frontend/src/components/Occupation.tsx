import { type PointerEvent, useEffect, useMemo, useRef, useState } from "react";
import type { Bar, OccupationRow, OccupationView, Scenario } from "../api/model";
import { useTrackOptions } from "../api/queries";
import { useWorkbench } from "../state/controller";
import { formatTick, formatTimetableTime } from "../time";
import { useSize } from "./hooks";
import { panWindow, type TimeScale, ticks, toT, toX, zoomWindow } from "./scale";

const LABEL_W = 170;
const HEADER = 28;
const ROW = 26;

interface Drag {
  bar: Bar;
  row: OccupationRow;
  startY: number;
  y: number;
  /** The chart's top edge on screen when the drag started. */
  top: number;
}

function fitText(text: string, chars: number): string {
  return text.length <= chars ? text : `${text.slice(0, Math.max(1, chars - 1))}…`;
}

function defaultWindow(view: OccupationView): [number, number] {
  let first = Number.POSITIVE_INFINITY;
  for (const row of view.rows) {
    for (const bar of row.bars) {
      first = Math.min(first, bar.blocking[0] ?? first);
    }
  }
  const [h0, h1] = [view.horizon[0] ?? 0, view.horizon[1] ?? 86_400];
  const start = Number.isFinite(first) ? Math.max(h0, first - 600) : h0;
  return [start, Math.min(h1, start + 3 * 3600)];
}

export function Occupation({
  view,
  document,
  categories,
}: {
  view: OccupationView;
  document: Scenario;
  categories: Record<string, string>;
}) {
  const { state, dispatch, editable, rev } = useWorkbench();
  const sid = state.scenarioId;
  const box = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const { width } = useSize(box);
  const limits: [number, number] = [view.horizon[0] ?? 0, view.horizon[1] ?? 86_400];
  const window_ = state.window ?? defaultWindow(view);
  const scale: TimeScale = { t0: window_[0], t1: window_[1], x0: LABEL_W, x1: Math.max(LABEL_W + 40, width - 12) };
  const x = (t: number) => toX(scale, t);
  const height = HEADER + view.rows.length * ROW + 8;
  const [drag, setDrag] = useState<Drag | null>(null);
  const [pan, setPan] = useState<{ startX: number; window: [number, number] } | null>(null);
  const selected = state.selection;

  const options = useTrackOptions(sid, rev, drag?.bar.train ?? null, drag?.bar.call ?? null);
  const suitability = useMemo(() => {
    const map = new Map<string, { suitable: boolean; reason: string }>();
    for (const option of options.data ?? []) {
      const reasons = [
        option.connected_before && option.connected_after ? "" : "not connected to the route",
        option.direction_permitted ? "" : "direction not permitted",
        option.length_ok ? "" : "too short for the train",
        option.platform_ok === false ? "platform too short or missing" : "",
      ].filter((r) => r !== "");
      map.set(option.track, { suitable: option.suitable, reason: reasons.join(", ") });
    }
    return map;
  }, [options.data]);

  useEffect(() => {
    const element = svg.current;
    if (element === null) {
      return;
    }
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && Math.abs(event.deltaX) < Math.abs(event.deltaY) && !event.altKey) {
        // Plain vertical wheel scrolls the rows; Ctrl or Alt + wheel zooms time.
        return;
      }
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const at = toT(scale, event.clientX - rect.left);
      dispatch({ type: "set-window", window: zoomWindow(window_, at, event.deltaY > 0 ? 1.25 : 0.8, limits) });
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  });

  const rowLabel = (row: OccupationRow) => {
    if (row.kind !== "station_track") {
      return row.label;
    }
    const at = document.infrastructure.station_tracks[row.id]?.location;
    const name = at === undefined ? undefined : document.infrastructure.locations[at]?.name;
    return name === undefined ? row.label : `${name} · ${row.label}`;
  };
  const location = (row: OccupationRow) =>
    row.kind === "station_track" ? (document.infrastructure.station_tracks[row.id]?.location ?? null) : null;
  const targetIndex = drag === null ? -1 : Math.floor((drag.y - drag.top - HEADER) / ROW);
  const target = view.rows[targetIndex] ?? null;
  const dropAllowed = (row: OccupationRow | null) =>
    drag !== null && row !== null && row.kind === "station_track" && row.id !== drag.row.id && location(row) === location(drag.row);

  const onBarDown = (event: PointerEvent<SVGRectElement>, row: OccupationRow, bar: Bar) => {
    event.stopPropagation();
    dispatch({
      type: "select",
      selection: { train: bar.train, call: bar.call, event: null, conflict: null, resource: { kind: row.kind, id: row.id } },
    });
    if (!editable || row.kind !== "station_track" || bar.call === null) {
      return;
    }
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({ bar, row, startY: event.clientY, y: event.clientY, top: svg.current?.getBoundingClientRect().top ?? 0 });
  };
  const onBarMove = (event: PointerEvent<SVGRectElement>) => {
    if (drag !== null) {
      setDrag({ ...drag, y: event.clientY });
    }
  };
  const onBarUp = () => {
    if (drag !== null && sid !== null && dropAllowed(target) && target !== null && drag.bar.call !== null) {
      dispatch({ type: "add-operation", sid, op: { op: "set_track", train: drag.bar.train, call: drag.bar.call, track: target.id } });
    }
    setDrag(null);
  };

  return (
    <div className="diagram scroll" ref={box} data-testid="occupation">
      <svg ref={svg} width={width} height={height} role="img" aria-label="Resource occupation chart">
        <rect
          className="plot-bg"
          x={scale.x0}
          y={0}
          width={scale.x1 - scale.x0}
          height={height}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            setPan({ startX: e.clientX, window: window_ });
          }}
          onPointerMove={(e) => {
            if (pan !== null) {
              const delta = ((pan.startX - e.clientX) * (scale.t1 - scale.t0)) / (scale.x1 - scale.x0);
              dispatch({ type: "set-window", window: panWindow(pan.window, delta, limits) });
            }
          }}
          onPointerUp={() => setPan(null)}
        />
        {ticks(scale.t0, scale.t1, Math.max(3, Math.floor((scale.x1 - scale.x0) / 90))).map((t) => (
          <g key={t} className="tick">
            <line x1={x(t)} x2={x(t)} y1={HEADER - 6} y2={height} />
            <text x={x(t)} y={HEADER - 12} textAnchor="middle">
              {formatTick(t)}
            </text>
          </g>
        ))}
        {view.rows.map((row, index) => {
          const top = HEADER + index * ROW;
          const fit = drag !== null && dropAllowed(row) ? suitability.get(row.id) : undefined;
          const rowClass = [
            "row",
            index % 2 === 0 ? "even" : "odd",
            selected.resource?.id === row.id ? "selected" : "",
            drag !== null && row === drag.row ? "origin" : "",
            drag !== null && dropAllowed(row) ? (fit === undefined ? "candidate" : fit.suitable ? "suitable" : "unsuitable") : "",
            drag !== null && !dropAllowed(row) && row !== drag.row ? "dimmed" : "",
            drag !== null && target === row ? "target" : "",
          ].join(" ");
          return (
            <g key={`${row.kind}/${row.id}`} className={rowClass} data-testid={`row-${row.id}`}>
              <rect className="row-bg" x={0} y={top} width={scale.x1} height={ROW} />
              <text className="row-label" x={8} y={top + ROW / 2 + 4}>
                {fitText(rowLabel(row), 26)}
                <title>{`${rowLabel(row)} (${row.id})${fit !== undefined && fit.reason !== "" ? ` — ${fit.reason}` : ""}`}</title>
              </text>
              <g clipPath="url(#occ-plot)">
                {row.bars.map((bar) => {
                  const b0 = x(bar.blocking[0] ?? 0);
                  const c0 = x(bar.core[0] ?? 0);
                  const isSelected = bar.train === selected.train;
                  const draggable = editable && row.kind === "station_track" && bar.call !== null;
                  return (
                    <g key={`${bar.train}/${bar.position}`} className={`bar ${categories[bar.train] ?? ""} ${isSelected ? "selected" : ""}`}>
                      <rect className="margin" x={b0} y={top + 6} width={Math.max(1, x(bar.blocking[1] ?? 0) - b0)} height={ROW - 12} />
                      <rect
                        className={`core ${draggable ? "draggable" : ""}`}
                        x={c0}
                        y={top + 4}
                        width={Math.max(2, x(bar.core[1] ?? 0) - c0)}
                        height={ROW - 8}
                        data-testid={`bar-${bar.train}-${bar.position}`}
                        onPointerDown={(e) => onBarDown(e, row, bar)}
                        onPointerMove={onBarMove}
                        onPointerUp={onBarUp}
                      >
                        <title>
                          {`${bar.services.join(" → ")} ${bar.call ?? bar.position}: ${formatTimetableTime(bar.core[0] ?? 0)}–${formatTimetableTime(bar.core[1] ?? 0)}` +
                            ` (blocked ${formatTimetableTime(bar.blocking[0] ?? 0)}–${formatTimetableTime(bar.blocking[1] ?? 0)})` +
                            (draggable ? " — drag to another track" : "")}
                        </title>
                      </rect>
                      {x(bar.core[1] ?? 0) - c0 > 40 && (
                        <text className="bar-label" x={c0 + 4} y={top + ROW / 2 + 4} pointerEvents="none">
                          {fitText(bar.services.join(" → "), Math.floor((x(bar.core[1] ?? 0) - c0 - 8) / 6))}
                        </text>
                      )}
                    </g>
                  );
                })}
                {row.conflicts.map((c) => {
                  const x0 = x(c.window[0] ?? 0);
                  return (
                    <rect
                      key={c.key}
                      className={`conflict-mark ${c.key === selected.conflict ? "selected" : ""}`}
                      x={x0 - 1}
                      y={top + 2}
                      width={Math.max(4, x(c.window[1] ?? 0) - x0 + 2)}
                      height={ROW - 4}
                      onPointerDown={(e) => {
                        e.stopPropagation();
                        dispatch({ type: "select", selection: { conflict: c.key, train: c.trains[0] ?? null, resource: c.resource } });
                        dispatch({ type: "set-panel", panel: "issues" });
                      }}
                    >
                      <title>{`Conflict: ${c.trains.join(" × ")}`}</title>
                    </rect>
                  );
                })}
              </g>
            </g>
          );
        })}
        <defs>
          <clipPath id="occ-plot">
            <rect x={scale.x0} y={0} width={scale.x1 - scale.x0} height={height} />
          </clipPath>
        </defs>
      </svg>
      {drag !== null && (
        <div className="drag-hint" role="status">
          {target !== null && dropAllowed(target)
            ? `Move ${drag.bar.call ?? ""} of ${drag.bar.train} to ${target.label}` +
              (suitability.get(target.id)?.suitable === false ? ` — ${suitability.get(target.id)?.reason}` : "")
            : "Drop on another track at the same station"}
        </div>
      )}
    </div>
  );
}
