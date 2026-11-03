import { useCallback, useState } from 'react';
import type { Rc3FrameTextField } from '../../services/firestore/types';

/**
 * Edit one RC3 storyboard frame's text, or reset it to the model storyboard (#997).
 *
 * A plain synchronous POST to the edit proxy: the backend checks the change and writes the
 * storyboard doc, and the storyboard subscription brings the result back. There is no job to
 * track, so none of the orchestrator snapshot-race refs apply.
 */

/** Only the fields that changed. */
export type Rc3StoryboardEditFields = Partial<Record<Rc3FrameTextField, string>>;

export type Rc3StoryboardEditResult =
  | { success: true; storyboardDigest: string }
  | { success: false; code: string; errors: string[] };

interface UseRc3StoryboardEditOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  /** `storyboard.storyboardDigest` the PD is looking at: the optimistic lock. */
  baseDigest: string | null;
}

const NETWORK_ERROR = 'network_error';
const CONFLICT_CODES = ['storyboard_changed', 'direction_changed', 'script_changed'];

export function useRc3StoryboardEdit({
  projectId,
  runId,
  directionId,
  storyboardId,
  baseDigest,
}: UseRc3StoryboardEditOptions) {
  const [pending, setPending] = useState(false);
  const [errorCodes, setErrorCodes] = useState<string[]>([]);
  const [errorShotId, setErrorShotId] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);

  const clearError = useCallback(() => {
    setErrorCodes([]);
    setErrorShotId(null);
    setConflict(false);
  }, []);

  const send = useCallback(
    async (shotId: string | null, body: Record<string, unknown>): Promise<Rc3StoryboardEditResult> => {
      if (!projectId || !runId || !directionId || !storyboardId || !baseDigest) {
        return { success: false, code: 'storyboard_not_editable', errors: [] };
      }
      setPending(true);
      clearError();

      const fail = (code: string, errors: string[], isConflict = false): Rc3StoryboardEditResult => {
        setErrorCodes(errors.length > 0 ? errors : [code]);
        setErrorShotId(shotId);
        setConflict(isConflict);
        return { success: false, code, errors };
      };

      try {
        const response = await fetch('/api/rc3-storyboard/orchestrator/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            projectId,
            runId,
            directionId,
            storyboardId,
            baseDigest,
            shotId: shotId ?? undefined,
            ...body,
          }),
        });
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          const code: string = typeof data.code === 'string' ? data.code : 'edit_failed';
          const errors: string[] = Array.isArray(data.errors) ? data.errors : [];
          return fail(code, errors, response.status === 409 && CONFLICT_CODES.includes(code));
        }
        return { success: true, storyboardDigest: data.storyboardDigest };
      } catch {
        return fail(NETWORK_ERROR, []);
      } finally {
        setPending(false);
      }
    },
    [projectId, runId, directionId, storyboardId, baseDigest, clearError]
  );

  const save = useCallback(
    (shotId: string, fields: Rc3StoryboardEditFields, reason?: string) => send(shotId, { fields, reason }),
    [send]
  );

  /** Reset one frame to the model storyboard, or the whole storyboard when `shotId` is omitted. */
  const reset = useCallback(
    (shotId?: string) => (shotId ? send(shotId, { reset: 'shot' }) : send(null, { reset: 'all' })),
    [send]
  );

  return { save, reset, pending, errorCodes, errorShotId, conflict, clearError };
}
