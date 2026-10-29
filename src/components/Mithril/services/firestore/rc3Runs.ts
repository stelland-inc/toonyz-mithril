import {
  collection,
  doc,
  onSnapshot,
  setDoc,
  Timestamp,
  type Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { Rc3Run } from './types';

/**
 * RC3 test-lane runs (#980): `projects/{projectId}/rc3Runs/{runId}`.
 *
 * The backend writes everything except `approval`. Nothing outside the RC3 Script page
 * reads this collection, and `copyProject` does not copy it.
 */
function getRunsCollection(projectId: string) {
  return collection(db, 'projects', projectId, 'rc3Runs');
}

/** Fill the arrays a half-written (still `running`) run doc may not have yet. */
export function toRc3Run(id: string, data: Partial<Rc3Run>): Rc3Run {
  return {
    status: 'running',
    source: { partIndex: null, textDigest: '', paragraphCount: null },
    brief: {},
    model: null,
    storyPack: null,
    storyIssues: [],
    script: null,
    scriptIssues: [],
    checkErrors: [],
    views: null,
    approval: null,
    calls: [],
    error: null,
    jobId: id,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
  };
}

/** Newest first; a run whose server timestamp has not landed yet sorts first. */
export function sortRc3Runs(runs: Rc3Run[]): Rc3Run[] {
  const seconds = (run: Rc3Run) => run.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...runs].sort((a, b) => seconds(b) - seconds(a));
}

export function subscribeToRc3Runs(
  projectId: string,
  callback: (runs: Rc3Run[]) => void
): Unsubscribe {
  return onSnapshot(getRunsCollection(projectId), (snapshot) => {
    callback(
      sortRc3Runs(
        snapshot.docs.map((docSnapshot) => toRc3Run(docSnapshot.id, docSnapshot.data() as Partial<Rc3Run>))
      )
    );
  });
}

/**
 * True only while the approval still matches the script on the run. A run whose script was
 * replaced after approval (never done by the page today) would not count.
 */
export function isRc3ScriptApproved(run: Rc3Run): boolean {
  return Boolean(
    run.approval && run.views && run.approval.scriptDigest === run.views.scriptDigest
  );
}

/**
 * Record the PD's approval of a run's script (#980 R8).
 *
 * `merge: true` and the one `approval` key, like `markAdaptationReviewed`: it must never
 * rewrite the script it signs off. `scriptDigest` pins the approval to the script the PD
 * was shown (`run.views.scriptDigest`); the approver comes from the session user, never
 * from the run or the model.
 */
export async function markRc3ScriptApproved(
  projectId: string,
  runId: string,
  scriptDigest: string,
  approver: { id: string; name: string }
): Promise<void> {
  await setDoc(
    doc(db, 'projects', projectId, 'rc3Runs', runId),
    {
      approval: {
        scriptDigest,
        approvedBy: approver,
        approvedAt: Timestamp.now(),
      },
    },
    { merge: true }
  );
}
