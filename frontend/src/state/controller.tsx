import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type Dispatch,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
} from "react";
import { ApiError } from "../api/client";
import type { History, PreviewResult, Problem } from "../api/model";
import { api, keys, useHistory } from "../api/queries";
import type { CommitResult } from "../api/types";
import { formatTimetableTime } from "../time";
import { type Draft, defaultLabel, EMPTY_DRAFT, stableStringify } from "./draft";
import { PreviewSequencer, reconcileEdit, settle } from "./requests";
import { type Action, initialState, reducer, type WorkbenchState } from "./workbench";

export interface PreviewState {
  status: "idle" | "pending" | "ok" | "error";
  /** The scenario and head revision the shown result was computed against. */
  sid: number | null;
  headRev: number | null;
  /** The key of the draft the shown result belongs to. */
  key: string | null;
  result: PreviewResult | null;
  problem: Problem | null;
}

const IDLE: PreviewState = {
  status: "idle",
  sid: null,
  headRev: null,
  key: null,
  result: null,
  problem: null,
};

export interface Workbench {
  state: WorkbenchState;
  dispatch: Dispatch<Action>;
  history: History | undefined;
  headRev: number | null;
  /** The revision on display: the viewed one, or the head. */
  rev: number | null;
  draft: Draft;
  /** The draft exactly as it will be committed: with its label and base revision. */
  request: { base_rev: number; label: string; operations: Draft["operations"] } | null;
  preview: PreviewState;
  /** The preview belongs to the current draft and head, so Apply commits what it shows. */
  previewCurrent: boolean;
  locked: string | null;
  busy: boolean;
  editable: boolean;
  commit: () => Promise<void>;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  reload: () => Promise<void>;
  notifyProblem: (title: string, error: unknown) => void;
}

const Context = createContext<Workbench | null>(null);

export function useWorkbench(): Workbench {
  const value = useContext(Context);
  if (value === null) {
    throw new Error("useWorkbench outside WorkbenchProvider");
  }
  return value;
}

function problemDetails(problem: Problem): string[] {
  return problem.errors.map((e) =>
    [e.pointer ?? e.parameter ?? "", e.message].filter((x) => x !== "").join(": "),
  );
}

