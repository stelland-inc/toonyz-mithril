'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { readStep3Cast, type Step3CastScene } from '../utils/step3RecordsApi';
import { failureOf, type Step3Failure } from './useRc3Step3Records';

/**
 * S3-207 (G-03): which characters share which scenes of the run the page shows, for the cast side by side. Read only
 * while `enabled` (the character page's switch, `step3Records`) and with a run: off, nothing is fetched. Read again when
 * `refresh` changes (the page passes what its records list is made of, so an answer that links an ID is seen).
 */

export interface UseRc3Step3Cast {
  /** The scenes, or null while nothing was read (no run, switched off, still reading, or the read failed). */
  scenes: Step3CastScene[] | null;
  loading: boolean;
  failure: Step3Failure | null;
  /** Whether there is a run to read the scenes of. */
  hasRun: boolean;
  reload: () => Promise<void>;
}

export function useRc3Step3Cast(
  projectId: string | null,
  runId: string | null,
  enabled: boolean,
  refresh = ''
): UseRc3Step3Cast {
  const [scenes, setScenes] = useState<Step3CastScene[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<Step3Failure | null>(null);
  const target = enabled && projectId && runId ? `${projectId}\n${runId}` : null;
  const current = useRef(target);
  current.current = target;

  const reload = useCallback(async () => {
    if (!target || !projectId || !runId) return;
    setLoading(true);
    try {
      const read = await readStep3Cast(projectId, runId);
      if (current.current !== target) return;
      setScenes(Array.isArray(read?.scenes) ? read.scenes : []);
      setFailure(null);
    } catch (error) {
      if (current.current === target) {
        setScenes(null);
        setFailure(failureOf(error));
      }
    } finally {
      if (current.current === target) setLoading(false);
    }
  }, [target, projectId, runId]);

  useEffect(() => {
    setScenes(null);
    setFailure(null);
    setLoading(false);
  }, [target]);

  useEffect(() => {
    if (target) void reload();
  }, [target, refresh, reload]);

  return { scenes, loading, failure, hasRun: Boolean(enabled && projectId && runId), reload };
}
