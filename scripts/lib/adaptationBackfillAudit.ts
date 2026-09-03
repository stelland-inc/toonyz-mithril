/**
 * Pure classification + reporting for the `originalScenes` backfill audit (epic #733).
 *
 * `listAdaptationSceneCounts` drops every adaptation doc without `originalScenes` into an
 * `excludedCases` tally — 139 of 157 at the time of writing — so the measured first-pass
 * rate rests on a denominator of 18. Those docs are not all lost: the AI draft that would
 * have been frozen is still on the job document under `story_adaptation_result`
 * (`services/firestore.py:1884`), so a doc carrying a `jobId` whose job still exists is
 * recoverable.
 *
 * This module decides recoverable-vs-lost and renders the report. It performs no IO and
 * writes nothing, so the counts can be unit-tested and the audit can be read before any
 * backfill is written.
 */

/** What the audit knows about one adaptation part document. */
export interface AdaptationDocSummary {
  projectId: string;
  partIndex: number;
  /** True once `originalScenes` is an array — the doc is already scoreable. */
  hasOriginalScenes: boolean;
  /** Absent on JSON-import docs, which never had an AI draft. */
  jobId?: string;
  /** `adaptedScenes.length` — the director's current version, for drift reporting. */
  currentSceneCount: number;
}

/** What the audit found on the job document a doc's `jobId` points at. */
export interface JobResultSummary {
  /** False when `story_adaptation_result` is absent (job failed, or never wrote one). */
  hasResult: boolean;
  /** `story_adaptation_result.adaptedScenes.length`. */
  sceneCount: number;
  /**
   * `persist_result === false` marks a throwaway comparison run (the without-RAG-context
   * A/B side, `jobQueue.ts:249`). Its result is not the draft the director worked from and
   * must never be frozen as the original.
   */
  persistResult?: boolean;
}

export type BackfillStatus =
  /** Already has `originalScenes` — nothing to do. */
  | 'already_frozen'
  /** Job doc holds a usable draft. This is the recoverable set. */
  | 'recoverable'
  /** No `jobId`: JSON import. No AI draft ever existed, so it is correctly unscoreable. */
  | 'no_job_id'
  /** `jobId` present but the job document is gone — purged by `/admin` job cleanup. */
  | 'job_missing'
  /** Job exists but carries no `story_adaptation_result`. */
  | 'job_no_result'
  /** Job exists but is a `persist_result: false` throwaway A/B run. */
  | 'job_throwaway';

export interface AuditRow {
  projectId: string;
  partIndex: number;
  status: BackfillStatus;
  /** Scenes the backfill would freeze. Zero for every non-recoverable status. */
  recoverableSceneCount: number;
  /**
   * `currentSceneCount - recoverableSceneCount` for a recoverable row. Negative means the
   * director added scenes, positive means deletes. Informational only: a drifted count is
   * exactly the correction the first-pass rate exists to measure, never a reason to skip.
   */
  sceneDrift: number;
}

/**
 * Classify one document against the job it points at.
 *
 * `job` is `null` when the lookup found nothing, and `undefined` when no lookup was
 * attempted (no `jobId`). Both are distinguished in the output because they mean different
 * things: one is a purged job, the other a JSON import that was never generated.
 */
export function classifyDoc(
  doc: AdaptationDocSummary,
  job: JobResultSummary | null | undefined
): AuditRow {
  const base = { projectId: doc.projectId, partIndex: doc.partIndex };
  const lost = (status: BackfillStatus): AuditRow => ({
    ...base,
    status,
    recoverableSceneCount: 0,
    sceneDrift: 0,
  });

  if (doc.hasOriginalScenes) return lost('already_frozen');
  if (!doc.jobId) return lost('no_job_id');
  if (job === null || job === undefined) return lost('job_missing');
  if (job.persistResult === false) return lost('job_throwaway');
  if (!job.hasResult || job.sceneCount === 0) return lost('job_no_result');

  return {
    ...base,
    status: 'recoverable',
    recoverableSceneCount: job.sceneCount,
    sceneDrift: doc.currentSceneCount - job.sceneCount,
  };
}

