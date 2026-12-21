'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { isPaidGuardRefusal } from '@/lib/paid/paidGuard';
import { approvalPlan, cardOps } from '../utils/step3Cards';
import {
  Step3RecordsError,
  answerStep3Question,
  approveStep3Record,
  carryStep3Records,
  changeStep3Record,
  chooseStep3Version,
  fillStep3Records,
  listStep3Records,
  readStep3Carry,
  startStep3Records,
  takeStep3Guesses,
  type Step3CarryOffer,
  type Step3Op,
  type Step3PageRecord,
  type Step3RecordList,
  type Step3Reply,
  type Step3StartResult,
} from '../utils/step3RecordsApi';

/**
 * Stream G wave 1 (S3-201, M1-9): the project's Step 3 character records for the character page. Read only while
 * `enabled` (the page switch, `step3Records`): off, nothing is fetched. After every write the list is read again, so the
 * page always shows what the Store holds; nothing is changed on the page before the server says so.
 */

/** A failed action, in a form the page words itself. */
export type Step3Failure =
  | 'notAvailableYet'
  | 'changedSince'
  | 'notAllowed'
  | 'notAWriter'
  | 'notTaken'
  | 'busy'
  | 'unreadable'
  | 'seriesNotYet'
  /** The story gives nothing to fill the cards from (no script or source text yet). */
  | 'noStory'
  /** The account may not spend now (its limit, or a refusal of the server's spend check). */
  | 'noSpend'
  /** CC-5: the server would not approve a version that still lacks a field a drawing needs. */
  | 'notReady'
  | 'failed';

export function failureOf(error: unknown): Step3Failure {
  if (!(error instanceof Step3RecordsError)) return 'failed';
  if (error.code === 'not_available_yet') return 'notAvailableYet';
  if (error.code === 'stale') return 'changedSince';
  // First records (CD-79): a project in a series has no records yet (the Store's series gate is closed).
  if (error.code === 'series_gate_closed') return 'seriesNotYet';
  if (error.code === 'not_ready') return 'notReady';
  if (error.code === 'no_story') return 'noStory';
  if (error.status === 402 || error.status === 429) return 'noSpend';
  // The route's writers list, or the Store's approver allowlist (Store A, phase 5): either way the person is not listed.
  if (error.code === 'not_a_writer' || error.code === 'not_approver') return 'notAWriter';
  if (error.status === 403 || error.status === 401) return 'notAllowed';
  if (error.status === 503) return 'busy';
  if (error.status === 409 || error.status === 422) return 'notTaken';
  return 'failed';
}

export interface UseRc3Step3Records {
  list: Step3RecordList | null;
  loading: boolean;
  /** The last read that failed (the list shown, if any, is the one before). */
  readFailure: Step3Failure | null;
  /** The last action that failed, and on which record (or question ID). */
  failure: { target: string; why: Step3Failure } | null;
  /** The record (or question ID) an action is running for. */
  busy: string | null;
  /** How many approvals and answers were taken on this page (S3-207: the cast is read again after each). */
  decided: number;
  /** What the last start of the first records did on this page (null before any). */
  started: Step3StartResult | null;
  reload: () => Promise<void>;
  change: (record: Step3PageRecord, ops: Step3Op[], reason: string) => Promise<boolean>;
  approve: (record: Step3PageRecord, named: string[]) => Promise<boolean>;
  /**
   * Answer one ID of a question. `questionIds`: all the IDs of its question (the Store finds a question by them); the
   * reply names the one ID it is about. Without it, the ID alone.
   */
  answer: (questionId: string, reply: Step3Reply, questionIds?: string[]) => Promise<boolean>;
  /** First records (M1V-D1, CD-79): make the project's first records from what it already has. */
  start: () => Promise<boolean>;
  /**
   * Owner decisions 2026-12-19. `approveCard`: every suggestion of one version accepted, then that version approved,
   * with one press. It answers the list as it is after it, or null when it was not taken.
   */
  approveCard: (recordKey: string, stateKey: string) => Promise<Step3RecordList | null>;
  /** The same person in another condition: a new version beside the one that stays, used in this episode from now on. */
  addVersion: (record: Step3PageRecord, op: Extract<Step3Op, { op: 'addState' }>) => Promise<boolean>;
  /** Which version of the person this episode uses. */
  choose: (record: Step3PageRecord, stateKey: string) => Promise<boolean>;
  /** The people an earlier episode decided that can be brought in here; null while nothing was asked. */
  offers: Step3CarryOffer[] | null;
  carry: (recordKeys?: string[]) => Promise<boolean>;
  /** Fill the cards from the story. Paid: the guard's dialog asks first, and "no" is no failure. */
  fill: (options: { recordKeys?: string[]; guess: boolean }) => Promise<boolean>;
  /** Put the guesses the last fill kept on a card, as suggestions. Free. */
  guess: (recordKey?: string, stateKey?: string) => Promise<boolean>;
}

