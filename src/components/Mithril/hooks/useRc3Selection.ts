import { useCallback, useMemo, useState } from 'react';

/**
 * RC3 step selection (#991 D6): which approved run / direction / storyboard the later RC3
 * steps work on. null = "no pick, use the newest approved" (see `pickApproved`). Held in
 * memory and tied to one project: switching project drops it, a reload drops it (accepted).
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

export function useRc3Selection(projectId: string | null): {
  rc3Selection: Rc3Selection;
  setRc3Selection: (patch: Partial<Rc3Selection>) => void;
} {
  // The project id travels with the value, so a stale pick can never be read for another project.
  const [state, setState] = useState<{ projectId: string | null; value: Rc3Selection }>({
    projectId,
    value: EMPTY_RC3_SELECTION,
  });

  const rc3Selection = useMemo(
    () => (state.projectId === projectId ? state.value : EMPTY_RC3_SELECTION),
    [state, projectId]
  );

  const setRc3Selection = useCallback(
    (patch: Partial<Rc3Selection>) => {
      setState((prev) => {
        const base = prev.projectId === projectId ? prev.value : EMPTY_RC3_SELECTION;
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
