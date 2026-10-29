import {
  collection,
  doc,
  onSnapshot,
  setDoc,
  Timestamp,
  type Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { Rc3Direction, Rc3Run } from './types';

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

// --- Direction (#981): projects/{projectId}/rc3Runs/{runId}/directions/{directionId} ---

function getDirectionsCollection(projectId: string, runId: string) {
  return collection(db, 'projects', projectId, 'rc3Runs', runId, 'directions');
}

/** Fill the fields a half-written (still `running`) direction doc may not have yet. */
export function toRc3Direction(
  id: string,
  runId: string,
  data: Partial<Rc3Direction>
): Rc3Direction {
  return {
    status: 'running',
    scriptDigest: '',
    model: null,
    assets: [],
    assetSources: {},
    unused: [],
    unlinked: [],
    missing: { characters: [], locations: [] },
    direction: null,
    issues: [],
    checkErrors: [],
    directionDigest: null,
    approval: null,
    calls: [],
    error: null,
    jobId: id,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
    runId,
  };
}

/** Newest first, same rule as runs. */
export function sortRc3Directions(directions: Rc3Direction[]): Rc3Direction[] {
  const seconds = (d: Rc3Direction) => d.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...directions].sort((a, b) => seconds(b) - seconds(a));
}

export function subscribeToRc3Directions(
  projectId: string,
  runId: string,
  callback: (directions: Rc3Direction[]) => void
): Unsubscribe {
  return onSnapshot(getDirectionsCollection(projectId, runId), (snapshot) => {
    callback(
      sortRc3Directions(
        snapshot.docs.map((docSnapshot) =>
          toRc3Direction(docSnapshot.id, runId, docSnapshot.data() as Partial<Rc3Direction>)
        )
      )
    );
  });
}

/** True only while the approval still matches the direction the page shows. */
export function isRc3DirectionApproved(direction: Rc3Direction): boolean {
  return Boolean(
    direction.approval &&
      direction.directionDigest &&
      direction.approval.directionDigest === direction.directionDigest
  );
}

/**
 * Record the PD's approval of a direction (#981 R9). Same `merge: true`, one-key pattern as
 * `markRc3ScriptApproved`; `directionDigest` pins it to the shots the PD was shown.
 */
export async function markRc3DirectionApproved(
  projectId: string,
  runId: string,
  directionId: string,
  directionDigest: string,
  approver: { id: string; name: string }
): Promise<void> {
  await setDoc(
    doc(db, 'projects', projectId, 'rc3Runs', runId, 'directions', directionId),
    {
      approval: {
        directionDigest,
        approvedBy: approver,
        approvedAt: Timestamp.now(),
      },
    },
    { merge: true }
  );
}
