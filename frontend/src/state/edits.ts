import type { CallMark } from "../api/model";
import type { Operation } from "./draft";

/**
 * A call mark with the times the draft already sets for it. Diagrams draw the
 * last preview, which may not include the newest edits yet; retiming from the
 * draft keeps quick successive edits from being lost.
 */
export function pendingMark(mark: CallMark, train: string, operations: readonly Operation[]): CallMark {
  for (let i = operations.length - 1; i >= 0; i -= 1) {
    const op = operations[i];
    if (op !== undefined && op.op === "set_times" && op.train === train && op.call === mark.call) {
      return { ...mark, arr: op.arr ?? null, dep: op.dep ?? null };
    }
  }
  return mark;
}

/** Which stored time a handle moves. A pass has one handle that moves both. */
export type Handle = "arr" | "dep" | "pass";

export function handlesOf(mark: CallMark): Handle[] {
  if (mark.activity === "pass") {
    return mark.arr === null ? [] : ["pass"];
  }
  const handles: Handle[] = [];
  if (mark.arr !== null) {
    handles.push("arr");
  }
  if (mark.dep !== null) {
    handles.push("dep");
  }
  return handles;
}

/** The time at which a handle is drawn: the stored time it edits. */
export function handleTime(mark: CallMark, handle: Handle): number {
  if (handle === "dep") {
    return mark.dep ?? mark.t_out;
  }
  return mark.arr ?? mark.t_in;
}

/**
 * The operation for moving a handle by `delta` seconds.
 *
 * - Without `shift`, only the call's own stored times change (`set_times`).
 * - With `shift`, the train is shifted from that event onward (`shift`).
 */
export function retime(
  train: string,
  mark: CallMark,
  handle: Handle,
  delta: number,
  shift: boolean,
): Operation | null {
  if (delta === 0) {
    return null;
  }
  if (shift) {
    return {
      op: "shift",
      train,
      from_call: mark.call,
      from_event: handle === "dep" ? "dep" : "arr",
      delta_s: delta,
    };
  }
  const move = (value: number | null) => (value === null ? null : Math.max(0, value + delta));
  if (handle === "pass") {
    const time = move(mark.arr);
    return { op: "set_times", train, call: mark.call, arr: time, dep: time };
  }
  return {
    op: "set_times",
    train,
    call: mark.call,
    arr: handle === "arr" ? move(mark.arr) : mark.arr,
    dep: handle === "dep" ? move(mark.dep) : mark.dep,
  };
}
