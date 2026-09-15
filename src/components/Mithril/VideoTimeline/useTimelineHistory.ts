"use client";

import { useCallback, useState } from "react";

const MAX_HISTORY = 50;

interface HistoryState<T> {
  past: T[];
  present: T;
  future: T[];
}

/**
 * A single undo/redo stack over one piece of state. Callers decide when a
 * change is "commit-worthy" (call `commit`) vs. a transient in-progress
 * preview that shouldn't create a history entry (just update local state
 * and commit once at the end of the gesture).
 */
export function useUndoableState<T>(initial: T) {
  const [history, setHistory] = useState<HistoryState<T>>({ past: [], present: initial, future: [] });

  const commit = useCallback((next: T) => {
    setHistory((h) => {
      if (next === h.present) return h;
      const past = [...h.past, h.present].slice(-MAX_HISTORY);
      return { past, present: next, future: [] };
    });
  }, []);

  const undo = useCallback(() => {
    setHistory((h) => {
      if (h.past.length === 0) return h;
      const previous = h.past[h.past.length - 1];
      return { past: h.past.slice(0, -1), present: previous, future: [h.present, ...h.future] };
    });
  }, []);

  const redo = useCallback(() => {
    setHistory((h) => {
      if (h.future.length === 0) return h;
      const [next, ...rest] = h.future;
      return { past: [...h.past, h.present], present: next, future: rest };
    });
  }, []);

  return {
    state: history.present,
    commit,
    undo,
    redo,
    canUndo: history.past.length > 0,
    canRedo: history.future.length > 0,
  };
}
