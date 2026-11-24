'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchRc3Blocking, type Rc3BlockingPlan } from '@/lib/rc3/rc3Blocking';
import { loadRc3Config, rc3ConfigRetryDelay, useRc3Config } from '@/lib/rc3/useRc3Config';
import type { Rc3Direction } from '../../services/firestore/types';

/**
 * Step 4 StageBoard: the verified blocking plan of one direction, read from the server (`GET /rc3-blocking`).
 *
 * - `off`: the server does not offer it here (or cannot say); nothing of it is read.
 * - `loading`: being read, for the first time or again.
 * - `error`: the read failed; `retry` reads again.
 * - `ready`: `plan` is the server's answer to the direction as this page has it now.
 *
 * The plan is computed by the server from the stored state on every read. It is read again whenever anything it depends on
 * changes in the direction: a new staging, a repair, an answer to a state review. From that moment the older plan is gone
 * (`loading`), so an outdated map is never shown as the current one. There is no other source: when this has no plan, the
 * page has no positions.
 */
export interface BlockingPlanState {
  status: 'off' | 'loading' | 'error' | 'ready';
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

/** Whether the server's switches have been read, or will not be: until then the page cannot say the plan is not offered. */
function useConfigSettled(waiting: boolean): boolean {
  const [settled, setSettled] = useState(false);
  useEffect(() => {
    if (!waiting) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = () => {
      void loadRc3Config().then((value) => {
        if (!live) return;
        const delay = value === null ? rc3ConfigRetryDelay() : null;
        if (delay === null) setSettled(true);
        else timer = setTimeout(read, delay);
      });
    };
    read();
    return () => {
      live = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [waiting]);
  return settled;
}

interface Settled {
  key: string;
  plan: Rc3BlockingPlan | null;
}

export function useBlockingPlan(direction: Rc3Direction, runId: string, projectId: string | null): BlockingPlanState {
  const config = useRc3Config();
  const offered = config?.blocking === true;
  const staged = Object.keys(direction.sceneGraphs ?? {}).length > 0;
  const asked = useConfigSettled(config === null && staged && Boolean(projectId));
  const enabled = offered && staged && Boolean(projectId);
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
  const asking = config === null && !asked && staged && Boolean(projectId);
  const status = asking ? 'loading' : !enabled ? 'off' : now === null ? 'loading' : now.plan ? 'ready' : 'error';
  return { status, plan: status === 'ready' ? now!.plan : null, retry };
}
