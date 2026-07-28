/**
 * QA Loop human-review read/write helpers (#682).
 *
 * Judges write sampled verdicts to job_queue/{job_id}/eval_scores/judge_{gate}
 * (see `judge_qa.py`); this module surfaces the flagged ones (fail /
 * needs_human_review) for a human reviewer, and persists their decision to
 * the mirror-image job_queue/{job_id}/human_review/{gate} subcollection via
 * the `/api/qa-review/submit` proxy.
 */
import {
  collectionGroup,
  collection,
  doc,
  query,
  where,
  onSnapshot,
  Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type {
  HumanReviewDecision,
  HumanReviewDoc,
  JudgeVerdictDoc,
  PromoteRegenerationResult,
  QaGateId,
  RegeneratePreviewResult,
  RegenerateResult,
} from './types';

export interface FlaggedJudgeVerdict extends JudgeVerdictDoc {
  jobId: string;
}

const FLAGGED_VERDICTS: Array<JudgeVerdictDoc['verdict']> = ['fail', 'needs_human_review'];

/**
 * Subscribes to flagged (fail / needs_human_review) judge verdicts across all
 * jobs, for the given gate list, via a `collectionGroup('eval_scores')` query.
 *
 * NOTE: this requires a Firestore composite index on the `eval_scores`
 * collection group (fields: `gate` ASC, `verdict` ASC — Firestore will
 * propose the exact composite via a console link in the first `failed-
 * precondition` error if it isn't already deployed). Creating it requires
 * Firebase console/CLI access this environment doesn't have — see the
 * follow-up note in the PR description.
 */
export function subscribeToFlaggedJudgeVerdicts(
  gates: QaGateId[],
  onUpdate: (docs: FlaggedJudgeVerdict[]) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  const verdictsQuery = query(
    collectionGroup(db, 'eval_scores'),
    where('gate', 'in', gates),
    where('verdict', 'in', FLAGGED_VERDICTS),
  );

  return onSnapshot(
    verdictsQuery,
    (snapshot) => {
      const items = snapshot.docs
        .map((docSnapshot) => {
          const data = docSnapshot.data() as JudgeVerdictDoc;
          const jobId = docSnapshot.ref.parent.parent?.id;
          if (!jobId) return null;
          return { ...data, jobId } as FlaggedJudgeVerdict;
        })
        .filter((item): item is FlaggedJudgeVerdict => item !== null);

      onUpdate(items);
    },
    (error) => {
      // Most likely cause: missing Firestore composite index on the
      // eval_scores collection group (gate ASC, verdict ASC) — the
      // failed-precondition error carries a console link to create it.
      console.error('subscribeToFlaggedJudgeVerdicts failed', error);
      onError?.(error);
    },
  );
}

/**
 * Subscribes to the human review decision (if any) for one job+gate.
 */
export function subscribeToHumanReviewStatus(
  jobId: string,
  gate: string,
  onUpdate: (reviewDoc: HumanReviewDoc | null) => void,
): Unsubscribe {
  const reviewRef = doc(db, 'job_queue', jobId, 'human_review', gate);
  return onSnapshot(reviewRef, (snapshot) => {
    if (!snapshot.exists()) {
      onUpdate(null);
      return;
    }
    onUpdate(snapshot.data() as HumanReviewDoc);
  });
}

/**
 * Subscribes to all judge verdicts (any status) recorded for one job, useful
 * for the item-detail view to show the raw verdict doc alongside its
 * human_review sibling.
 */
export function subscribeToJobJudgeVerdicts(
  jobId: string,
  onUpdate: (docs: JudgeVerdictDoc[]) => void,
): Unsubscribe {
  const colRef = collection(db, 'job_queue', jobId, 'eval_scores');
  const judgeQuery = query(colRef, where('sampled', '==', true));
  return onSnapshot(judgeQuery, (snapshot) => {
    const items = snapshot.docs
      .filter((d) => d.id.startsWith('judge_'))
      .map((d) => d.data() as JudgeVerdictDoc);
    onUpdate(items);
  });
}

export async function submitHumanReview(
  jobId: string,
  gate: string,
  decision: HumanReviewDecision,
  note?: string,
): Promise<void> {
  const response = await fetch('/api/qa-review/submit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      job_id: jobId,
      gate,
      decision,
      reviewer_note: note ?? null,
    }),
  });

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error((data as { error?: string }).error || `Failed to submit review (${response.status})`);
  }
}

/**
 * Read-only eligibility + estimated-cost check for "Request regenerate"
 * (#696). Call before showing the confirm dialog; has no side effects.
 */
export async function previewRegenerate(jobId: string, gate: string): Promise<RegeneratePreviewResult> {
  const response = await fetch('/api/qa-review/regenerate/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ job_id: jobId, gate }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error((data as { error?: string }).error || `Failed to preview regenerate (${response.status})`);
  }
  return data as RegeneratePreviewResult;
}

/**
 * Enqueues an actual re-run of the flagged unit for one QA gate (#696).
 * Only wired for gate7_prop_style_identity and gate4_story_adaptation_break —
 * see `app/core/qa_regenerate.py` for why. Call only after the human has
 * confirmed the cost shown by `previewRegenerate`.
 */
export async function requestRegenerate(jobId: string, gate: string): Promise<RegenerateResult> {
  const response = await fetch('/api/qa-review/regenerate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ job_id: jobId, gate }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error((data as { error?: string }).error || `Failed to regenerate (${response.status})`);
  }
  return data as RegenerateResult;
}

/**
 * Promotes a completed gate4 regeneration into the authoritative adaptation
 * (#696). Backend refuses if any storyboard/i2v_storyboard job already exists
 * for the project/part — see `promote_regeneration` in `qa_review.py`.
 */
export async function promoteRegeneration(jobId: string, gate: string): Promise<PromoteRegenerationResult> {
  const response = await fetch('/api/qa-review/regenerate/promote', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ job_id: jobId, gate }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error((data as { error?: string }).error || `Failed to promote (${response.status})`);
  }
  return data as PromoteRegenerationResult;
}
