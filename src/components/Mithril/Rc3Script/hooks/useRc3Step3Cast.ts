'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { readStep3Cast, type Step3CastScene, type Step3RecordList } from '../utils/step3RecordsApi';
import { failureOf, type Step3Failure } from './useRc3Step3Records';

/**
 * S3-207 (G-03): which characters share which scenes of the run the page shows, for the cast side by side. Read only
 * while `enabled` (the character page's switch, `step3Records`) and with a run: off, nothing is fetched. Read again when
 * `refresh` changes (`castRefreshKey`). Only the latest request's answer is taken, and a new run never shows the old
 * run's scenes (S207-R-L2).
 */

/**
 * What the cast depends on, as the page knows it: the records and their versions, and how many approvals and answers
 * the page has had taken (`decided`), since an answer can link an ID to an existing version without changing any record
 * the list shows (S207-R-L3). A typed value changes no link, so it is not in the key.
 */
export function castRefreshKey(list: Step3RecordList | null, decided: number): string {
  if (!list) return '';
  return [decided, ...list.records.map((r) => `${r.recordKey}:${(r.content?.states ?? []).map((s) => s.stateKey).join(',')}`)].join('|');
}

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
  // Every request gets the next number; an answer is taken only while its number is the latest.
  const latest = useRef(0);

  const reload = useCallback(async () => {
    if (!target || !projectId || !runId) return;
    const mine = ++latest.current;
    setLoading(true);
    try {
      const read = await readStep3Cast(projectId, runId);
      if (latest.current !== mine) return;
      setScenes(Array.isArray(read?.scenes) ? read.scenes : []);
      setFailure(null);
    } catch (error) {
      if (latest.current === mine) {
        setScenes(null);
        setFailure(failureOf(error));
      }
    } finally {
      if (latest.current === mine) setLoading(false);
    }
  }, [target, projectId, runId]);

  // A new run (or project, or the switch): the old run's scenes and any answer still on its way are dropped.
  useEffect(() => {
    latest.current += 1;
    setScenes(null);
    setFailure(null);
    setLoading(false);
  }, [target]);

  useEffect(() => {
    if (target) void reload();
  }, [target, refresh, reload]);

  return { scenes, loading, failure, hasRun: Boolean(enabled && projectId && runId), reload };
}
