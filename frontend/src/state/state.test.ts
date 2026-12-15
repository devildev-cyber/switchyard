import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { History, Problem } from "../api/types";
import { addOperation, defaultLabel, type Operation, sameBatch, stableStringify } from "./draft";
import { PreviewSequencer, reconcileEdit, settle } from "./requests";

const times = (call: string, arr: number, dep: number): Operation => ({
  op: "set_times",
  train: "T1",
  call,
  arr,
  dep,
});
const shift = (delta: number, event: "arr" | "dep" = "dep"): Operation => ({
  op: "shift",
  train: "T1",
  from_call: "c1",
  from_event: event,
  delta_s: delta,
});

describe("addOperation", () => {
  it("replaces an earlier change to the same call and appends the new one", () => {
    const ops = addOperation(addOperation([times("c1", 1, 2)], shift(60)), times("c1", 5, 6));
    expect(ops).toEqual([shift(60), times("c1", 5, 6)]);
  });

  it("adds consecutive shifts of the same event and drops a zero total", () => {
    expect(addOperation([shift(60)], shift(30))).toEqual([shift(90)]);
    expect(addOperation([shift(60)], shift(-60))).toEqual([]);
    expect(addOperation([shift(60)], shift(30, "arr"))).toEqual([shift(60), shift(30, "arr")]);
  });

  it("keeps one operation per disruption id", () => {
    const put: Operation = {
      op: "put_disruption",
      id: "X",
      disruption: {
        kind: "closure",
        resource: { kind: "section", id: "S1" },
        window: { start: 0, end: 10 },
      },
    };
    expect(addOperation([put], { op: "remove_disruption", id: "X" })).toEqual([
      { op: "remove_disruption", id: "X" },
    ]);
  });
});

describe("stableStringify", () => {
  it("ignores key order", () => {
    expect(stableStringify({ b: 1, a: [{ d: 2, c: null }] })).toBe(
      '{"a":[{"c":null,"d":2}],"b":1}',
    );
    expect(sameBatch({ label: "x", operations: [shift(1)] }, {
      operations: [{ delta_s: 1, from_event: "dep", from_call: "c1", train: "T1", op: "shift" }],
      label: "x",
    })).toBe(true);
  });
});

describe("PreviewSequencer", () => {
  it("uses only the latest response for the current scenario, head and draft", () => {
    const sequencer = new PreviewSequencer();
    const first = sequencer.issue(1, 4, "a");
    const second = sequencer.issue(1, 4, "b");
    const now = { scenarioId: 1, headRev: 4, key: "b" };
    // The second response arrives first; the first arrives late and is dropped.
    expect(sequencer.accepts(second, now)).toBe(true);
    expect(sequencer.accepts(first, now)).toBe(false);
  });

  it("drops responses after a scenario switch, a new head or a discarded draft", () => {
    const sequencer = new PreviewSequencer();
    const ticket = sequencer.issue(1, 4, "a");
    expect(sequencer.accepts(ticket, { scenarioId: 2, headRev: 4, key: "a" })).toBe(false);
    expect(sequencer.accepts(ticket, { scenarioId: 1, headRev: 5, key: "a" })).toBe(false);
    expect(sequencer.accepts(ticket, { scenarioId: 1, headRev: 4, key: "c" })).toBe(false);
    sequencer.cancelAll();
    expect(sequencer.accepts(ticket, { scenarioId: 1, headRev: 4, key: "a" })).toBe(false);
  });
});

const problem = (status: number, slug: string, extra: Partial<Problem> = {}): Problem => ({
  type: `urn:switchyard:problem:${slug}`,
  title: slug,
  status,
  detail: slug,
  errors: [],
  ...extra,
});

describe("settle", () => {
  it("classifies definite and uncertain outcomes", async () => {
    expect(await settle(Promise.resolve(3))).toEqual({ kind: "ok", value: 3 });
    const stale = await settle(Promise.reject(new ApiError(problem(409, "stale-revision", { head_rev: 7 }))));
    expect(stale).toMatchObject({ kind: "stale", headRev: 7 });
    const rejected = await settle(Promise.reject(new ApiError(problem(422, "edit-rejected"))));
    expect(rejected.kind).toBe("rejected");
    // The server failed or the connection dropped: the edit may have been committed.
    expect((await settle(Promise.reject(new ApiError(problem(500, "internal-error"))))).kind).toBe(
      "uncertain",
    );
    expect((await settle(Promise.reject(new TypeError("Failed to fetch")))).kind).toBe("uncertain");
  });
});

describe("reconcileEdit", () => {
  const draft = { label: "late", operations: [shift(60)] };
  const history = (head: number, kinds: History["revisions"][number]["kind"][]): History => ({
    scenario: {
      id: 1,
      name: "S",
      description: "",
      created_at: "",
      origin: null,
      head_rev: head,
      head_hash: "",
      undo: { available: false, target_rev: null },
      redo: { available: false, target_rev: null },
    },
    revisions: kinds.map((kind, i) => ({
      rev: i + 1,
      kind,
      target_rev: null,
      summary: "",
      created_at: "",
      document_hash: "",
      engine_version: "",
      operations: null,
    })),
  });

  it("recognises the planner's own commit by its recorded batch", () => {
    expect(reconcileEdit(history(3, ["import", "edit", "edit"]), 2, draft, draft)).toEqual({
      kind: "committed",
      rev: 3,
    });
  });

  it("tells an unsaved edit from a change made elsewhere", () => {
    expect(reconcileEdit(history(2, ["import", "edit"]), 2, draft, null)).toEqual({
      kind: "not-committed",
    });
    const other = { label: "other", operations: [shift(5)] };
    expect(reconcileEdit(history(3, ["import", "edit", "edit"]), 2, draft, other)).toEqual({
      kind: "changed-elsewhere",
      headRev: 3,
    });
  });
});

describe("default labels", () => {
  it("describe the first change and count the rest", () => {
    const time = (s: number) => `${s}s`;
    const shift: Operation = { op: "shift", train: "T1", from_call: "c1", from_event: "dep", delta_s: 60 };
    expect(defaultLabel([], time)).toBe("");
    expect(defaultLabel([shift], time)).toBe("T1: shift +60 s from c1 dep");
    expect(defaultLabel([shift, { ...shift, train: "T2" }, { ...shift, train: "T3" }], time)).toBe(
      "T1: shift +60 s from c1 dep and 2 more changes",
    );
  });
});
