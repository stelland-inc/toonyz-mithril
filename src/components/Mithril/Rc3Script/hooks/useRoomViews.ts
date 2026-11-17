'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import {
  fetchRoomViews,
  newRequestId,
  postViewCheck,
  postViewDecision,
  postViewDraw,
  postViewRead,
  Rc3BibleError,
  type Rc3BibleRoomViews,
  type Rc3BibleViewAction,
  type Rc3BibleViewResult,
  type Rc3BibleWall,
} from '@/lib/rc3/rc3Bible';
import type { RoomTarget } from './useRoomReview';

/**
 * RC4 E2-6: one room's views and the owner's view actions (E2-6 API). No markup.
 *
 * Paid actions (draw, check) send the estimate the owner confirmed (`confirmCostUsd`); the server refuses a changed one
 * (409 `cost_changed`, with the new estimate) and calls nothing. Idempotency, as for room decisions:
 * - each action gets one fresh `requestId`;
 * - no answer (network) or a 5xx without a recorded failure keeps that action: **Try again** sends the same
 *   `requestId` and body, so a drawing or check that did land is replayed by the server, never paid twice;
 * - a definite answer (success, a refusal, or a recorded provider failure) drops it.
 */

export type ViewsLoad = 'loading' | 'ready' | 'error' | 'unavailable';
export type ViewActionKind = 'draw' | 'check' | 'read' | Rc3BibleViewAction; // read: RC4 E2-4b

export interface ViewSubmission {
  status: 'idle' | 'submitting' | 'success' | 'refused' | 'retryable';
  kind: ViewActionKind | null;
  target: string | null;
  code: string | null;
  message: string | null;
  estimateUsd: number | null;
  costUsd: number | null;
  result: Rc3BibleViewResult | null;
}

const IDLE: ViewSubmission = {
  status: 'idle',
  kind: null,
  target: null,
  code: null,
  message: null,
  estimateUsd: null,
  costUsd: null,
  result: null,
};

// Codes the server answers after it recorded a provider failure: definite, so never re-sent under the same requestId.
const RECORDED_FAILURES = new Set(['provider_error', 'store_error', 'model_mismatch', 'invalid_request', 'no_key',
  'reference_unreadable', 'view_unreadable', 'prompt_changed']);

type Pending = { kind: ViewActionKind; target: string; send: () => Promise<Rc3BibleViewResult> };

/** `refreshKey` (RC4 E2-4b QA-F1): the room review's state (its decision and layout version). When it changes the views
 * are read again, so coverage, `layoutVersion` and a read's suggestions follow a layout decision without a reload. */
export function useRoomViews(target: RoomTarget | null, onChanged?: () => void, refreshKey?: string | number | null) {
  const [load, setLoad] = useState<ViewsLoad>('loading');
  const [data, setData] = useState<Rc3BibleRoomViews | null>(null);
  const [submission, setSubmission] = useState<ViewSubmission>(IDLE);
  const pending = useRef<Pending | null>(null);
  const key = target ? `${target.root}|${target.envId}|${target.roomId}` : null;
  const targetRef = useRef(target);
  targetRef.current = target;

  const fetchViews = useCallback(async () => {
    const t = targetRef.current;
    if (!t) return;
    setLoad((current) => (current === 'ready' ? 'ready' : 'loading'));
    try {
      setData(await fetchRoomViews(t.root, t.envId, t.roomId));
      setLoad('ready');
    } catch (error) {
      if (error instanceof Rc3BibleError && error.status === 404 && error.code === 'not_found') {
        setData(null);
        setLoad('unavailable');
      } else {
        setLoad('error');
      }
    }
  }, []);

  useEffect(() => {
    if (key) void fetchViews();
  }, [key, refreshKey, fetchViews]);

  const run = useCallback(
    async (action: Pending) => {
      setSubmission({ ...IDLE, status: 'submitting', kind: action.kind, target: action.target });
      try {
        const result = await action.send();
        pending.current = null;
        setSubmission({ ...IDLE, status: 'success', kind: action.kind, target: action.target, result });
        onChanged?.();
        await fetchViews();
      } catch (error) {
        const e = error instanceof Rc3BibleError ? error : new Rc3BibleError(String(error), 0, null, null, true);
        const base = {
          ...IDLE,
          kind: action.kind,
          target: action.target,
          code: e.code,
          message: e.message,
          estimateUsd: e.estimateUsd,
          costUsd: e.costUsd,
        };
        if (e.network || (e.status >= 500 && !RECORDED_FAILURES.has(e.code ?? ''))) {
          setSubmission({ ...base, status: 'retryable' }); // no definite answer: Try again re-sends the same request
          return;
        }
        pending.current = null;
        setSubmission({ ...base, status: 'refused' });
        if (e.status === 409 || RECORDED_FAILURES.has(e.code ?? '')) await fetchViews();
      }
    },
    [fetchViews, onChanged]
  );

  const start = useCallback(
    async (kind: ViewActionKind, targetId: string, send: (requestId: string) => Promise<Rc3BibleViewResult>) => {
      if (!targetRef.current || pending.current || submission.status === 'submitting') return false;
      const requestId = newRequestId();
      const action: Pending = { kind, target: targetId, send: () => send(requestId) };
      pending.current = action;
      await run(action);
      return true;
    },
    [run, submission.status]
  );

  const where = () => {
    const t = targetRef.current!;
    return { root: t.root, envId: t.envId, roomId: t.roomId };
  };

  /** Draw one uncovered wall, for the estimate the owner confirmed. */
  const draw = useCallback(
    (wall: Rc3BibleWall, note: string, confirmCostUsd: number) =>
      start('draw', wall, (requestId) =>
        postViewDraw({ ...where(), wall, ...(note.trim() ? { note: note.trim() } : {}), requestId, confirmCostUsd })
      ),
    [start]
  );

  /** Check one draft view against the layout, for the estimate the owner confirmed. */
  const check = useCallback(
    (viewId: string, confirmCostUsd: number) =>
      start('check', viewId, (requestId) => postViewCheck({ ...where(), viewId, requestId, confirmCostUsd })),
    [start]
  );

  /** RC4 E2-4b: read one approved view into suggestions, for the estimate the owner confirmed. */
  const read = useCallback(
    (viewId: string, confirmCostUsd: number) =>
      start('read', viewId, (requestId) => postViewRead({ ...where(), viewId, requestId, confirmCostUsd })),
    [start]
  );

  /** Approve or reject one draft view. */
  const decide = useCallback(
    (action: Rc3BibleViewAction, viewId: string, reason: string, overrideReason?: string) =>
      start(action, viewId, (requestId) =>
        postViewDecision({
          ...where(),
          action,
          viewId,
          requestId,
          reason,
          ...(overrideReason?.trim() ? { overrideReason: overrideReason.trim() } : {}),
        })
      ),
    [start]
  );

  /** Try again after no answer: the same requestId and body, so the server replays what landed. */
  const retry = useCallback(async () => {
    if (pending.current && submission.status === 'retryable') await run(pending.current);
  }, [run, submission.status]);

  const dismiss = useCallback(() => {
    if (submission.status !== 'retryable' && submission.status !== 'submitting') setSubmission(IDLE);
  }, [submission.status]);

  return { load, data, submission, draw, check, read, decide, retry, dismiss, reload: fetchViews };
}
