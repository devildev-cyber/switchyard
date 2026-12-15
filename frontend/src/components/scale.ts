/** A linear mapping from timetable seconds to pixels. */
export interface TimeScale {
  t0: number;
  t1: number;
  x0: number;
  x1: number;
}

export function toX(scale: TimeScale, t: number): number {
  return scale.x0 + ((t - scale.t0) * (scale.x1 - scale.x0)) / (scale.t1 - scale.t0);
}

export function toT(scale: TimeScale, x: number): number {
  return scale.t0 + ((x - scale.x0) * (scale.t1 - scale.t0)) / (scale.x1 - scale.x0);
}

const STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10_800, 21_600];

/** A tick step that gives about `target` ticks across the span. */
export function tickStep(span: number, target = 10): number {
  return STEPS.find((step) => span / step <= target) ?? 43_200;
}

/** Tick times in [t0, t1], at multiples of the step. */
export function ticks(t0: number, t1: number, target = 10): number[] {
  const step = tickStep(t1 - t0, target);
  const result: number[] = [];
  for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
    result.push(t);
  }
  return result;
}

/** The snapping step for dragging, finer when zoomed in. */
export function snapStep(secondsPerPixel: number): number {
  if (secondsPerPixel < 0.5) {
    return 1;
  }
  if (secondsPerPixel < 3) {
    return 5;
  }
  if (secondsPerPixel < 12) {
    return 15;
  }
  return 60;
}

export const MIN_SPAN = 120;

/** Zoom a window around time `at` by `factor` (<1 zooms in), within the limits. */
export function zoomWindow(
  window: [number, number],
  at: number,
  factor: number,
  limits: [number, number],
): [number, number] {
  const [t0, t1] = window;
  const span = Math.min(Math.max((t1 - t0) * factor, MIN_SPAN), limits[1] - limits[0]);
  const ratio = (at - t0) / (t1 - t0);
  return clampWindow([at - span * ratio, at - span * ratio + span], limits);
}

/** Move a window by `delta` seconds, within the limits. */
export function panWindow(
  window: [number, number],
  delta: number,
  limits: [number, number],
): [number, number] {
  return clampWindow([window[0] + delta, window[1] + delta], limits);
}

function clampWindow(window: [number, number], limits: [number, number]): [number, number] {
  const span = window[1] - window[0];
  let start = Math.max(window[0], limits[0]);
  start = Math.min(start, limits[1] - span);
  return [Math.max(start, limits[0]), Math.max(start, limits[0]) + span];
}
