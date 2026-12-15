import type { EditRequest } from "../api/types";

/** One edit operation, as the API accepts it. */
export type Operation = EditRequest["operations"][number];

/** The planner's pending change: the batch that is previewed and, unchanged, committed. */
export interface Draft {
  label: string;
  operations: Operation[];
}

export const EMPTY_DRAFT: Draft = { label: "", operations: [] };

/** JSON with object keys sorted, so equal batches give equal strings. */
export function stableStringify(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map(stableStringify).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${stableStringify(v)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/** Whether two batches are the same change (label and operations). */
export function sameBatch(a: Draft, b: Draft): boolean {
  return stableStringify(a) === stableStringify(b);
}

/**
 * Add an operation to a draft.
 *
 * - A new `set_times`, `set_track`, `set_activity` or `replace_segment` for a
 *   call or segment that the draft already changes replaces the earlier one.
 *   The new operation is appended, because its values are read from the
 *   preview, which already includes every earlier operation.
 * - A `shift` of the same event right after another one adds the deltas; a
 *   total of zero removes it.
 * - `put_disruption` and `remove_disruption` replace earlier operations on the
 *   same disruption id.
 */
export function addOperation(operations: readonly Operation[], op: Operation): Operation[] {
  const last = operations[operations.length - 1];
  if (
    op.op === "shift" &&
    last?.op === "shift" &&
    last.train === op.train &&
    last.from_call === op.from_call &&
    last.from_event === op.from_event
  ) {
    const delta = last.delta_s + op.delta_s;
    const rest = operations.slice(0, -1);
    return delta === 0 ? rest : [...rest, { ...op, delta_s: delta }];
  }
  const target = identity(op);
  const kept = target === null ? [...operations] : operations.filter((o) => identity(o) !== target);
  return [...kept, op];
}

function identity(op: Operation): string | null {
  switch (op.op) {
    case "set_times":
      return `times:${op.train}/${op.call}`;
    case "set_track":
      return `track:${op.train}/${op.call}`;
    case "set_activity":
      return `activity:${op.train}/${op.call}`;
    case "replace_segment":
      return `segment:${op.train}/${op.from_call}/${op.to_call}`;
    case "put_disruption":
    case "remove_disruption":
      return `disruption:${op.id}`;
    default:
      return null;
  }
}

/** Remove the operation at `index`. */
export function removeOperation(operations: readonly Operation[], index: number): Operation[] {
  return operations.filter((_, i) => i !== index);
}

/** A short human description of an operation. */
export function describeOperation(op: Operation, time: (s: number) => string): string {
  const t = (v: number | null) => (v === null ? "—" : time(v));
  switch (op.op) {
    case "set_times":
      return `${op.train} ${op.call}: arr ${t(op.arr)}, dep ${t(op.dep)}`;
    case "shift": {
      const sign = op.delta_s < 0 ? "−" : "+";
      return `${op.train}: shift ${sign}${Math.abs(op.delta_s)} s from ${op.from_call} ${op.from_event}`;
    }
    case "set_track":
      return `${op.train} ${op.call}: track ${op.track}`;
    case "set_activity":
      return `${op.train} ${op.call}: ${op.activity}, dwell ${op.min_dwell_s} s`;
    case "replace_segment":
      return `${op.train}: new route ${op.from_call} → ${op.to_call} (${op.elements.length} elements)`;
    case "add_turnback":
      return `turnback ${op.id}: ${op.inbound} → ${op.outbound}`;
    case "remove_turnback":
      return `remove turnback ${op.id}`;
    case "put_disruption": {
      const d = op.disruption;
      if (d.kind === "closure") {
        return `close ${d.resource.id} ${t(d.window.start)}–${t(d.window.end)}`;
      }
      if (d.kind === "speed_restriction") {
        return `restrict ${d.section} to ${d.speed_kmh} km/h ${t(d.window.start)}–${t(d.window.end)}`;
      }
      return `delay ${d.train} ${d.call} ${d.event} until ${t(d.not_before)}`;
    }
    case "remove_disruption":
      return `remove disruption ${op.id}`;
  }
}

/** A label for a draft when the planner has not written one. */
export function defaultLabel(operations: readonly Operation[], time: (s: number) => string): string {
  const first = operations[0];
  if (first === undefined) {
    return "";
  }
  const text = describeOperation(first, time);
  const more = operations.length - 1;
  const suffix = more === 0 ? "" : ` and ${more} more change${more === 1 ? "" : "s"}`;
  return `${text.slice(0, 200 - suffix.length)}${suffix}`;
}
