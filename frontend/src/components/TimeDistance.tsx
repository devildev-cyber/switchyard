import { type PointerEvent, useEffect, useMemo, useRef, useState } from "react";
import type { CallMark, TimeDistanceView, TrainLine } from "../api/model";
import { useWorkbench } from "../state/controller";
import { type Handle, handlesOf, handleTime, pendingMark, retime } from "../state/edits";
import { formatTick, formatTimetableTime } from "../time";
import { useSize } from "./hooks";
import {
  panWindow,
  snapStep,
  type TimeScale,
  ticks,
  toT,
  toX,
  zoomWindow,
} from "./scale";

const LABEL_W = 132;
const TOP = 30;
const BOTTOM = 14;
const RIGHT = 16;

interface Drag {
  train: string;
  mark: CallMark;
  handle: Handle;
  startX: number;
  x: number;
  shift: boolean;
}

interface Pan {
  startX: number;
  window: [number, number];
}

/** The window shown when nothing has been chosen: three hours from the first train. */
export function defaultWindow(view: TimeDistanceView): [number, number] {
  let first = Number.POSITIVE_INFINITY;
  for (const train of view.trains) {
    for (const run of train.runs) {
      for (const point of run) {
        first = Math.min(first, point[0] ?? first);
      }
    }
  }
  const [h0, h1] = [view.horizon[0] ?? 0, view.horizon[1] ?? 86_400];
  if (!Number.isFinite(first)) {
    return [h0, Math.min(h1, h0 + 3 * 3600)];
  }
  const start = Math.max(h0, first - 600);
  return [start, Math.min(h1, start + 3 * 3600)];
}

function category(line: TrainLine): string {
  return `cat-${line.category}`;
}

