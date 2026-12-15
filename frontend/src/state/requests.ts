import { ApiError } from "../api/client";
import type { History, RecordedBatch } from "../api/types";
import { type Draft, sameBatch } from "./draft";

/**
 * Previews are ordered. Each request gets a sequence number; a response is
 * used only if it answers the latest request, for the scenario still shown,
 * against the revision that is still the head, for the same draft. A slow
 * response can therefore never replace a newer one or leak into another
 * scenario.
 */
export interface PreviewTicket {
  seq: number;
  scenarioId: number;
  baseRev: number;
  key: string;
}

export interface PreviewContext {
  scenarioId: number | null;
  headRev: number | null;
  key: string;
}

export class PreviewSequencer {
  private latest = 0;

  issue(scenarioId: number, baseRev: number, key: string): PreviewTicket {
    this.latest += 1;
    return { seq: this.latest, scenarioId, baseRev, key };
  }

  /** Forget every request issued so far, for example when the draft is discarded. */
  cancelAll(): void {
    this.latest += 1;
  }

  accepts(ticket: PreviewTicket, now: PreviewContext): boolean {
    return (
      ticket.seq === this.latest &&
      ticket.scenarioId === now.scenarioId &&
      ticket.baseRev === now.headRev &&
      ticket.key === now.key
    );
  }
}

/** What a write request is known to have done. */
export type Outcome<T> =
  | { kind: "ok"; value: T }
  | { kind: "stale"; headRev: number | null; detail: string }
  | { kind: "rejected"; problem: ApiError["problem"] }
  | { kind: "uncertain"; detail: string };

/**
 * Classify the result of a write.
 *
 * A request that failed without a definite answer from the server (the
 * connection dropped, the server failed, the response was unreadable) may
 * still have been committed. It is `uncertain`: the client must reload the
 * scenario before it allows another change, and must not retry blindly.
 */
export async function settle<T>(request: Promise<T>): Promise<Outcome<T>> {
  try {
    return { kind: "ok", value: await request };
  } catch (error) {
    if (error instanceof ApiError) {
      const problem = error.problem;
      if (problem.status === 409 && problem.type.endsWith(":stale-revision")) {
        return { kind: "stale", headRev: problem.head_rev ?? null, detail: problem.detail };
      }
      if (problem.status >= 400 && problem.status < 500) {
        return { kind: "rejected", problem };
      }
      return { kind: "uncertain", detail: problem.detail };
    }
    return { kind: "uncertain", detail: error instanceof Error ? error.message : String(error) };
  }
}

/** What happened to an edit whose outcome was uncertain, judged from the reloaded history. */
export type Reconciled =
  | { kind: "committed"; rev: number }
  | { kind: "not-committed" }
  | { kind: "changed-elsewhere"; headRev: number };

/**
 * Decide whether an uncertain edit was committed.
 *
 * `next` is the batch recorded with revision `baseRev + 1`, if that revision
 * exists and is an edit. The edit was committed exactly when that revision
 * records the same batch, because every commit is checked against `baseRev`.
 */
export function reconcileEdit(
  history: History,
  baseRev: number,
  draft: Draft,
  next: RecordedBatch | null,
): Reconciled {
  const head = history.scenario.head_rev;
  if (head === baseRev) {
    return { kind: "not-committed" };
  }
  const following = history.revisions.find((r) => r.rev === baseRev + 1);
  if (following?.kind === "edit" && next !== null && sameBatch(next, draft)) {
    return { kind: "committed", rev: following.rev };
  }
  return { kind: "changed-elsewhere", headRev: head };
}