export interface AuditTotals {
  byStatus: Record<BackfillStatus, number>;
  /** Docs the backfill would write. */
  recoverableDocs: number;
  /** Scenes those docs would add to the first-pass denominator. */
  recoverableScenes: number;
  /** Recoverable docs whose scene count no longer matches the draft. */
  driftedDocs: number;
  totalDocs: number;
}

const EMPTY_BY_STATUS: Record<BackfillStatus, number> = {
  already_frozen: 0,
  recoverable: 0,
  no_job_id: 0,
  job_missing: 0,
  job_no_result: 0,
  job_throwaway: 0,
};

export function summarize(rows: AuditRow[]): AuditTotals {
  const byStatus = { ...EMPTY_BY_STATUS };
  let recoverableScenes = 0;
  let driftedDocs = 0;

  for (const row of rows) {
    byStatus[row.status] += 1;
    if (row.status !== 'recoverable') continue;
    recoverableScenes += row.recoverableSceneCount;
    if (row.sceneDrift !== 0) driftedDocs += 1;
  }

  return {
    byStatus,
    recoverableDocs: byStatus.recoverable,
    recoverableScenes,
    driftedDocs,
    totalDocs: rows.length,
  };
}

const STATUS_LABEL: Record<BackfillStatus, string> = {
  already_frozen: 'already frozen      ',
  recoverable: 'RECOVERABLE         ',
  no_job_id: 'no jobId (import)   ',
  job_missing: 'job purged          ',
  job_no_result: 'job has no result   ',
  job_throwaway: 'job is A/B throwaway',
};

/** Statuses printed in a fixed order so two runs are diffable. */
const STATUS_ORDER: BackfillStatus[] = [
  'recoverable',
  'already_frozen',
  'no_job_id',
  'job_missing',
  'job_no_result',
  'job_throwaway',
];

export function renderAuditReport(rows: AuditRow[], sampleSize = 10): string {
  const totals = summarize(rows);
  const lines: string[] = [];

  lines.push(`adaptation docs scanned: ${totals.totalDocs}`);
  lines.push('');

  for (const status of STATUS_ORDER) {
    const count = totals.byStatus[status];
    if (count === 0) continue;
    lines.push(`  ${STATUS_LABEL[status]}  ${String(count).padStart(4)}`);
  }

  lines.push('');
  const scoreable = totals.byStatus.already_frozen;
  const after = scoreable + totals.recoverableDocs;
  lines.push(
    `scoreable cases: ${scoreable} now  ->  ${after} after backfill ` +
      `(+${totals.recoverableDocs} docs, +${totals.recoverableScenes} scenes)`
  );

  if (totals.driftedDocs > 0) {
    lines.push(
      `  ${totals.driftedDocs} recoverable doc(s) have a scene count that no longer matches ` +
        'the draft — expected, those are the corrections.'
    );
  }

  const recoverable = rows.filter((row) => row.status === 'recoverable');
  if (recoverable.length > 0) {
    lines.push('');
    lines.push(`-- recoverable (first ${Math.min(sampleSize, recoverable.length)}) --`);
    for (const row of recoverable.slice(0, sampleSize)) {
      const drift =
        row.sceneDrift === 0 ? '' : `  (now ${row.sceneDrift > 0 ? '-' : '+'}${Math.abs(row.sceneDrift)})`;
      lines.push(
        ` . ${row.projectId} part ${row.partIndex}  ${row.recoverableSceneCount} scenes${drift}`
      );
    }
    if (recoverable.length > sampleSize) {
      lines.push(` . ...and ${recoverable.length - sampleSize} more`);
    }
  }

  lines.push('');
  lines.push('READ-ONLY — nothing was written.');
  return lines.join('\n');
}
