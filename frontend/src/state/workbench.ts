import type { ResourceKind } from "../api/model";
import { addOperation, type Draft, EMPTY_DRAFT, type Operation, removeOperation } from "./draft";

export type MainView = "time-distance" | "occupation" | "schematic" | "compare";
export type SidePanel = "issues" | "train" | "disruptions" | "history";

export interface Selection {
  train: string | null;
  call: string | null;
  event: "arr" | "dep" | null;
  conflict: string | null;
  resource: { kind: ResourceKind; id: string } | null;
}

export interface Notice {
  id: number;
  tone: "info" | "success" | "warning" | "error";
  text: string;
  details?: string[];
}

/** A draft set aside because the scenario changed before it was applied. */
export interface SetAside {
  draft: Draft;
  baseRev: number;
}

export interface WorkbenchState {
  scenarioId: number | null;
  /** The revision on display; null follows the head. */
  viewRev: number | null;
  /** Drafts and locks are kept per scenario, so switching never mixes them up. */
  drafts: Record<number, Draft>;
  /** The head revision each scenario's draft was started on. */
  draftBases: Record<number, number>;
  locks: Record<number, string>;
  setAside: Record<number, SetAside>;
  selection: Selection;
  window: [number, number] | null;
  corridor: string | null;
  mainView: MainView;
  panel: SidePanel;
  compareBase: { sid: number; rev: number } | null;
  overlay: boolean;
  showBlocks: boolean;
  occupationKind: ResourceKind;
  occupationLocation: string | null;
  notices: Notice[];
}

export const NO_SELECTION: Selection = {
  train: null,
  call: null,
  event: null,
  conflict: null,
  resource: null,
};

export const initialState: WorkbenchState = {
  scenarioId: null,
  viewRev: null,
  drafts: {},
  draftBases: {},
  locks: {},
  setAside: {},
  selection: NO_SELECTION,
  window: null,
  corridor: null,
  mainView: "time-distance",
  panel: "issues",
  compareBase: null,
  overlay: false,
  showBlocks: false,
  occupationKind: "station_track",
  occupationLocation: null,
  notices: [],
};

export type Action =
  | { type: "open-scenario"; sid: number }
  | { type: "view-revision"; rev: number | null }
  | { type: "add-operation"; sid: number; op: Operation }
  | { type: "add-operations"; sid: number; ops: Operation[] }
  | { type: "replace-draft"; sid: number; draft: Draft }
  | { type: "remove-operation"; sid: number; index: number }
  | { type: "set-label"; sid: number; label: string }
  | { type: "discard-draft"; sid: number }
  | { type: "set-draft-base"; sid: number; rev: number }
  | { type: "set-aside"; sid: number; value: SetAside | null }
  | { type: "lock"; sid: number; reason: string }
  | { type: "unlock"; sid: number }
  | { type: "select"; selection: Partial<Selection> }
  | { type: "clear-selection" }
  | { type: "set-window"; window: [number, number] | null }
  | { type: "set-corridor"; corridor: string | null }
  | { type: "set-view"; view: MainView }
  | { type: "set-panel"; panel: SidePanel }
  | { type: "set-compare-base"; base: { sid: number; rev: number } | null }
  | { type: "toggle-overlay" }
  | { type: "toggle-blocks" }
  | { type: "set-occupation"; kind: ResourceKind; location: string | null }
  | { type: "notify"; notice: Omit<Notice, "id"> }
  | { type: "dismiss"; id: number };

let nextNotice = 1;

function without<T>(record: Record<number, T>, key: number): Record<number, T> {
  return Object.fromEntries(Object.entries(record).filter(([k]) => Number(k) !== key));
}

function withDraft(state: WorkbenchState, sid: number, draft: Draft): WorkbenchState {
  if (draft.operations.length === 0 && draft.label === "") {
    return { ...state, drafts: without(state.drafts, sid), draftBases: without(state.draftBases, sid) };
  }
  return { ...state, drafts: { ...state.drafts, [sid]: draft } };
}

function draftOf(state: WorkbenchState, sid: number): Draft {
  return state.drafts[sid] ?? EMPTY_DRAFT;
}

export function reducer(state: WorkbenchState, action: Action): WorkbenchState {
  switch (action.type) {
    case "open-scenario":
      if (action.sid === state.scenarioId) {
        return state;
      }
      return {
        ...state,
        scenarioId: action.sid,
        viewRev: null,
        selection: NO_SELECTION,
        window: null,
        corridor: null,
        compareBase: null,
        overlay: false,
        occupationLocation: null,
      };
    case "view-revision":
      return { ...state, viewRev: action.rev };
    case "add-operation": {
      const draft = draftOf(state, action.sid);
      return withDraft(state, action.sid, {
        ...draft,
        operations: addOperation(draft.operations, action.op),
      });
    }
    case "add-operations": {
      const draft = draftOf(state, action.sid);
      const operations = action.ops.reduce<Operation[]>(addOperation, draft.operations);
      return withDraft(state, action.sid, { ...draft, operations });
    }
    case "replace-draft":
      return withDraft(state, action.sid, action.draft);
    case "remove-operation": {
      const draft = draftOf(state, action.sid);
      return withDraft(state, action.sid, {
        ...draft,
        operations: removeOperation(draft.operations, action.index),
      });
    }
    case "set-label":
      return withDraft(state, action.sid, { ...draftOf(state, action.sid), label: action.label });
    case "discard-draft":
      return withDraft(state, action.sid, EMPTY_DRAFT);
    case "set-draft-base":
      return { ...state, draftBases: { ...state.draftBases, [action.sid]: action.rev } };
    case "set-aside":
      return {
        ...state,
        setAside:
          action.value === null
            ? without(state.setAside, action.sid)
            : { ...state.setAside, [action.sid]: action.value },
      };
    case "lock":
      return { ...state, locks: { ...state.locks, [action.sid]: action.reason } };
    case "unlock":
      return { ...state, locks: without(state.locks, action.sid) };
    case "select":
      return { ...state, selection: { ...state.selection, ...action.selection } };
    case "clear-selection":
      return { ...state, selection: NO_SELECTION };
    case "set-window":
      return { ...state, window: action.window };
    case "set-corridor":
      return { ...state, corridor: action.corridor };
    case "set-view":
      return { ...state, mainView: action.view };
    case "set-panel":
      return { ...state, panel: action.panel };
    case "set-compare-base":
      return { ...state, compareBase: action.base };
    case "toggle-overlay":
      return { ...state, overlay: !state.overlay };
    case "toggle-blocks":
      return { ...state, showBlocks: !state.showBlocks };
    case "set-occupation":
      return { ...state, occupationKind: action.kind, occupationLocation: action.location };
    case "notify": {
      const notice = { ...action.notice, id: nextNotice++ };
      return { ...state, notices: [...state.notices.slice(-4), notice] };
    }
    case "dismiss":
      return { ...state, notices: state.notices.filter((n) => n.id !== action.id) };
  }
}
