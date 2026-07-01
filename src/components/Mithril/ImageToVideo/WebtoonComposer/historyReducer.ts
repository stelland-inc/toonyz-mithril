import { useCallback, useReducer } from 'react';
import { webtoonComposerReducer, initialState } from './reducer';
import type { WebtoonComposerAction } from './reducer';
import type { WebtoonComposerState } from './types';

/**
 * Undoable history wrapper around `webtoonComposerReducer`. Does not alter
 * that reducer's action API or per-action logic — this file only adds a
 * past/present/future envelope around it.
 */
export interface WebtoonComposerHistoryState {
  past: WebtoonComposerState[];
  present: WebtoonComposerState;
  future: WebtoonComposerState[];
  /** `present` snapshot captured at `BEGIN_GESTURE`; non-null while a gesture
   *  (drag/resize/rotate) is in progress. While active, all intervening
   *  actions are treated as passthrough regardless of their classification
   *  below — `COMMIT_GESTURE` pushes this single baseline as one checkpoint. */
  gestureBaseline: WebtoonComposerState | null;
}

export type HistoryAction =
  | WebtoonComposerAction
  | { type: 'UNDO' }
  | { type: 'REDO' }
  | { type: 'BEGIN_GESTURE' }
  | { type: 'COMMIT_GESTURE' };

/** Max number of past snapshots retained; oldest entries drop first. */
const MAX_HISTORY = 50;

const initialHistoryState: WebtoonComposerHistoryState = {
  past: [],
  present: initialState,
  future: [],
  gestureBaseline: null,
};

/**
 * How each `WebtoonComposerAction` type affects the undo/redo envelope:
 *
 * - `checkpoint`: push the OLD `present` onto `past` (capped at
 *   `MAX_HISTORY`), apply the action to get the new `present`, clear
 *   `future`. This is a "real" user edit that should be undoable.
 * - `passthrough`: apply the action to get the new `present`, but leave
 *   `past`/`future` completely untouched. Used for transient UI/loading
 *   state that should never create an undo step nor clobber an existing
 *   redo stack.
 * - `reset`: clear both `past` and `future`, then apply the action. Used
 *   for project-load / restore-from-save actions where undoing past the
 *   load doesn't make sense.
 *
 * This is a `Record` over the full `WebtoonComposerAction['type']` union, so
 * adding a new action type to `reducer.ts` without adding an entry here is a
 * compile error (exhaustiveness is enforced by the type system).
 */
type HistoryClassification = 'checkpoint' | 'passthrough' | 'reset';

const actionClassification: Record<WebtoonComposerAction['type'], HistoryClassification> = {
  // Project-load / restore-from-save: reset history entirely. These fire ONLY
  // in the load effect (per projectId), so resetting is safe.
  SET_DATA: 'reset',
  RESTORE_SETTINGS: 'reset',

  // System-driven, non-user actions that can fire on ANY stitch/decode — not
  // just at load — so they must NOT touch history. SEED_BUBBLE_OVERRIDES seeds
  // auto-positions on every stitch; PATCH_PANEL_DIMS self-heals natural dims on
  // image decode. Classifying these as `reset` (as they once were) wiped the
  // undo stack right after each edit-triggered restitch, so no edit was ever
  // undoable. They are idempotent state writes: apply, but leave history alone.
  SEED_BUBBLE_OVERRIDES: 'passthrough',
  PATCH_PANEL_DIMS: 'passthrough',

  // Transient UI/loading state: never an undo step, never clears redo.
  SET_LOADING: 'passthrough',
  SET_STITCHING: 'passthrough',
  SET_EXPORTING: 'passthrough',
  SET_STATUS: 'passthrough',
  SET_SLICES: 'passthrough',
  // Excluded from history in v1 per the epic (external S3 side effects).
  UPDATE_BUBBLE_IMAGE: 'passthrough',

  // Real user edits: undoable checkpoints.
  SET_PANEL_ORDER: 'checkpoint',
  SET_CONFIG: 'checkpoint',
  // New in #463: explicit page-break edits are real user edits.
  SET_PAGE_BREAKS: 'checkpoint',
  ADD_PAGE_BREAK: 'checkpoint',
  REMOVE_PAGE_BREAK: 'checkpoint',
  SET_CANVAS_SECTION_COLOR: 'checkpoint',
  RESET_CANVAS_SECTION_COLORS: 'checkpoint',
  SET_BUBBLE_OVERRIDE: 'checkpoint',
  RESET_BUBBLE_OVERRIDES: 'checkpoint',
  SET_PANEL_OVERRIDE: 'checkpoint',
  RESET_PANEL_OVERRIDES: 'checkpoint',
  TOGGLE_BUBBLE_HIDDEN: 'checkpoint',
  CLEAR_HIDDEN_BUBBLES: 'checkpoint',
  ADD_SFX: 'checkpoint',
  // Mid-gesture dispatches of these are coalesced into a single checkpoint by
  // BEGIN_GESTURE/COMMIT_GESTURE (see the `gestureBaseline` override in the
  // `default` branch below) — this classification only applies when no
  // gesture is active (e.g. a non-drag programmatic update).
  UPDATE_SFX: 'checkpoint',
  DELETE_SFX: 'checkpoint',
};

