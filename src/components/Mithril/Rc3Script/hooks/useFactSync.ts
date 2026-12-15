import { useCallback, useEffect, useState } from 'react';
import { getFactSync, type FactSyncReport } from '@/lib/rc4/factSync';

export interface FactSyncState {
  /** The server's answer for this episode and this refresh; null while it is read, when off, or when the read failed. */
  report: FactSyncReport | null;
  /** The last read failed (the page then says it could not check, never "up to date"). */
  failed: boolean;
  /** Read again now. */
  again: () => void;
}

/**
 * Slice 6: which outputs of this episode were made from approved facts that changed since. Read only while `enabled`
 * (the server's `factSync`) and with a project, a run, a direction and a storyboard; with a plan, its clips and finished
 * videos too. Read again when `refresh` changes (a frame was rewritten, a picture or a clip made, a video finished) or
 * on `again`. An answer for another episode or an earlier refresh is never shown: right after a change it may be wrong.
 */
export function useFactSync(
  projectId: string | null,
  runId: string | null,
  directionId: string | null,
  storyboardId: string | null,
  planId: string | null,
  enabled: boolean,
  refresh: unknown
): FactSyncState {
  const [asked, setAsked] = useState(0);
  const [answer, setAnswer] = useState<{ key: string; value: FactSyncReport | null } | null>(null);
  const target =
    enabled && projectId && runId && directionId && storyboardId
      ? `${projectId}/${runId}/${directionId}/${storyboardId}/${planId ?? ''}`
      : null;
  const key = target ? `${target}#${String(refresh)}#${asked}` : null;

  useEffect(() => {
    if (!key || !projectId || !runId || !directionId || !storyboardId) return;
    let live = true;
    getFactSync({ projectId, runId, directionId, storyboardId, planId })
      .then((value) => {
        if (live) setAnswer({ key, value });
      })
      .catch(() => {
        if (live) setAnswer({ key, value: null });
      });
    return () => {
      live = false;
    };
  }, [key, projectId, runId, directionId, storyboardId, planId]);

  const again = useCallback(() => setAsked((n) => n + 1), []);
  const mine = key !== null && answer?.key === key ? answer : null;
  return { report: mine?.value ?? null, failed: mine !== null && mine.value === null, again };
}
