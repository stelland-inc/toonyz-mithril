import { useCallback, useState } from 'react';
import type { Rc3Acting, Rc3ShotTextField } from '../../services/firestore/types';

/**
 * Edit one RC3 direction shot, or reset it to the model direction (#996).
 *
 * A plain synchronous POST to the edit proxy: the backend checks the change and writes the
 * direction doc, and the direction subscription brings the result back. There is no job to track, so
 * none of the orchestrator snapshot-race refs apply.
 */

/** Only the fields that changed: the seven text fields, `acting` and `asset_ids`. */
export type Rc3DirectionEditFields = Partial<Record<Rc3ShotTextField, string>> & {
  acting?: Rc3Acting[];
  asset_ids?: string[];
};

export type Rc3DirectionEditResult =
  | { success: true; directionDigest: string }
  | { success: false; code: string; errors: string[] };

interface UseRc3DirectionEditOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  /** `direction.directionDigest` the PD is looking at: the optimistic lock. */
  baseDigest: string | null;
}

const NETWORK_ERROR = 'network_error';

export function useRc3DirectionEdit({ projectId, runId, directionId, baseDigest }: UseRc3DirectionEditOptions) {
  const [pending, setPending] = useState(false);
  const [errorCodes, setErrorCodes] = useState<string[]>([]);
  // The refusal's own code (`check_failed`, `direction_not_editable`, ...); `errorCodes` holds its check codes.
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [errorShotId, setErrorShotId] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);

  const clearError = useCallback(() => {
    setErrorCodes([]);
    setErrorCode(null);
    setErrorShotId(null);
    setConflict(false);
  }, []);

  const send = useCallback(
    async (shotId: string | null, body: Record<string, unknown>): Promise<Rc3DirectionEditResult> => {
      if (!projectId || !runId || !directionId || !baseDigest) {
        return { success: false, code: 'direction_not_editable', errors: [] };
      }
      setPending(true);
      clearError();

      const fail = (code: string, errors: string[], isConflict = false): Rc3DirectionEditResult => {
        setErrorCodes(errors.length > 0 ? errors : [code]);
        setErrorCode(code);
        setErrorShotId(shotId);
        setConflict(isConflict);
        return { success: false, code, errors };
      };

      try {
        const response = await fetch('/api/rc3-direction/orchestrator/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, baseDigest, shotId: shotId ?? undefined, ...body }),
        });
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          const code: string = typeof data.code === 'string' ? data.code : 'edit_failed';
          const errors: string[] = Array.isArray(data.errors) ? data.errors : [];
          return fail(code, errors, response.status === 409 && (code === 'direction_changed' || code === 'script_changed'));
        }
        return { success: true, directionDigest: data.directionDigest };
      } catch {
        return fail(NETWORK_ERROR, []);
      } finally {
        setPending(false);
      }
    },
    [projectId, runId, directionId, baseDigest, clearError]
  );

  const save = useCallback(
    (shotId: string, fields: Rc3DirectionEditFields, reason?: string) =>
      send(shotId, { fields, reason }),
    [send]
  );

  /** Reset one shot to the model direction, or the whole direction when `shotId` is omitted. */
  const reset = useCallback(
    (shotId?: string) => (shotId ? send(shotId, { reset: 'shot' }) : send(null, { reset: 'all' })),
    [send]
  );

  /** Keep one shot as it is and clear its "script beat changed" note (#1027 R5). One `keep` record. */
  const keep = useCallback((shotId: string) => send(shotId, { reset: 'keep' }), [send]);

  return { save, reset, keep, pending, errorCodes, errorCode, errorShotId, conflict, clearError };
}