export function WorkbenchProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const queryClient = useQueryClient();
  const sid = state.scenarioId;
  const historyQuery = useHistory(sid);
  const history = historyQuery.data?.scenario.id === sid ? historyQuery.data : undefined;
  const headRev = history?.scenario.head_rev ?? null;
  const rev = state.viewRev ?? headRev;
  const draft = (sid !== null ? state.drafts[sid] : undefined) ?? EMPTY_DRAFT;
  const locked = sid !== null ? (state.locks[sid] ?? null) : null;
  const [busy, setBusy] = useState(false);
  const editable = sid !== null && headRev !== null && state.viewRev === null && locked === null && !busy;

  const request = useMemo(() => {
    if (headRev === null || draft.operations.length === 0) {
      return null;
    }
    const label = draft.label.trim() || defaultLabel(draft.operations, formatTimetableTime);
    return { base_rev: headRev, label, operations: draft.operations };
  }, [headRev, draft]);
  // The preview also returns the views on display, so a change of view or corridor
  // asks for a new preview. Only `request` is ever committed.
  const views = useMemo(
    () => ({
      corridor: state.corridor,
      kind: state.occupationKind,
      location: state.occupationLocation,
    }),
    [state.corridor, state.occupationKind, state.occupationLocation],
  );
  const previewKey =
    sid !== null && request !== null ? stableStringify({ sid, request, views }) : null;

  // --- drafts follow the revision they were started on --------------------------------
  // Undo and redo are disabled while there is a draft and a commit discards it, so a
  // new head under a draft was written elsewhere. The draft is then set aside rather
  // than silently applied to a timetable the planner has not seen.
  const draftBase = sid !== null ? state.draftBases[sid] : undefined;
  const hasDraft = draft.operations.length > 0;
  useEffect(() => {
    // While a write is in flight or being reconciled, the head moves for known reasons.
    if (sid === null || headRev === null || !hasDraft || locked !== null || busy) {
      return;
    }
    if (draftBase === undefined) {
      dispatch({ type: "set-draft-base", sid, rev: headRev });
    } else if (draftBase !== headRev) {
      dispatch({ type: "set-aside", sid, value: { draft, baseRev: draftBase } });
      dispatch({ type: "discard-draft", sid });
      dispatch({
        type: "notify",
        notice: {
          tone: "warning",
          text:
            `The scenario changed elsewhere (now revision ${headRev}). ` +
            "Your draft was set aside; review it against the new revision before applying.",
        },
      });
    }
  }, [sid, headRev, hasDraft, draftBase, draft, locked, busy]);

  // --- previews: ordered, debounced, scoped to the scenario, head and draft --------------
  const sequencer = useRef(new PreviewSequencer());
  const current = useRef({ scenarioId: sid, headRev, key: previewKey ?? "" });
  useLayoutEffect(() => {
    current.current = { scenarioId: sid, headRev, key: previewKey ?? "" };
  });
  const [preview, setPreview] = useState<PreviewState>(IDLE);
  // Without a draft there is nothing to preview; forget the last result so that a
  // later draft never shows it, even briefly.
  if (previewKey === null && preview !== IDLE) {
    setPreview(IDLE);
  }

  useEffect(() => {
    if (sid === null || request === null || previewKey === null || headRev === null) {
      sequencer.current.cancelAll();
      return;
    }
    const controller = new AbortController();
    const ticket = sequencer.current.issue(sid, headRev, previewKey);
    const timer = window.setTimeout(() => {
      api()
        .call("POST /api/scenarios/{scenario_id}/edits:preview", {
          path: { scenario_id: sid },
          query: {
            ...(views.corridor === null ? {} : { corridor: views.corridor }),
            occupation: true,
            kind: views.kind,
            ...(views.location === null ? {} : { location: views.location }),
          },
          body: request,
          signal: controller.signal,
        })
        .then(
          (result) => {
            if (sequencer.current.accepts(ticket, current.current)) {
              setPreview({ status: "ok", sid, headRev, key: ticket.key, result, problem: null });
            }
          },
          (error: unknown) => {
            if (controller.signal.aborted || !sequencer.current.accepts(ticket, current.current)) {
              return;
            }
            const problem =
              error instanceof ApiError
                ? error.problem
                : {
                    type: "urn:switchyard:problem:transport",
                    title: "No connection",
                    status: 0,
                    detail: String(error),
                    errors: [],
                  };
            if (problem.type.endsWith(":stale-revision")) {
              void queryClient.invalidateQueries({ queryKey: keys.history(sid) });
            }
            setPreview({ status: "error", sid, headRev, key: ticket.key, result: null, problem });
          },
        );
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [sid, headRev, request, previewKey, views, queryClient]);

  const previewCurrent = preview.status === "ok" && preview.key === previewKey;

  // --- writes ---------------------------------------------------------------------------
  const notify = useCallback(
    (tone: "info" | "success" | "warning" | "error", text: string, details?: string[]) =>
      dispatch({ type: "notify", notice: details ? { tone, text, details } : { tone, text } }),
    [],
  );

  const notifyProblem = useCallback(
    (title: string, error: unknown) => {
      if (error instanceof ApiError) {
        notify("error", `${title}: ${error.problem.detail}`, problemDetails(error.problem));
      } else {
        notify("error", `${title}: ${String(error)}`);
      }
    },
    [notify],
  );

  const refresh = useCallback(
    async (scenario: number): Promise<History> => {
      await queryClient.invalidateQueries({ queryKey: keys.scenarios });
      return queryClient.fetchQuery({
        queryKey: keys.history(scenario),
        queryFn: () =>
          api().call("GET /api/scenarios/{scenario_id}/revisions", {
            path: { scenario_id: scenario },
          }),
        staleTime: 0,
      });
    },
    [queryClient],
  );

  const reportCommitted = useCallback(
    (result: CommitResult, what: string) => {
      if (result.validation.status === "failed") {
        notify("warning", `${what} saved as revision ${result.committed.rev}, but validation failed`, [
          result.validation.detail,
        ]);
      } else {
        const verdict = result.validation.report.verdict;
        notify("success", `${what} saved as revision ${result.committed.rev} · ${verdict}`);
      }
    },
    [notify],
  );

  /** After an uncertain write: reload and lock until the scenario's state is known. */
  const recover = useCallback(
    async (scenario: number, onReloaded: (history: History) => Promise<void>) => {
      dispatch({ type: "lock", sid: scenario, reason: "Checking whether the change was saved…" });
      for (let attempt = 0; attempt < 5; attempt += 1) {
        try {
          const reloaded = await refresh(scenario);
          await onReloaded(reloaded);
          dispatch({ type: "unlock", sid: scenario });
          return;
        } catch {
          await new Promise((resolve) => window.setTimeout(resolve, 600 * (attempt + 1)));
        }
      }
      dispatch({
        type: "lock",
        sid: scenario,
        reason: "The server cannot be reached. Reload to see whether the change was saved.",
      });
    },
    [refresh],
  );

  const commit = useCallback(async () => {
    if (sid === null || request === null || !previewCurrent) {
      return;
    }
    const scenario = sid;
    const sent = request;
    setBusy(true);
    try {
      const outcome = await settle(
        api().call("POST /api/scenarios/{scenario_id}/edits", {
          path: { scenario_id: scenario },
          body: sent,
        }),
      );
      switch (outcome.kind) {
        case "ok":
          dispatch({ type: "discard-draft", sid: scenario });
          reportCommitted(outcome.value, "Change");
          await refresh(scenario);
          break;
        case "stale":
          dispatch({
            type: "set-aside",
            sid: scenario,
            value: { draft: { label: sent.label, operations: sent.operations }, baseRev: sent.base_rev },
          });
          dispatch({ type: "discard-draft", sid: scenario });
          notify(
            "warning",
            `The scenario changed elsewhere (now revision ${outcome.headRev ?? "?"}). ` +
              "Your draft was set aside; review it against the new revision before applying.",
          );
          await refresh(scenario);
          break;
        case "rejected":
          notify("error", `Not applied: ${outcome.problem.detail}`, problemDetails(outcome.problem));
          break;
        case "uncertain":
          await recover(scenario, async (reloaded) => {
            const following = reloaded.revisions.find((r) => r.rev === sent.base_rev + 1);
            const batch =
              following?.kind === "edit"
                ? await api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/batch", {
                    path: { scenario_id: scenario, rev: following.rev },
                  })
                : null;
            const verdict = reconcileEdit(reloaded, sent.base_rev, sent, batch);
            if (verdict.kind === "committed") {
              dispatch({ type: "discard-draft", sid: scenario });
              notify("success", `The connection failed, but the change was saved as revision ${verdict.rev}.`);
            } else if (verdict.kind === "not-committed") {
              notify("warning", "The change was not saved. Your draft is unchanged; apply it again.");
            } else {
              dispatch({
                type: "set-aside",
                sid: scenario,
                value: { draft: { label: sent.label, operations: sent.operations }, baseRev: sent.base_rev },
              });
              dispatch({ type: "discard-draft", sid: scenario });
              notify(
                "warning",
                `The scenario changed elsewhere (now revision ${verdict.headRev}); your draft was set aside.`,
              );
            }
          });
          break;
      }
    } finally {
      setBusy(false);
    }
  }, [sid, request, previewCurrent, refresh, recover, reportCommitted, notify]);

  const step = useCallback(
    async (kind: "undo" | "redo") => {
      if (sid === null || headRev === null) {
        return;
      }
      const scenario = sid;
      const base = headRev;
      setBusy(true);
      try {
        const args = { path: { scenario_id: scenario }, body: { base_rev: base } };
        const outcome = await settle(
          kind === "undo"
            ? api().call("POST /api/scenarios/{scenario_id}/undo", args)
            : api().call("POST /api/scenarios/{scenario_id}/redo", args),
        );
        const name = kind === "undo" ? "Undo" : "Redo";
        if (outcome.kind === "ok") {
          reportCommitted(outcome.value, name);
          await refresh(scenario);
        } else if (outcome.kind === "stale") {
          notify(
            "warning",
            `The scenario changed elsewhere (now revision ${outcome.headRev ?? "?"}); ${kind} was not applied.`,
          );
          await refresh(scenario);
        } else if (outcome.kind === "rejected") {
          notify("error", outcome.problem.detail);
        } else {
          await recover(scenario, async (reloaded) => {
            const following = reloaded.revisions.find((r) => r.rev === base + 1);
            notify(
              following?.kind === kind ? "success" : "warning",
              following?.kind === kind
                ? `The connection failed, but ${kind} was saved as revision ${following.rev}.`
                : `${name} was not saved.`,
            );
          });
        }
      } finally {
        setBusy(false);
      }
    },
    [sid, headRev, refresh, recover, reportCommitted, notify],
  );

  const reload = useCallback(async () => {
    if (sid !== null) {
      await recover(sid, async () => {});
    }
  }, [sid, recover]);

  const value: Workbench = {
    state,
    dispatch,
    history,
    headRev,
    rev,
    draft,
    request,
    // A result computed for another scenario or head is never shown, even while
    // the next preview is pending.
    // The result on display may be for an earlier version of the draft while the
    // next preview is pending; one computed for another scenario or head never is.
    preview:
      previewKey === null
        ? IDLE
        : preview.sid !== sid || preview.headRev !== headRev
          ? { ...IDLE, status: "pending" }
          : preview.key === previewKey
            ? preview
            : { ...preview, status: "pending", problem: null },
    previewCurrent,
    locked,
    busy,
    editable,
    commit,
    undo: () => step("undo"),
    redo: () => step("redo"),
    reload,
    notifyProblem,
  };
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
