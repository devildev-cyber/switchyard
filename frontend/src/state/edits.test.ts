import { describe, expect, it } from "vitest";
import type { CallMark } from "../api/model";
import { addOperation, type Operation } from "./draft";
import { handlesOf, pendingMark, retime } from "./edits";

const stop: CallMark = {
  call: "c2",
  position: "2",
  activity: "passenger",
  track: "B.1",
  location: "B",
  chainage: 1000,
  arr: 3600,
  dep: 3660,
  t_in: 3600,
  t_out: 3660,
};

describe("retiming", () => {
  it("offers one handle for a pass and one per stored time for a stop", () => {
    expect(handlesOf(stop)).toEqual(["arr", "dep"]);
    expect(handlesOf({ ...stop, activity: "pass", dep: 3600 })).toEqual(["pass"]);
    expect(handlesOf({ ...stop, arr: null })).toEqual(["dep"]);
  });

  it("sets the call's own times, or shifts the train from the event", () => {
    expect(retime("T", stop, "dep", 30, false)).toEqual({
      op: "set_times",
      train: "T",
      call: "c2",
      arr: 3600,
      dep: 3690,
    });
    expect(retime("T", stop, "arr", -60, true)).toEqual({
      op: "shift",
      train: "T",
      from_call: "c2",
      from_event: "arr",
      delta_s: -60,
    });
    expect(retime("T", stop, "dep", 0, false)).toBeNull();
  });

  it("builds successive nudges on the draft, not on a preview that lags behind", () => {
    let operations: Operation[] = [];
    for (let i = 0; i < 3; i += 1) {
      // The diagram still shows the original times: no preview has arrived.
      const op = retime("T", pendingMark(stop, "T", operations), "dep", 10, false);
      if (op !== null) {
        operations = addOperation(operations, op);
      }
    }
    expect(operations).toEqual([{ op: "set_times", train: "T", call: "c2", arr: 3600, dep: 3690 }]);
  });

  it("sums successive shifts of the same event", () => {
    let operations: Operation[] = [];
    for (let i = 0; i < 5; i += 1) {
      const op = retime("T", stop, "dep", 60, true);
      if (op !== null) {
        operations = addOperation(operations, op);
      }
    }
    expect(operations).toEqual([{ op: "shift", train: "T", from_call: "c2", from_event: "dep", delta_s: 300 }]);
  });
});
