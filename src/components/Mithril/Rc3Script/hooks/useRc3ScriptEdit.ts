import { useCallback, useState } from 'react';

/**
 * Edit one RC3 script beat, or reset it to the model text (#995).
 *
 * A plain synchronous POST to the edit proxy: the backend checks the change and writes the
 * run doc, and the run subscription brings the result back. There is no job to track, so
 * none of the orchestrator snapshot-race refs apply.
 */

export interface Rc3ScriptEditInput {
  text?: string;
  speaker?: string;
  reason?: string;
  /** #1072: one of `RC3_CORRECTION_CATEGORIES`; sent as is. */
  category?: string;
}

export type Rc3ScriptEditResult =
  | { success: true; scriptDigest: string }
  | { success: false; code: string; errors: string[] };

interface UseRc3ScriptEditOptions {
  projectId: string | null;
  runId: string | null;
  /** `run.views.scriptDigest` the PD is looking at: the optimistic lock (D3). */
  baseDigest: string | null;
}

const NETWORK_ERROR = 'network_error';

export function useRc3ScriptEdit({ projectId, runId, baseDigest }: UseRc3ScriptEditOptions) {
  const [pending, setPending] = useState(false);
  const [errorCodes, setErrorCodes] = useState<string[]>([]);
  const [errorBeatId, setErrorBeatId] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);

  const clearError = useCallback(() => {
    setErrorCodes([]);
    setErrorBeatId(null);
    setConflict(false);
  }, []);

  const send = useCallback(
    async (beatId: string | null, body: Record<string, unknown>): Promise<Rc3ScriptEditResult> => {
      if (!projectId || !runId || !baseDigest) {
        return { success: false, code: 'run_not_editable', errors: [] };
      }
      setPending(true);
      clearError();

      const fail = (code: string, errors: string[], isConflict = false): Rc3ScriptEditResult => {
        setErrorCodes(errors.length > 0 ? errors : [code]);
        setErrorBeatId(beatId);
        setConflict(isConflict);
        return { success: false, code, errors };
      };

      try {
        const response = await fetch('/api/rc3-script/orchestrator/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, baseDigest, beatId: beatId ?? undefined, ...body }),
        });
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          const code: string = typeof data.code === 'string' ? data.code : 'edit_failed';
          const errors: string[] = Array.isArray(data.errors) ? data.errors : [];
          return fail(code, errors, response.status === 409 && code === 'script_changed');
        }
        return { success: true, scriptDigest: data.scriptDigest };
      } catch {
        return fail(NETWORK_ERROR, []);
      } finally {
        setPending(false);
      }
    },
    [projectId, runId, baseDigest, clearError]
  );

  const save = useCallback(
    (beatId: string, input: Rc3ScriptEditInput) => send(beatId, { ...input }),
    [send]
  );

  /** Reset one beat to the model text, or the whole script when `beatId` is omitted. */
  const reset = useCallback(
    (beatId?: string) => (beatId ? send(beatId, { reset: 'beat' }) : send(null, { reset: 'all' })),
    [send]
  );

  return { save, reset, pending, errorCodes, errorBeatId, conflict, clearError };
}
