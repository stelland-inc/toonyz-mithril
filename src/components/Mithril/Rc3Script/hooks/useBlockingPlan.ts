'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchRc3Blocking, type Rc3BlockingPlan } from '@/lib/rc3/rc3Blocking';
import type { Rc3Direction } from '../../services/firestore/types';

/**
 * Step 4 StageBoard: the verified blocking plan of one direction, read from the server (`GET /rc3-blocking`).
 *
 * - `none`: there is nothing to read: the direction was never staged.
 * - `loading`: being read, for the first time or again.
 * - `error`: the read failed; `retry` reads again.
 * - `ready`: `plan` is the server's answer to the direction as this page has it now.
 *
 * It is on everywhere, with no switch of its own on the server or here (owner decision of 2026-11-25).
 *
 * The plan is computed by the server from the stored state on every read. It is read again whenever anything it depends on
 * changes in the direction: a new staging, a repair, an answer to a state review. From that moment the older plan is gone
 * (`loading`), so an outdated map is never shown as the current one. There is no other source: when this has no plan, the
 * page has no positions.
 */
export interface BlockingPlanState {
  status: 'none' | 'loading' | 'error' | 'ready';
  plan: Rc3BlockingPlan | null;
  retry: () => void;
}

/** Everything in the stored direction the plan depends on. */
export function planStamp(direction: Rc3Direction): string {
  return JSON.stringify([
    direction.directionDigest,
    direction.sceneGraphDigest,
    direction.status,
    Object.entries(direction.sceneGraphs ?? {})
      .sort(([a], [b]) => (a < b ? -1 : 1))
      .map(([id, entry]) => [
        id,
        entry?.error ?? null,
        entry?.repaired ?? null,
        entry?.stateValidation?.status ?? null,
        (entry?.stateValidation?.reviewItems ?? []).map((item) => [item.id, item.open, item.answer?.answerId ?? null, item.answer?.answer ?? null]),
      ]),
  ]);
}

interface Settled {
  key: string;
  plan: Rc3BlockingPlan | null;
}

export function useBlockingPlan(direction: Rc3Direction, runId: string, projectId: string | null): BlockingPlanState {
  const enabled = Object.keys(direction.sceneGraphs ?? {}).length > 0 && Boolean(projectId);
  const stamp = useMemo(() => planStamp(direction), [direction]);
  const [attempt, setAttempt] = useState(0);
  const [settled, setSettled] = useState<Settled | null>(null);
  const key = `${projectId}/${runId}/${direction.id}#${stamp}#${attempt}`;

  useEffect(() => {
    if (!enabled || !projectId) return;
    const controller = new AbortController();
    fetchRc3Blocking(projectId, runId, direction.id, controller.signal)
      .then((plan) => {
        if (!controller.signal.aborted) setSettled({ key, plan });
      })
      .catch(() => {
        if (!controller.signal.aborted) setSettled({ key, plan: null });
      });
    return () => controller.abort();
  }, [enabled, projectId, runId, direction.id, key]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const now = settled?.key === key ? settled : null;
  const status = !enabled ? 'none' : now === null ? 'loading' : now.plan ? 'ready' : 'error';
  return { status, plan: status === 'ready' ? now!.plan : null, retry };
}
