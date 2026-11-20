'use client';

import { useCallback } from 'react';

import { useProject } from '@/contexts/ProjectContext';
import { isRc3Enabled } from '@/lib/rc3/rc3Enabled';
import { useMithrilAuth } from '../../auth/MithrilAuthContext';
import { getStageIdByKey } from '../../config/projectTypes';
import { useMithril } from '../../MithrilContext';

/** What every RC3 stepper step needs from the app (#991 D4–D6). */
export function useRc3Step() {
  const { projectType, setCurrentStage, rc3Selection, setRc3Selection, storySourceDigests } = useMithril();
  const { currentProjectId, currentProject } = useProject();
  const { user } = useMithrilAuth();

  const approver = user ? { id: user.id, name: user.displayName || user.email } : null;
  const stageIdOf = useCallback((key: string) => getStageIdByKey(projectType, key), [projectType]);

  return {
    projectId: currentProjectId,
    /** Batch 11: the project's series, for series-wide data such as the voice cast. */
    seriesId: currentProject?.seriesId ?? null,
    enabled: isRc3Enabled(),
    approver,
    stageIdOf,
    goToStage: setCurrentStage,
    rc3Selection,
    setRc3Selection,
    /** Digests of the current story parts, so steps never default to a script from an earlier story. */
    sourceDigests: storySourceDigests ?? null,
  };
}
