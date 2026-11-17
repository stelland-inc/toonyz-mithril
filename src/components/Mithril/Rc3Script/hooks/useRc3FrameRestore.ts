import { useCallback, useState } from 'react';

/**
 * Bring an earlier RC3 first frame back (#1019).
 *
 * A plain synchronous POST to the restore proxy: the backend swaps the image in one
 * transaction and the frame subscription brings the result back, so this hook writes nothing
 * to Firestore. There is no job to track, so none of the orchestrator snapshot-race refs apply.
 * On failure it keeps the backend's error code (and the shot it belongs to) so the card can
 * show a localized message for it.
 */

export type Rc3FrameRestoreResult = { success: true; imageKey: string } | { success: false; code: string };

interface UseRc3FrameRestoreOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
}

export const RC3_FRAME_RESTORE_NETWORK_ERROR = 'network_error';
const GENERIC_ERROR = 'restore_failed';

export function useRc3FrameRestore({ projectId, runId, directionId, storyboardId }: UseRc3FrameRestoreOptions) {
  const [saving, setSaving] = useState(false);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [errorShotId, setErrorShotId] = useState<string | null>(null);

  const clearError = useCallback(() => {
    setErrorCode(null);
    setErrorShotId(null);
  }, []);

  /** `imageKey` is the history entry to restore; `baseImageKey` is the frame's current `imageKey`. */
  const restore = useCallback(
    async (shotId: string, imageKey: string, baseImageKey: string): Promise<Rc3FrameRestoreResult> => {
      if (!projectId || !runId || !directionId || !storyboardId) {
        return { success: false, code: GENERIC_ERROR };
      }
      setSaving(true);
      clearError();

      const fail = (code: string): Rc3FrameRestoreResult => {
        setErrorCode(code);
        setErrorShotId(shotId);
        return { success: false, code };
      };

      try {
        const response = await fetch('/api/rc3-frame/orchestrator/restore', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId, shotId, imageKey, baseImageKey }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          return fail(typeof data.code === 'string' ? data.code : GENERIC_ERROR);
        }
        return { success: true, imageKey: data.imageKey };
      } catch {
        return fail(RC3_FRAME_RESTORE_NETWORK_ERROR);
      } finally {
        setSaving(false);
      }
    },
    [projectId, runId, directionId, storyboardId, clearError]
  );

  return { restore, saving, errorCode, errorShotId, clearError };
}
