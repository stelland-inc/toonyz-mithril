'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import {
  fetchRoomReview,
  newRequestId,
  postRoomDecision,
  Rc3BibleError,
  type Rc3BibleDecisionBody,
  type Rc3BibleDecisionResult,
  type Rc3BibleRoomReview,
  type Rc3BibleUiAction,
} from '@/lib/rc3/rc3Bible';

/**
 * RC4 E2-3: one room's review and the owner's decisions on it (E2-2 API). No markup.
 *
 * Idempotency and conflicts (E2-2 Q5, Q6; E2-3 safeguard 7):
 * - each submission gets one fresh `requestId` and the `decisionVersion` of the review on screen;
 * - no answer (network) or 503 keeps that submission: **Try again** sends the same `requestId` and body, so a decision
 *   that did land is replayed by the server, never made twice;
 * - a definite answer (success or any refusal) drops it;
 * - 409 `decision_conflict` blocks every new submission until the review is reloaded; the next one then carries the
 *   new `decisionVersion` and a new `requestId`. Nothing is ever re-sent on its own.
 */

export type ReviewLoad = 'loading' | 'ready' | 'empty' | 'error';
export type SubmissionStatus =
  | 'idle'
  | 'submitting'
  | 'success'
  | 'conflict'
  | 'frozen'
  | 'forbidden'
  | 'invalid'
  | 'retryable';

export interface Submission {
  status: SubmissionStatus;
  action: Rc3BibleUiAction | null;
  code: string | null;
  message: string | null;
  currentDecisionVersion: number | null;
  result: Rc3BibleDecisionResult | null;
}

export type DecisionFields = Omit<
  Rc3BibleDecisionBody,
  'root' | 'envId' | 'roomId' | 'action' | 'expectedDecisionVersion' | 'requestId'
>;

export interface RoomTarget {
  root: string;
  envId: string;
  roomId: string;
}

const IDLE: Submission = { status: 'idle', action: null, code: null, message: null, currentDecisionVersion: null, result: null };

export function useRoomReview(target: RoomTarget | null, onDecided?: () => void) {
  const [load, setLoad] = useState<ReviewLoad>('loading');
  const [review, setReview] = useState<Rc3BibleRoomReview | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submission, setSubmission] = useState<Submission>(IDLE);
  // The submission awaiting a definite answer: kept for Try again (same requestId and body).
  const pending = useRef<Rc3BibleDecisionBody | null>(null);
  const key = target ? `${target.root}|${target.envId}|${target.roomId}` : null;
  const targetRef = useRef(target);
  targetRef.current = target;

  const fetchReview = useCallback(async () => {
    const t = targetRef.current;
    if (!t) return;
    // A reload keeps the review on screen (and the owner's open form) until the new one arrives.
    setLoad((current) => (current === 'ready' ? 'ready' : 'loading'));
    setLoadError(null);
    try {
      setReview(await fetchRoomReview(t.root, t.envId, t.roomId));
      setLoad('ready');
    } catch (error) {
      if (error instanceof Rc3BibleError && error.status === 404) {
        setReview(null);
        setLoad('empty');
      } else {
        setLoad('error');
        setLoadError(error instanceof Error ? error.message : 'Request failed');
      }
    }
  }, []);

  useEffect(() => {
    if (key) void fetchReview();
  }, [key, fetchReview]);

  const send = useCallback(
    async (body: Rc3BibleDecisionBody) => {
      setSubmission({ ...IDLE, status: 'submitting', action: body.action });
      try {
        const result = await postRoomDecision(body);
        pending.current = null;
        setSubmission({ ...IDLE, status: 'success', action: body.action, result });
        onDecided?.();
        await fetchReview();
      } catch (error) {
        const e = error instanceof Rc3BibleError ? error : new Rc3BibleError(String(error), 0, null, null, true);
        const base = { ...IDLE, action: body.action, code: e.code, message: e.message };
        if (e.network || e.status === 503 || e.status >= 500) {
          // No definite answer: keep the same requestId and body for Try again.
          setSubmission({ ...base, status: 'retryable' });
          return;
        }
        pending.current = null;
        if (e.status === 409 && e.code === 'decision_conflict') {
          setSubmission({ ...base, status: 'conflict', currentDecisionVersion: e.currentDecisionVersion });
        } else if (e.status === 409 && e.code === 'ROOM_FROZEN') {
          setSubmission({ ...base, status: 'frozen' });
          await fetchReview();
        } else if (e.status === 403) {
          setSubmission({ ...base, status: 'forbidden' });
        } else {
          setSubmission({ ...base, status: 'invalid' });
        }
      }
    },
    [fetchReview, onDecided]
  );

  /** A new decision on the review on screen. Refused while a conflict waits for a reload or a submission is open. */
  const decide = useCallback(
    async (action: Rc3BibleUiAction, fields: DecisionFields): Promise<boolean> => {
      const t = targetRef.current;
      if (!t || !review || submission.status === 'conflict' || submission.status === 'submitting' || pending.current) {
        return false;
      }
      const body: Rc3BibleDecisionBody = {
        ...fields,
        root: t.root,
        envId: t.envId,
        roomId: t.roomId,
        action,
        expectedDecisionVersion: review.decisionVersion,
        requestId: newRequestId(),
      };
      pending.current = body;
      await send(body);
      return true;
    },
    [review, send, submission.status]
  );

  /** Try again after no answer: the same requestId and body, so the server replays a decision that landed. */
  const retry = useCallback(async () => {
    if (pending.current && submission.status === 'retryable') await send(pending.current);
  }, [send, submission.status]);

  /** Reload the review; this is what lifts a conflict (and drops any submission without an answer). */
  const reload = useCallback(async () => {
    pending.current = null;
    setSubmission(IDLE);
    await fetchReview();
  }, [fetchReview]);

  const dismiss = useCallback(() => {
    if (submission.status !== 'conflict' && submission.status !== 'retryable') setSubmission(IDLE);
  }, [submission.status]);

  return { load, review, loadError, submission, decide, retry, reload, dismiss, refresh: fetchReview };
}
