/**
 * Per-project prompt provenance ledger — #712, frontend half of #716.
 *
 * Direct routes (`src/app/api/*`) render a `PromptTemplate` and return a
 * `promptProvenance` entry alongside their payload. This appends that entry to
 * `projects/{projectId}/promptProvenance`, which is the only durable record of
 * what prompt version produced a direct-route artifact — `logAICall` is a
 * no-op in production under the #166 policy.
 *
 * Turns "v3 shipped a regression, which projects are affected" into
 *
 *   query(
 *     collectionGroup(db, 'promptProvenance'),
 *     where('promptStamp', '==', 'character-analyze-v1@1.0.0'),
 *   )
 *
 * Backend equivalent is `promptProvenance`/`promptStamps` array fields on the
 * job doc (#716). Same field names, different container: a direct route has no
 * job doc to hang them off.
 *
 * Granularity is per project, not per artifact — this answers "which projects
 * got the bad version", not "which frame is poisoned". Per-artifact stamping is
 * a separate, larger slice of #712.
 */
import { Timestamp, addDoc, collection, getDocs, orderBy, query, where } from 'firebase/firestore';

import { db } from '@/lib/firestore';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';

export interface PromptProvenanceDocument extends PromptProvenance {
  createdAt: Timestamp;
}

const getProvenanceCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'promptProvenance');

/**
 * Appends one LLM call's provenance to the project ledger.
 *
 * Best-effort by design, matching the backend's per-stamp try/except: a
 * Firestore hiccup must never fail a generation the user already paid for.
 * Failures are logged and swallowed.
 *
 * Safe to call with `undefined` — routes migrated to return provenance and
 * routes not yet migrated share the same consumer code paths, so the caller
 * should not have to branch.
 */
export async function recordPromptProvenance(
  projectId: string,
  provenance: PromptProvenance | undefined | null,
): Promise<void> {
  if (!projectId || !provenance) return;

  try {
    await addDoc(getProvenanceCollection(projectId), {
      ...provenance,
      createdAt: Timestamp.now(),
    });
  } catch (error) {
    console.error('[promptProvenance] failed to record prompt provenance', {
      projectId,
      promptStamp: provenance.promptStamp,
      error,
    });
  }
}

/**
 * Reads a project's ledger, newest first. Intended for debugging and for the
 * "what produced this project" question — not on any render path.
 */
export async function getPromptProvenance(
  projectId: string,
  promptStamp?: string,
): Promise<PromptProvenanceDocument[]> {
  const base = getProvenanceCollection(projectId);
  const q = promptStamp
    ? query(base, where('promptStamp', '==', promptStamp), orderBy('createdAt', 'desc'))
    : query(base, orderBy('createdAt', 'desc'));

  const snap = await getDocs(q);
  return snap.docs.map((d) => d.data() as PromptProvenanceDocument);
}
