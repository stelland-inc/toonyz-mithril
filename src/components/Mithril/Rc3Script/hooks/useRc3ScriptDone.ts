'use client';

import { useEffect, useMemo, useState } from 'react';

import { subscribeToRc3Runs } from '../../services/firestore/rc3Runs';
import type { Rc3Run } from '../../services/firestore/types';
import { hasUsableApprovedScript } from '../../storySetup/stageCompletion';
import type { SourceState } from '../utils/sourceVersion';

/**
 * Audit F9: whether an RC3 project has an approved script its later steps can use (approved, and not written from
 * an earlier story). The step bar shows the Script step as done only then. False while disabled or loading.
 */
export function useRc3ScriptDone(projectId: string | null, enabled: boolean, story: SourceState | null): boolean {
  const [runs, setRuns] = useState<Rc3Run[]>([]);
  const live = enabled && projectId !== null;

  useEffect(() => {
    setRuns([]);
    if (!live || projectId === null) return;
    return subscribeToRc3Runs(projectId, setRuns);
  }, [live, projectId]);

  return useMemo(() => live && hasUsableApprovedScript(runs, story), [live, runs, story]);
}