export function TimeDistance({
  view,
  base,
  updating,
  touched,
}: {
  view: TimeDistanceView;
  base: TimeDistanceView | null;
  updating: boolean;
  touched: Set<string>;
}) {
  const { state, dispatch, editable, draft } = useWorkbench();
  const sid = state.scenarioId;
  const box = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const { width, height } = useSize(box);
  const limits: [number, number] = [view.horizon[0] ?? 0, view.horizon[1] ?? 86_400];
  const window_ = state.window ?? defaultWindow(view);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [pan, setPan] = useState<Pan | null>(null);

  const chainages = view.corridor.points.map((p) => p.chainage_m);
  const c0 = Math.min(...chainages);
  const c1 = Math.max(...chainages);
  const plotH = Math.max(40, height - TOP - BOTTOM);
  const y = (c: number) => TOP + ((c - c0) / Math.max(1, c1 - c0)) * plotH;
  const scale: TimeScale = { t0: window_[0], t1: window_[1], x0: LABEL_W, x1: Math.max(LABEL_W + 40, width - RIGHT) };
  const x = (t: number) => toX(scale, t);
  const secondsPerPixel = (scale.t1 - scale.t0) / Math.max(1, scale.x1 - scale.x0);

  // Wheel zoom must cancel page scrolling, which needs a non-passive listener.
  useEffect(() => {
    const element = svg.current;
    if (element === null) {
      return;
    }
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const at = toT(scale, event.clientX - rect.left);
      const factor = event.deltaY > 0 ? 1.25 : 0.8;
      dispatch({ type: "set-window", window: zoomWindow(window_, at, factor, limits) });
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  });

  // Keyboard nudges for the selected call event: ←/→ 10 s, with Shift 60 s.
  const selected = state.selection;
  const selectedMark = useMemo(() => {
    const line = view.trains.find((t) => t.train === selected.train);
    return line?.calls.find((c) => c.call === selected.call) ?? null;
  }, [view, selected.train, selected.call]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target !== null && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) {
        return;
      }
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
        return;
      }
      if (!editable || sid === null || selectedMark === null || selected.train === null) {
        return;
      }
      const handle: Handle =
        selectedMark.activity === "pass" ? "pass" : (selected.event ?? "dep");
      if (!handlesOf(selectedMark).includes(handle)) {
        return;
      }
      event.preventDefault();
      const delta = (event.key === "ArrowLeft" ? -1 : 1) * (event.shiftKey ? 60 : 10);
      const mark = pendingMark(selectedMark, selected.train, draft.operations);
      const op = retime(selected.train, mark, handle, delta, event.altKey);
      if (op !== null) {
        dispatch({ type: "add-operation", sid, op });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editable, sid, selectedMark, selected.train, selected.event, dispatch, draft.operations]);

  const lines = useMemo(
    () =>
      view.trains.map((line) => ({
        line,
        paths: line.runs.map((run) => run.map(([t, c]) => `${x(t ?? 0).toFixed(1)},${y(c ?? 0).toFixed(1)}`).join(" ")),
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [view, scale.t0, scale.t1, scale.x1, plotH],
  );
  const baseLines = useMemo(
    () =>
      base === null
        ? []
        : base.trains.map((line) => ({
            line,
            paths: line.runs.map((run) => run.map(([t, c]) => `${x(t ?? 0).toFixed(1)},${y(c ?? 0).toFixed(1)}`).join(" ")),
          })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [base, scale.t0, scale.t1, scale.x1, plotH],
  );

  const band = (lo: number, hi: number, min: number) => {
    const top = y(lo);
    const bottom = y(hi);
    return bottom - top < min ? { y: top - min / 2, h: min } : { y: top, h: bottom - top };
  };

  const onBackgroundDown = (event: PointerEvent<SVGRectElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    setPan({ startX: event.clientX, window: window_ });
  };
  const onBackgroundMove = (event: PointerEvent<SVGRectElement>) => {
    if (pan !== null) {
      const delta = (pan.startX - event.clientX) * secondsPerPixel;
      dispatch({ type: "set-window", window: panWindow(pan.window, delta, limits) });
    }
  };
  const onBackgroundUp = (event: PointerEvent<SVGRectElement>) => {
    if (pan !== null && Math.abs(pan.startX - event.clientX) < 3) {
      dispatch({ type: "clear-selection" });
    }
    setPan(null);
  };

  const onHandleDown = (event: PointerEvent<SVGElement>, train: string, mark: CallMark, handle: Handle) => {
    event.stopPropagation();
    dispatch({
      type: "select",
      selection: { train, call: mark.call, event: handle === "pass" ? "arr" : handle, conflict: null },
    });
    if (!editable) {
      return;
    }
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({ train, mark, handle, startX: event.clientX, x: event.clientX, shift: event.shiftKey });
  };
  const dragDelta = (d: Drag) => {
    const step = snapStep(secondsPerPixel);
    return Math.round(((d.x - d.startX) * secondsPerPixel) / step) * step;
  };
  const onHandleMove = (event: PointerEvent<SVGElement>) => {
    if (drag !== null) {
      setDrag({ ...drag, x: event.clientX, shift: event.shiftKey });
    }
  };
  const onHandleUp = () => {
    if (drag !== null && sid !== null) {
      const mark = pendingMark(drag.mark, drag.train, draft.operations);
      const op = retime(drag.train, mark, drag.handle, dragDelta(drag), drag.shift);
      if (op !== null) {
        dispatch({ type: "add-operation", sid, op });
      }
    }
    setDrag(null);
  };

  const selectedLine = view.trains.find((t) => t.train === selected.train) ?? null;
  const shownBlocks = state.showBlocks
    ? view.blocks
    : view.blocks.filter((b) => b.train === selected.train);

  return (
    <div className={`diagram ${updating ? "updating" : ""}`} ref={box} data-testid="time-distance">
      <svg ref={svg} width={width} height={height} role="img" aria-label={`Time–distance diagram, ${view.corridor.name}`}>
        <defs>
          <clipPath id="td-plot">
            <rect x={scale.x0} y={0} width={scale.x1 - scale.x0} height={height} />
          </clipPath>
          <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" className="hatch-bg" />
            <line x1="0" y1="0" x2="0" y2="6" className="hatch-line" />
          </pattern>
        </defs>
        <rect
          className="plot-bg"
          x={scale.x0}
          y={0}
          width={scale.x1 - scale.x0}
          height={height}
          onPointerDown={onBackgroundDown}
          onPointerMove={onBackgroundMove}
          onPointerUp={onBackgroundUp}
          onDoubleClick={() => dispatch({ type: "set-window", window: null })}
        />
        {ticks(scale.t0, scale.t1, Math.max(3, Math.floor((scale.x1 - scale.x0) / 90))).map((t) => (
          <g key={t} className="tick">
            <line x1={x(t)} x2={x(t)} y1={TOP - 6} y2={TOP + plotH} />
            <text x={x(t)} y={TOP - 12} textAnchor="middle">
              {formatTick(t)}
            </text>
          </g>
        ))}
        {view.corridor.points.map((p) => (
          <g key={p.location} className="corridor-station">
            <line x1={scale.x0} x2={scale.x1} y1={y(p.chainage_m)} y2={y(p.chainage_m)} />
            <text x={LABEL_W - 10} y={y(p.chainage_m) + 4} textAnchor="end">
              {p.name}
            </text>
          </g>
        ))}
        <g clipPath="url(#td-plot)" pointerEvents="none">
          {view.disruptions.map((d) => {
            const b = band(d.chainage[0] ?? 0, d.chainage[1] ?? 0, 10);
            const x0 = x(d.window[0] ?? 0);
            return (
              <rect
                key={d.id}
                className={`disruption ${d.kind}`}
                x={x0}
                y={b.y}
                width={Math.max(1, x(d.window[1] ?? 0) - x0)}
                height={b.h}
              >
                <title>{`${d.kind === "closure" ? "Closed" : "Speed restriction"}: ${d.resource.id}`}</title>
              </rect>
            );
          })}
          {shownBlocks.map((b) => {
            const band_ = band(b.chainage[0] ?? 0, b.chainage[1] ?? 0, 6);
            const x0 = x(b.blocking[0] ?? 0);
            return (
              <rect
                key={`${b.train}/${b.position}/${b.resource.id}`}
                className={`block ${b.train === selected.train ? "selected" : ""}`}
                x={x0}
                y={band_.y}
                width={Math.max(1, x(b.blocking[1] ?? 0) - x0)}
                height={band_.h}
              />
            );
          })}
          {baseLines.map(({ line, paths }) =>
            paths.map((points, i) => (
              <polyline key={`base/${line.train}/${i}`} className="train base" points={points} />
            )),
          )}
        </g>
        <g clipPath="url(#td-plot)">
          {lines.map(({ line, paths }) =>
            paths.map((points, i) => (
              <g key={`${line.train}/${i}`}>
                <polyline
                  className="hit"
                  points={points}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    dispatch({ type: "select", selection: { train: line.train, call: null, event: null, conflict: null } });
                    dispatch({ type: "set-panel", panel: "train" });
                  }}
                >
                  <title>{`${line.headcode} (${line.train})`}</title>
                </polyline>
                <polyline
                  className={[
                    "train",
                    category(line),
                    line.train === selected.train ? "selected" : "",
                    touched.has(line.train) ? "touched" : "",
                  ].join(" ")}
                  points={points}
                  pointerEvents="none"
                />
              </g>
            )),
          )}
          {view.conflicts.map((c) => {
            const b = band(c.chainage[0] ?? 0, c.chainage[1] ?? 0, 12);
            const x0 = x(c.window[0] ?? 0);
            return (
              <rect
                key={c.key}
                className={`conflict-mark ${c.key === selected.conflict ? "selected" : ""}`}
                x={x0 - 2}
                y={b.y}
                width={Math.max(5, x(c.window[1] ?? 0) - x0 + 4)}
                height={b.h}
                onPointerDown={(e) => {
                  e.stopPropagation();
                  dispatch({
                    type: "select",
                    selection: { conflict: c.key, train: c.trains[0] ?? null, call: null, event: null, resource: c.resource },
                  });
                  dispatch({ type: "set-panel", panel: "issues" });
                }}
              >
                <title>{`Conflict on ${c.resource.id}: ${c.trains.join(" × ")}`}</title>
              </rect>
            );
          })}
          {selectedLine !== null &&
            selectedLine.calls.map((mark) =>
              handlesOf(mark).map((handle) => {
                const t = handleTime(mark, handle);
                const active = selected.call === mark.call && (selected.event === handle || handle === "pass");
                return (
                  <circle
                    key={`${mark.call}/${handle}`}
                    className={`handle ${handle} ${active ? "active" : ""} ${editable ? "editable" : ""}`}
                    cx={x(t)}
                    cy={y(mark.chainage)}
                    r={active ? 6 : 5}
                    data-testid={`handle-${selectedLine.train}-${mark.call}-${handle}`}
                    onPointerDown={(e) => onHandleDown(e, selectedLine.train, mark, handle)}
                    onPointerMove={onHandleMove}
                    onPointerUp={onHandleUp}
                  >
                    <title>{`${mark.call} ${handle === "pass" ? "pass" : handle} ${formatTimetableTime(t)} — drag to retime, Shift-drag to shift the train`}</title>
                  </circle>
                );
              }),
            )}
          {drag !== null && (
            <g className="ghost" pointerEvents="none">
              <line
                x1={x(handleTime(drag.mark, drag.handle))}
                x2={x(handleTime(drag.mark, drag.handle) + dragDelta(drag))}
                y1={y(drag.mark.chainage)}
                y2={y(drag.mark.chainage)}
              />
              <circle cx={x(handleTime(drag.mark, drag.handle) + dragDelta(drag))} cy={y(drag.mark.chainage)} r={6} />
              <text x={x(handleTime(drag.mark, drag.handle) + dragDelta(drag))} y={y(drag.mark.chainage) - 12} textAnchor="middle">
                {`${formatTimetableTime(Math.max(0, handleTime(drag.mark, drag.handle) + dragDelta(drag)))} (${dragDelta(drag) >= 0 ? "+" : "−"}${Math.abs(dragDelta(drag))} s${drag.shift ? ", shift train" : ""})`}
              </text>
            </g>
          )}
        </g>
      </svg>
    </div>
  );
}
