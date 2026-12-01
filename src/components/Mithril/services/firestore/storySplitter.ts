import { doc, getDoc, setDoc, deleteDoc, arrayUnion, Timestamp } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { StorySplitsDocument, SaveStorySplitsInput } from './types';

const getStorySplitsRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'storySplits', 'data');

/**
 * The stored document, exactly as Firestore holds it — no job-status fallback.
 *
 * `getStorySplits` below falls back to a *relative* `/api/...` fetch when `parts` is empty,
 * which only resolves in a browser. Node callers (scripts/) must use this instead: there a
 * relative URL throws `ERR_INVALID_URL`, and the caller is responsible for deciding whether
 * to reach the backend itself.
 */
export async function getStorySplitsDocument(
  projectId: string
): Promise<StorySplitsDocument | null> {
  const docSnap = await getDoc(getStorySplitsRef(projectId));
  return docSnap.exists() ? (docSnap.data() as StorySplitsDocument) : null;
}

/**
 * Get story splits document
 */
export async function getStorySplits(
  projectId: string
): Promise<StorySplitsDocument | null> {
  const data = await getStorySplitsDocument(projectId);

  if (!data) {
    return null;
  }

  if (data.parts && data.parts.length > 0) {
    return data;
  }

  // #1062: the worker may save just after the page cancelled it, putting its job id back.
  // That split is not the producer's any more.
  if (data.jobId && data.cancelledJobIds?.includes(data.jobId)) {
    const { jobId: _jobId, resultKey: _resultKey, partsMetadata: _partsMetadata, ...rest } = data;
    return rest;
  }

  if (data.jobId) {
    try {
      const response = await fetch(`/api/story-splitter/orchestrator/status?jobId=${data.jobId}`);
      if (response.ok) {
        const jobStatus = await response.json();
        if (jobStatus.status === "completed" && jobStatus.parts) {
          return {
            ...data,
            parts: jobStatus.parts,
          };
        }
      } else {
        const error = await response.json().catch(() => null);
        console.warn("Failed to fetch story splitter job status:", error);
      }
    } catch (err) {
      console.error("Error fetching story splitter job status:", err);
    }
  }

  return data;
}

/**
 * Save story splits document
 */
export async function saveStorySplits(
  projectId: string,
  input: SaveStorySplitsInput
): Promise<void> {
  const docRef = getStorySplitsRef(projectId);

  const data: Record<string, unknown> = {
    guidelines: input.guidelines,
    parts: input.parts,
    generatedAt: Timestamp.now(),
  };

  if (input.jobId !== undefined) {
    data.jobId = input.jobId;
  }

  await setDoc(docRef, data, { merge: true });

  // Update project metadata timestamp
  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

/**
 * Update just the jobId in story splits document
 */
export async function updateStorySplitsJobId(
  projectId: string,
  jobId: string | null
): Promise<void> {
  const docRef = getStorySplitsRef(projectId);
  await setDoc(docRef, { jobId }, { merge: true });
}

/**
 * Remember a split job the page cancelled, so whatever it still saves is ignored (#1062).
 * `clearJobId` also stops a reload from picking the job up; leave it off for a job whose id
 * was never saved, so a newer job's id is not wiped.
 */
export async function markStorySplitJobCancelled(
  projectId: string,
  jobId: string,
  { clearJobId }: { clearJobId: boolean }
): Promise<void> {
  await setDoc(
    getStorySplitsRef(projectId),
    { cancelledJobIds: arrayUnion(jobId), ...(clearJobId ? { jobId: null } : {}) },
    { merge: true }
  );
}

/**
 * Delete story splits document
 */
export async function deleteStorySplits(projectId: string): Promise<void> {
  const docRef = getStorySplitsRef(projectId);
  await deleteDoc(docRef);
}
