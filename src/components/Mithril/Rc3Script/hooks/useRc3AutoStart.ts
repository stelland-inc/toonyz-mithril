import { useCallback, useState } from 'react';
import { isSilentAutoStartRefusal, isWaitingAutoStartRefusal, type Rc3AutoStage } from '../utils/autoStart';

/**
 * Start RC3's next text stage right after the PD approves (#1023).
 *
 * A plain POST to the stage's existing submit proxy with `auto: {trigger}`. The backend decides
 * whether this approval already started one (`already_started`) or a usable doc exists
 * (`already_exists`); neither is an error to the PD (S8). Any other refusal is kept in `error`
 * so the page can say which stage did not start, while the approval itself stays recorded (R7).
 * No job is tracked here: the stage's own orchestrator and doc subscription show the result.
 */

export interface Rc3AutoStartIds {
  runId: string;
  /** Needed by `storyboard` and `plan`. */
  directionId?: string;
  /** Needed by `plan`. */
  storyboardId?: string;
}

export type Rc3AutoStartResult =
  | { started: true; jobId: string }
  | { started: false; reason: 'silent' | 'skipped' | 'error'; code?: string }
  /** `sheets_missing` (#1025): saved approval, nothing started, no error. */
  | { started: false; reason: 'waiting'; code: string; missing: Rc3AutoStartMissing };

export interface Rc3AutoStartMissing {
  characters: string[];
  locations: string[];
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];
}

export interface Rc3AutoStartError {
  stage: Rc3AutoStage;
  code: string;
  /** Audit P0.3 (UX-08): the backend's reason, shown instead of the bare code when present. */
  message?: string;
  /** Set with `balance_too_low` / `no_credits` (#1053 S16). */
  balanceUsd?: number | null;
  estimateUsd?: number;
  committedUsd?: number;
}

const ENDPOINTS: Record<Rc3AutoStage, string> = {
  direction: '/api/rc3-direction/orchestrator/submit',
  storyboard: '/api/rc3-storyboard/orchestrator/submit',
  plan: '/api/rc3-video-request/orchestrator/submit',
};

const TRIGGERS: Record<Rc3AutoStage, string> = {
  direction: 'script_approval',
  storyboard: 'direction_approval',
  plan: 'storyboard_approval',
};

const NETWORK_ERROR = 'network_error';

interface UseRc3AutoStartOptions {
  projectId: string | null;
  /** Called with the new job id so the stage's orchestrator can track it. */
  onStarted?: (stage: Rc3AutoStage, jobId: string) => void;
}

export function useRc3AutoStart({ projectId, onStarted }: UseRc3AutoStartOptions) {
  const [error, setError] = useState<Rc3AutoStartError | null>(null);

  const clearError = useCallback(() => setError(null), []);

  /** `cap` is the plan's USD cap (S6); without one the plan is not started and nothing is sent. */
  const start = useCallback(
    async (stage: Rc3AutoStage, ids: Rc3AutoStartIds, cap?: number | null): Promise<Rc3AutoStartResult> => {
      setError(null);
      if (!projectId || !ids.runId) return { started: false, reason: 'skipped' };

      const body: Record<string, unknown> = {
        projectId,
        runId: ids.runId,
        auto: { trigger: TRIGGERS[stage] },
      };
      if (stage !== 'direction') {
        if (!ids.directionId) return { started: false, reason: 'skipped' };
        body.directionId = ids.directionId;
      }
      if (stage === 'plan') {
        if (!ids.storyboardId || typeof cap !== 'number' || !(cap > 0)) {
          return { started: false, reason: 'skipped' };
        }
        body.storyboardId = ids.storyboardId;
        body.budgetUsd = cap;
      }

      try {
        const response = await fetch(ENDPOINTS[stage], {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          const code: string = typeof data.code === 'string' ? data.code : 'submit_failed';
          if (isSilentAutoStartRefusal(code)) return { started: false, reason: 'silent', code };
          if (isWaitingAutoStartRefusal(code)) {
            const missing = (data.missing ?? {}) as Record<string, unknown>;
            return {
              started: false,
              reason: 'waiting',
              code,
              missing: { characters: strings(missing.characters), locations: strings(missing.locations) },
            };
          }
          setError({
            stage,
            code,
            ...(typeof data.error === 'string' && data.error ? { message: data.error } : {}),
            ...(typeof data.balanceUsd === 'number' || data.balanceUsd === null ? { balanceUsd: data.balanceUsd as number | null } : {}),
            ...(typeof data.estimateUsd === 'number' ? { estimateUsd: data.estimateUsd as number } : {}),
            ...(typeof data.committedUsd === 'number' ? { committedUsd: data.committedUsd as number } : {}),
          });
          return { started: false, reason: 'error', code };
        }
        onStarted?.(stage, data.jobId);
        return { started: true, jobId: data.jobId };
      } catch {
        setError({ stage, code: NETWORK_ERROR });
        return { started: false, reason: 'error', code: NETWORK_ERROR };
      }
    },
    [projectId, onStarted]
  );

  return { start, error, clearError };
}