/** The target of the first records' start, in `busy` and `failure` (never a record key: those start with a letter and
 * hold no colon). */
export const START = 'start:first-records';

/** The target of the cards' fill, and of bringing in an earlier episode's cards. */
export const FILL = 'fill:cards';
export const CARRY = 'carry:cards';
const FILL_POLL_MS = 4000;

export const REASONS = {
  change: 'Decided on the character page',
  approve: 'Approved on the character page',
} as const;

/**
 * CD-103: `runId`, the run the page shows: its script's people the glossary does not list are asked about in the list's
 * questions, and an answer is taken against the same run. A new run is listed again; without one, as before.
 */
export function useRc3Step3Records(
  projectId: string | null,
  enabled: boolean,
  runId: string | null = null
): UseRc3Step3Records {
  const [list, setList] = useState<Step3RecordList | null>(null);
  const [loading, setLoading] = useState(false);
  const [readFailure, setReadFailure] = useState<Step3Failure | null>(null);
  const [failure, setFailure] = useState<UseRc3Step3Records['failure']>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [decided, setDecided] = useState(0);
  const [started, setStarted] = useState<Step3StartResult | null>(null);
  const [offers, setOffers] = useState<Step3CarryOffer[] | null>(null);
  const project = enabled ? projectId : null;
  const current = useRef(project);
  current.current = project;
  const run = enabled ? runId : null;
  const currentRun = useRef(run);
  currentRun.current = run;

  const reload = useCallback(async () => {
    if (!project) return;
    setLoading(true);
    // CD-103 fix pass (CD103R-Low-1): a read made for another run than the page shows now is dropped, as one for
    // another project is, so a slow read of an earlier run never replaces the questions of the run on the page.
    const asked = currentRun.current;
    const stillAsked = () => current.current === project && currentRun.current === asked;
    try {
      const read = await listStep3Records(project, asked);
      if (!stillAsked()) return;
      setList(read);
      setReadFailure(null);
    } catch (error) {
      if (stillAsked()) setReadFailure(failureOf(error));
    } finally {
      if (stillAsked()) setLoading(false);
    }
  }, [project]);

  useEffect(() => {
    setList(null);
    setFailure(null);
    setReadFailure(null);
    setDecided(0);
    setStarted(null);
    setOffers(null);
    if (project) void reload();
  }, [project, reload]);

  // While the cards are being filled, read again until it ends (a page opened meanwhile shows it too).
  const filling = list?.fill?.status === 'running';
  useEffect(() => {
    if (!project || !filling) return;
    const timer = setInterval(() => void reload(), FILL_POLL_MS);
    return () => clearInterval(timer);
  }, [project, filling, reload]);

  // What earlier episodes decided, once there are cards this person may change; a failed read only means no offer.
  const asksOffers = list !== null && list.records.length > 0 && list.available.change;
  const readOffers = useCallback(async () => {
    if (!project) return;
    const read = await readStep3Carry(project).catch(() => null);
    if (current.current === project && Array.isArray(read?.offers)) setOffers(read.offers);
  }, [project]);
  useEffect(() => {
    if (asksOffers) void readOffers();
  }, [asksOffers, readOffers]);

  // CD-103: another run on the page: its questions are read again (the project's state above is kept).
  const listedRun = useRef(run);
  useEffect(() => {
    if (listedRun.current === run) return;
    listedRun.current = run;
    if (project) void reload();
  }, [run, project, reload]);

  // One action at a time, also for two calls in the same tick (a state value read in a closure would let both pass).
  const running = useRef(false);
  const act = useCallback(
    async (target: string, run: () => Promise<unknown>): Promise<boolean> => {
      if (!project || running.current) return false;
      running.current = true;
      setBusy(target);
      setFailure(null);
      try {
        await run();
        return true;
      } catch (error) {
        // "Not now" in the cost dialog is the person's own answer, never a failure.
        const declined = error instanceof Step3RecordsError && isPaidGuardRefusal(error.code);
        if (!declined && current.current === project) setFailure({ target, why: failureOf(error) });
        return false;
      } finally {
        running.current = false;
        if (current.current === project) {
          setBusy(null);
          await reload();
        }
      }
    },
    [project, reload]
  );

  const change = useCallback(
    (record: Step3PageRecord, ops: Step3Op[], reason: string) =>
      act(record.recordKey, () => changeStep3Record(project as string, record, ops, reason)),
    [act, project]
  );
  // A decision that was taken (an approval or an answer) is counted, so what depends on the links is read again.
  const counted = useCallback(async (done: Promise<boolean>) => {
    const ok = await done;
    if (ok) setDecided((n) => n + 1);
    return ok;
  }, []);
  const approve = useCallback(
    (record: Step3PageRecord, named: string[]) =>
      counted(act(record.recordKey, () => approveStep3Record(project as string, record, named, REASONS.approve))),
    [act, counted, project]
  );
  const answer = useCallback(
    (questionId: string, reply: Step3Reply, questionIds: string[] = [questionId]) =>
      counted(
        act(questionId, () => answerStep3Question(project as string, questionIds, reply, undefined, currentRun.current))
      ),
    [act, counted, project]
  );
  // The start is counted as a decision is (what depends on the links is read again), though it decides nothing.
  const start = useCallback(
    () =>
      counted(
        act(START, async () => {
          const done = await startStep3Records(project as string);
          if (current.current === project) setStarted(done);
        })
      ),
    [act, counted, project]
  );

  const approveCard = useCallback(
    async (recordKey: string, stateKey: string): Promise<Step3RecordList | null> => {
      const taken: { list: Step3RecordList | null } = { list: null };
      // Each step reads the record as it is now: a decision names the version it is taken on.
      const fresh = async () => {
        const read = await listStep3Records(project as string, currentRun.current);
        const record = read.records.find((r) => r.recordKey === recordKey);
        if (!record) throw new Step3RecordsError(409, 'stale');
        return { read, record };
      };
      const ok = await counted(
        act(recordKey, async () => {
          let now = await fresh();
          const ops = cardOps(now.record, stateKey);
          if (ops.length > 0) {
            await changeStep3Record(project as string, now.record, ops, REASONS.change);
            now = await fresh();
          }
          const named = approvalPlan(now.record, stateKey);
          if (named.length > 0) {
            await approveStep3Record(project as string, now.record, named, REASONS.approve);
            now = await fresh();
          }
          taken.list = now.read;
        })
      );
      return ok ? taken.list : null;
    },
    [act, counted, project]
  );
  const choose = useCallback(
    (record: Step3PageRecord, stateKey: string) =>
      counted(act(record.recordKey, () => chooseStep3Version(project as string, record.recordKey, stateKey))),
    [act, counted, project]
  );
  const addVersion = useCallback(
    (record: Step3PageRecord, op: Extract<Step3Op, { op: 'addState' }>) =>
      counted(
        act(record.recordKey, async () => {
          const before = new Set((record.content?.states ?? []).map((s) => s.stateKey));
          await changeStep3Record(project as string, record, [op], REASONS.change);
          const read = await listStep3Records(project as string, currentRun.current);
          const states = read.records.find((r) => r.recordKey === record.recordKey)?.content?.states ?? [];
          const made = states.find((s) => !before.has(s.stateKey));
          if (made) await chooseStep3Version(project as string, record.recordKey, made.stateKey);
        })
      ),
    [act, counted, project]
  );
  const carry = useCallback(
    async (recordKeys?: string[]) => {
      const ok = await counted(act(CARRY, () => carryStep3Records(project as string, recordKeys)));
      if (ok) await readOffers();
      return ok;
    },
    [act, counted, project, readOffers]
  );
  const fill = useCallback(
    (options: { recordKeys?: string[]; guess: boolean }) =>
      act(FILL, () => fillStep3Records(project as string, { ...options, runId: currentRun.current })),
    [act, project]
  );
  const guess = useCallback(
    (recordKey?: string, stateKey?: string) =>
      act(recordKey ?? FILL, () => takeStep3Guesses(project as string, recordKey, stateKey)),
    [act, project]
  );

  return {
    list, loading, readFailure, failure, busy, decided, started, reload, change, approve, answer, start,
    approveCard, addVersion, choose, offers, carry, fill, guess,
  };
}
