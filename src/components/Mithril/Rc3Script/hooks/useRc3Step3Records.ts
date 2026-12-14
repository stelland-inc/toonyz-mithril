'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import {
  Step3RecordsError,
  answerStep3Question,
  approveStep3Record,
  changeStep3Record,
  listStep3Records,
  startStep3Records,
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
}

/** The target of the first records' start, in `busy` and `failure` (never a record key: those start with a letter and
 * hold no colon). */
export const START = 'start:first-records';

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
    if (project) void reload();
  }, [project, reload]);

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
        if (current.current === project) setFailure({ target, why: failureOf(error) });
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

  return { list, loading, readFailure, failure, busy, decided, started, reload, change, approve, answer, start };
}
