import { useCallback, useEffect, useMemo, useState } from 'react';

import { readRc3Picks, writeRc3Picks } from './rc3SelectionStorage';

/**
 * RC3 step selection (#991 D6): which approved run / direction / storyboard the later RC3
 * steps work on. null = "no pick, use the newest approved" (see `pickApproved`). Tied to one
 * project. The part and the four picks are kept per project in this browser (rc3SelectionStorage),
 * so a reload keeps them; a kept pick that is no longer usable falls back in the pickers.
 */
export interface Rc3Selection {
  /**
   * Story Splitter part picked on the script step (0-based). Later steps default to the newest
   * approved run of this part, else the newest approved run of any part. null = no part picked.
   */
  partIndex: number | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  /**
   * Video plan picked on the video step (#1017 D2). The final cut uses it, else the newest plan of
   * the storyboard. Cleared whenever the run, direction or storyboard changes.
   */
  planId: string | null;
  /**
   * #1030 R8: a dialogue beat to open in the script step's beat editor ("Shorten the line" on
   * the video step). The script step opens it once and clears it.
   */
  focusBeat?: { runId: string; beatId: string } | null;
  /**
   * #1033 D12: a character row to show on the Sheets step ("Change voice" on the video step).
   * The Sheets step scrolls to it once and clears it.
   */
  focusVoice?: { variantId: string } | null;
}

export const EMPTY_RC3_SELECTION: Rc3Selection = {
  partIndex: null,
  runId: null,
  directionId: null,
  storyboardId: null,
  planId: null,
  focusBeat: null,
  focusVoice: null,
};

const PLAN_PARENTS = ['runId', 'directionId', 'storyboardId'] as const;

/** The selection a project starts with: its kept picks, else nothing picked. */
function initialSelection(projectId: string | null): Rc3Selection {
  const kept = readRc3Picks(projectId);
  return kept ? { ...EMPTY_RC3_SELECTION, ...kept } : EMPTY_RC3_SELECTION;
}

export function useRc3Selection(projectId: string | null): {
  rc3Selection: Rc3Selection;
  setRc3Selection: (patch: Partial<Rc3Selection>) => void;
} {
  // The project id travels with the value, so a stale pick can never be read for another project.
  const [state, setState] = useState<{ projectId: string | null; value: Rc3Selection }>(() => ({
    projectId,
    value: initialSelection(projectId),
  }));

  // Another project: start from its own kept picks.
  const fallback = useMemo(
    () => (state.projectId === projectId ? null : initialSelection(projectId)),
    [state.projectId, projectId]
  );
  const rc3Selection = state.projectId === projectId ? state.value : (fallback ?? EMPTY_RC3_SELECTION);

  // Keep the picks the producer made (never on a project switch before any pick: that state is not this project's).
  useEffect(() => {
    if (state.projectId !== projectId) return;
    const { partIndex, runId, directionId, storyboardId, planId } = state.value;
    writeRc3Picks(projectId, { partIndex, runId, directionId, storyboardId, planId });
  }, [state, projectId]);

  const setRc3Selection = useCallback(
    (patch: Partial<Rc3Selection>) => {
      setState((prev) => {
        const base = prev.projectId === projectId ? prev.value : initialSelection(projectId);
        const next = { ...base, ...patch };
        // A plan belongs to one storyboard: a new parent drops it unless the patch sets one.
        if (!('planId' in patch) && PLAN_PARENTS.some((key) => next[key] !== base[key])) {
          next.planId = null;
        }
        return { projectId, value: next };
      });
    },
    [projectId]
  );

  return { rc3Selection, setRc3Selection };
}
