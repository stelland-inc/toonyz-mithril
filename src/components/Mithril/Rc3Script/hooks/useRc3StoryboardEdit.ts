import { useCallback, useState } from 'react';
import { useTranslateOnSave } from '../../hooks/useTranslateOnSave';
import type { Rc3FrameTextField } from '../../services/firestore/types';

/**
 * Edit one RC3 storyboard frame's text, or reset it to the model storyboard (#997).
 *
 * A plain synchronous POST to the edit proxy: the backend checks the change and writes the
 * storyboard doc, and the storyboard subscription brings the result back. There is no job to
 * track, so none of the orchestrator snapshot-race refs apply.
 *
 * Both fields are English and go to the image model, so a Korean edit is translated on save
 * (#803, #1010 D6): the English goes in the field and the Korean original is sent as `sourceKo`,
 * a reading copy the backend keeps outside the digested storyboard. English input never calls
 * the network. If the translation fails the Korean is saved as typed and the proxy gets no
 * `sourceKo` for it, which clears any older reading copy. A reset sends no `sourceKo`: the
 * backend clears the copies itself.
 */

/** Only the fields that changed. What happens during the shot (`acting`…) is sent as typed. */
export type Rc3StoryboardEditFields = Partial<Record<Rc3FrameTextField, string>> & {
  acting?: string[];
  exit_state?: string;
  camera_movement?: string;
};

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
  /** The frames carry the Direction's own words: an edit is sent as it was typed, in the language it was typed in. */
  asTyped?: boolean;
}

const NETWORK_ERROR = 'network_error';
const CONFLICT_CODES = ['storyboard_changed', 'direction_changed', 'script_changed'];

export function useRc3StoryboardEdit({
  projectId,
  runId,
  directionId,
  storyboardId,
  baseDigest,
  asTyped = false,
}: UseRc3StoryboardEditOptions) {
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
    async (shotId: string, fields: Rc3StoryboardEditFields, reason?: string, positionsStay = false) => {
      const { start_state, visual_instruction, ...movement } = fields;
      const out: Rc3StoryboardEditFields = { ...movement };
      const sourceKo: Record<string, string> = {};
      const texts: [Rc3FrameTextField, string | undefined][] = [
        ['start_state', start_state],
        ['visual_instruction', visual_instruction],
      ];
      for (const [name, value] of texts) {
        if (value === undefined) continue;
        const result = projectId && !asTyped ? await translateOnSave(value, 'image', projectId) : null;
        out[name] = result ? result.finalValue : value;
        if (result?.sourceKo) sourceKo[name] = result.sourceKo;
      }
      return send(shotId, {
        fields: out,
        ...(Object.keys(sourceKo).length > 0 ? { sourceKo } : {}),
        reason,
        ...(positionsStay ? { positionsStay } : {}),
      });
    },
    [send, translateOnSave, projectId, asTyped]
  );

  /** Reset one frame to the model storyboard, or the whole storyboard when `shotId` is omitted. */
  const reset = useCallback(
    (shotId?: string) => (shotId ? send(shotId, { reset: 'shot' }) : send(null, { reset: 'all' })),
    [send]
  );

  /** Keep one frame as it is and clear its "direction changed" note (#1027 R5). One `keep` record. */
  const keep = useCallback((shotId: string) => send(shotId, { reset: 'keep' }), [send]);

  /** Slice 4: write one frame again from the current Direction and the approved facts (each contradicting sentence
   * removed; nothing appended). One `recompile` record. */
  const recompile = useCallback((shotId: string) => send(shotId, { reset: 'recompile' }), [send]);

  /** Slice 6: check one frame's words again against the approved facts now (rewritten first with the contract on) and,
   * when no sentence contradicts them, mark it made from them. Free: no model is called. One `resync` record. */
  const resync = useCallback((shotId: string) => send(shotId, { reset: 'resync' }), [send]);

  return { save, reset, keep, recompile, resync, pending: pending || isTranslating, errorCodes, errorShotId, conflict, clearError };
}
