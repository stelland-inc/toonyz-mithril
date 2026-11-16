import { useCallback, useState } from 'react';
import { useTranslateOnSave } from '../../hooks/useTranslateOnSave';

/**
 * Edit one RC3 clip prompt, reset it to the model's prompt, or keep it as it is (#998, #1026).
 *
 * A plain synchronous POST to the edit proxy: the backend checks the change and writes the plan
 * doc, and the plan subscription brings the result back. There is no job to track, so none of
 * the orchestrator snapshot-race refs apply.
 *
 * The prompt is English and goes to Seedance, so a Korean edit is translated on save (#803,
 * #1010 D6): the English is saved as the prompt and the Korean original is sent as `sourceKo`,
 * a reading copy the backend keeps outside the digested generation. English input never calls
 * the network. If the translation fails the Korean is saved as typed with no `sourceKo`,
 * which clears any older copy. A reset sends no `sourceKo`: the backend clears it itself.
 */

export type Rc3PromptEditResult =
  | { success: true; promptRevision: number }
  | { success: false; code: string; errors: string[] };

interface UseRc3PromptEditOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  planId: string | null;
  /** `plan.promptRevision` the PD is looking at: the optimistic lock. */
  baseRevision: number | null;
}

const NETWORK_ERROR = 'network_error';
const CONFLICT_CODES = ['plan_changed', 'storyboard_changed', 'direction_changed', 'script_changed'];

export function useRc3PromptEdit({
  projectId,
  runId,
  directionId,
  storyboardId,
  planId,
  baseRevision,
}: UseRc3PromptEditOptions) {
  const [pending, setPending] = useState(false);
  const [errorCodes, setErrorCodes] = useState<string[]>([]);
  const [errorShotId, setErrorShotId] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const { save: translateOnSave, isTranslating } = useTranslateOnSave();

  const clearError = useCallback(() => {
    setErrorCodes([]);
    setErrorShotId(null);
    setConflict(false);
  }, []);

  const send = useCallback(
    async (shotId: string | null, body: Record<string, unknown>): Promise<Rc3PromptEditResult> => {
      if (!projectId || !runId || !directionId || !storyboardId || !planId || baseRevision === null) {
        return { success: false, code: 'plan_not_editable', errors: [] };
      }
      setPending(true);
      clearError();

      const fail = (code: string, errors: string[], isConflict = false): Rc3PromptEditResult => {
        setErrorCodes(errors.length > 0 ? errors : [code]);
        setErrorShotId(shotId);
        setConflict(isConflict);
        return { success: false, code, errors };
      };

      try {
        const response = await fetch('/api/rc3-video-request/orchestrator/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            projectId,
            runId,
            directionId,
            storyboardId,
            planId,
            baseRevision,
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
        return { success: true, promptRevision: data.promptRevision };
      } catch {
        return fail(NETWORK_ERROR, []);
      } finally {
        setPending(false);
      }
    },
    [projectId, runId, directionId, storyboardId, planId, baseRevision, clearError]
  );

  const save = useCallback(
    async (shotId: string, prompt: string, reason?: string) => {
      const result = projectId ? await translateOnSave(prompt, 'video', projectId) : null;
      return send(shotId, {
        prompt: result ? result.finalValue : prompt,
        ...(result?.sourceKo ? { sourceKo: result.sourceKo } : {}),
        reason,
      });
    },
    [send, translateOnSave, projectId]
  );

  /** Reset one shot to the model's prompt, or every shot when `shotId` is omitted. */
  const reset = useCallback(
    (shotId?: string) => (shotId ? send(shotId, { reset: 'shot' }) : send(null, { reset: 'all' })),
    [send]
  );

  /**
   * Keep one shot's prompt as it is (#1026 S5): clears its "frame text changed" note and writes
   * one `keep` record. No prompt is sent and no translation runs.
   */
  const keep = useCallback((shotId: string) => send(shotId, { reset: 'keep' }), [send]);

  return { save, reset, keep, pending: pending || isTranslating, errorCodes, errorShotId, conflict, clearError };
}
