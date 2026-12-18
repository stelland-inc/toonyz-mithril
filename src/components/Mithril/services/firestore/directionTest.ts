import { collection, onSnapshot, query, where, type Unsubscribe, type QueryConstraint } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { JobQueueDocument } from './jobQueue';

export const DIRECTION_TEST_PROJECT_ID = 'direction-test';

function createdAtMillis(job: JobQueueDocument): number {
  return Date.parse(job.created_at) || 0;
}

/**
 * Live list of direction-test tries, newest first.
 * Pass a user id to see only that user's tries; pass null (admin) to see everyone's.
 * Equality filters only, so no composite index; ordering happens here.
 * Firestore ends a listener for good after an error (e.g. permission-denied), so `onError` is the caller's
 * only sign that the list stopped updating.
 */
export function subscribeToDirectionTestJobs(
  userId: string | null,
  callback: (jobs: JobQueueDocument[]) => void,
  onError: (error: Error) => void = () => {}
): Unsubscribe {
  const constraints: QueryConstraint[] = [where('project_id', '==', DIRECTION_TEST_PROJECT_ID)];
  if (userId !== null) constraints.push(where('user_id', '==', userId));

  return onSnapshot(
    query(collection(db, 'job_queue'), ...constraints),
    (snapshot) => {
      const jobs = snapshot.docs.map((d) => ({ ...d.data(), id: d.id }) as JobQueueDocument);
      jobs.sort((a, b) => createdAtMillis(b) - createdAtMillis(a));
      callback(jobs);
    },
    (error) => {
      console.error('[direction-test] try list listener stopped', error);
      onError(error);
    }
  );
}
