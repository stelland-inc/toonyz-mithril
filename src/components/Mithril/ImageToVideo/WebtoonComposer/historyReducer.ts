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
 * Action types that must NOT become undo checkpoints and instead reset
 * history entirely (project-load / restore-from-save actions).
 *
 * STAND-IN NOTE: per the epic doc, `SEED_BUBBLE_OVERRIDES` and
 * `PATCH_PANEL_DIMS` are also load/self-heal actions and are included here
 * since it's a trivial addition. Every other action type is currently
 * treated as a checkpoint (pushed to `past`) regardless of whether it's a
 * "real" user edit. This everything-else-is-a-checkpoint split is a
 * temporary stand-in until issue #457 lands a proper action classification
 * map — replace this set-based check with that classification then.
 */
const HISTORY_RESET_ACTION_TYPES = new Set<HistoryAction['type']>([
  'SET_DATA',
  'RESTORE_SETTINGS',
  'SEED_BUBBLE_OVERRIDES',
  'PATCH_PANEL_DIMS',
]);

function isHistoryResetAction(type: HistoryAction['type']): boolean {
  return HISTORY_RESET_ACTION_TYPES.has(type);
}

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

      if (isHistoryResetAction(composerAction.type)) {
        return {
          past: [],
          present: webtoonComposerReducer(state.present, composerAction),
          future: [],
        };
      }

      return {
        past: pushPast(state.past, state.present),
        present: webtoonComposerReducer(state.present, composerAction),
        future: [],
      };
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
