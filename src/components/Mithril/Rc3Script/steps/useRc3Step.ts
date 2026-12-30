'use client';

import { useCallback } from 'react';

import { useProject } from '@/contexts/ProjectContext';
import { isRc3Enabled } from '@/lib/rc3/rc3Enabled';
import { useMithrilAuth } from '../../auth/MithrilAuthContext';
import { getStageIdByKey } from '../../config/projectTypes';
import { useMithril } from '../../MithrilContext';
import type { ImageModelChoice } from '../../services/firestore/types';
import { getProjectStylePrompt } from '../../Studio/styleConfig';

/** What every RC3 stepper step needs from the app (#991 D4–D6). */
export function useRc3Step() {
  const {
    projectType, setCurrentStage, rc3Selection, setRc3Selection, storySourceDigests, storySourceState,
    pipelineSettings, setPipelineSettings, pipelineSettingsLoaded,
  } = useMithril();
  const { currentProjectId, currentProject } = useProject();
  const { user } = useMithrilAuth();

  const approver = user ? { id: user.id, name: user.displayName || user.email } : null;
  const stageIdOf = useCallback((key: string) => getStageIdByKey(projectType, key), [projectType]);

  const saveArtStyle = useCallback(
    (text: string) => setPipelineSettings({ rc3ArtStyle: text.trim() }),
    [setPipelineSettings]
  );

  const saveImageModel = useCallback(
    (imageModel: ImageModelChoice) => setPipelineSettings({ imageModel }),
    [setPipelineSettings]
  );

  return {
    /** #1200: the saved picture model, undefined until the person picks. */
    imageModel: pipelineSettings?.imageModel,
    saveImageModel,
    /** #1156: the saved drawing style, "" when not set. */
    artStyle: pipelineSettings?.rc3ArtStyle ?? '',
    saveArtStyle,
    /** The saved style is read, so an empty `artStyle` means none. */
    artStyleLoaded: pipelineSettingsLoaded,
    /** The style text of the style pack picked at creation, "" when none. */
    packStyle: getProjectStylePrompt(currentProject),
    projectType,
    projectId: currentProjectId,
    /** Batch 11: the project's series, for series-wide data such as the voice cast. */
    seriesId: currentProject?.seriesId ?? null,
    /** #1105: `finalVideoUrl` as the project doc holds it (the legacy line). */
    finalVideoUrl: currentProject?.finalVideoUrl ?? null,
    enabled: isRc3Enabled(),
    approver,
    stageIdOf,
    goToStage: setCurrentStage,
    rc3Selection,
    setRc3Selection,
    /** Digests of the current story parts, so steps never default to a script from an earlier story. */
    sourceDigests: storySourceDigests ?? null,
    /** Audit RC3-03: digests plus the applied story's revision, so a run from an earlier story is known even
     *  while no split is loaded. */
    sourceState: storySourceState,
  };
}