function pushPast(past: WebtoonComposerState[], entry: WebtoonComposerState): WebtoonComposerState[] {
  const next = [...past, entry];
  if (next.length > MAX_HISTORY) {
    return next.slice(next.length - MAX_HISTORY);
  }
  return next;
}

export function webtoonComposerHistoryReducer(
  state: WebtoonComposerHistoryState,
  action: HistoryAction
): WebtoonComposerHistoryState {
  switch (action.type) {
    case 'UNDO': {
      // A gesture (drag/resize/rotate) is in progress — its checkpoint hasn't
      // been pushed yet, so undoing now would pop the wrong entry and, once
      // COMMIT_GESTURE later pushes the stale baseline, corrupt history
      // ordering. Treat as a no-op until the gesture commits.
      if (state.gestureBaseline !== null) return state;
      if (state.past.length === 0) return state;
      const previous = state.past[state.past.length - 1];
      const newPast = state.past.slice(0, -1);
      return {
        past: newPast,
        present: previous,
        future: [state.present, ...state.future],
        gestureBaseline: null,
      };
    }

    case 'REDO': {
      // Same rationale as UNDO above — don't redo mid-gesture.
      if (state.gestureBaseline !== null) return state;
      if (state.future.length === 0) return state;
      const next = state.future[0];
      const newFuture = state.future.slice(1);
      return {
        past: pushPast(state.past, state.present),
        present: next,
        future: newFuture,
        gestureBaseline: null,
      };
    }

    case 'BEGIN_GESTURE': {
      // First begin wins — a stray/duplicate begin before the matching commit
      // must not overwrite the true starting snapshot of the gesture.
      if (state.gestureBaseline !== null) return state;
      return {
        ...state,
        gestureBaseline: state.present,
      };
    }

    case 'COMMIT_GESTURE': {
      if (state.gestureBaseline === null) return state;
      // No net change during the gesture (e.g. a plain click) — don't create
      // a spurious no-op undo entry.
      if (state.gestureBaseline === state.present) {
        return {
          ...state,
          gestureBaseline: null,
        };
      }
      return {
        past: pushPast(state.past, state.gestureBaseline),
        present: state.present,
        future: [],
        gestureBaseline: null,
      };
    }

    default: {
      const composerAction = action as WebtoonComposerAction;

      // While a gesture is active, every intervening action is a passthrough
      // regardless of its classification below — the single checkpoint is
      // created later by COMMIT_GESTURE using the captured baseline.
      if (state.gestureBaseline !== null) {
        return {
          ...state,
          present: webtoonComposerReducer(state.present, composerAction),
        };
      }

      const classification = actionClassification[composerAction.type];

      switch (classification) {
        case 'reset':
          return {
            past: [],
            present: webtoonComposerReducer(state.present, composerAction),
            future: [],
            gestureBaseline: null,
          };

        case 'passthrough':
          return {
            ...state,
            present: webtoonComposerReducer(state.present, composerAction),
          };

        case 'checkpoint':
        default:
          return {
            past: pushPast(state.past, state.present),
            present: webtoonComposerReducer(state.present, composerAction),
            future: [],
            gestureBaseline: null,
          };
      }
    }
  }
}

export function useWebtoonComposerHistory() {
  const [historyState, dispatch] = useReducer(webtoonComposerHistoryReducer, initialHistoryState);

  const undo = useCallback(() => {
    dispatch({ type: 'UNDO' });
  }, []);

  const redo = useCallback(() => {
    dispatch({ type: 'REDO' });
  }, []);

  const beginGesture = useCallback(() => {
    dispatch({ type: 'BEGIN_GESTURE' });
  }, []);

  const commitGesture = useCallback(() => {
    dispatch({ type: 'COMMIT_GESTURE' });
  }, []);

  return {
    state: historyState.present,
    dispatch,
    undo,
    redo,
    canUndo: historyState.past.length > 0,
    canRedo: historyState.future.length > 0,
    beginGesture,
    commitGesture,
  };
}
