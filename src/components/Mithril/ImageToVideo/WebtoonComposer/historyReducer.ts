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
}

export type HistoryAction = WebtoonComposerAction | { type: 'UNDO' } | { type: 'REDO' };

/** Max number of past snapshots retained; oldest entries drop first. */
const MAX_HISTORY = 50;

const initialHistoryState: WebtoonComposerHistoryState = {
  past: [],
  present: initialState,
  future: [],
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
  // Project-load / restore-from-save: reset history entirely.
  SET_DATA: 'reset',
  RESTORE_SETTINGS: 'reset',
  SEED_BUBBLE_OVERRIDES: 'reset',
  PATCH_PANEL_DIMS: 'reset',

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
  SET_CANVAS_SECTION_COLOR: 'checkpoint',
  RESET_CANVAS_SECTION_COLORS: 'checkpoint',
  SET_BUBBLE_OVERRIDE: 'checkpoint',
  RESET_BUBBLE_OVERRIDES: 'checkpoint',
  SET_PANEL_OVERRIDE: 'checkpoint',
  RESET_PANEL_OVERRIDES: 'checkpoint',
  TOGGLE_BUBBLE_HIDDEN: 'checkpoint',
  CLEAR_HIDDEN_BUBBLES: 'checkpoint',
  ADD_SFX: 'checkpoint',
  // TODO(#458): gesture coalescing — mid-drag SET_PANEL_OVERRIDE/SET_BUBBLE_OVERRIDE
  // and UPDATE_SFX updates should collapse into a single checkpoint on commit
  // instead of one per intermediate update. Until #458 lands, every UPDATE_SFX
  // dispatch is its own checkpoint.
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
      if (state.past.length === 0) return state;
      const previous = state.past[state.past.length - 1];
      const newPast = state.past.slice(0, -1);
      return {
        past: newPast,
        present: previous,
        future: [state.present, ...state.future],
      };
    }

    case 'REDO': {
      if (state.future.length === 0) return state;
      const next = state.future[0];
      const newFuture = state.future.slice(1);
      return {
        past: pushPast(state.past, state.present),
        present: next,
        future: newFuture,
      };
    }

    default: {
      const composerAction = action as WebtoonComposerAction;
      const classification = actionClassification[composerAction.type];

      switch (classification) {
        case 'reset':
          return {
            past: [],
            present: webtoonComposerReducer(state.present, composerAction),
            future: [],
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

  return {
    state: historyState.present,
    dispatch,
    undo,
    redo,
    canUndo: historyState.past.length > 0,
    canRedo: historyState.future.length > 0,
  };
}
