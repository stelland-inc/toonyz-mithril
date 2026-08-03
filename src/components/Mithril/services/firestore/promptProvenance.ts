/**
 * Per-project prompt provenance ledger — #712, frontend half of #716.
 *
 * Direct routes (`src/app/api/*`) render a `PromptTemplate` and return a
 * `promptProvenance` entry alongside their payload. This upserts that entry into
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
import {
  Timestamp,
  collection,
  doc,
  getDocs,
  increment,
  orderBy,
  query,
  setDoc,
  where,
} from 'firebase/firestore';

import { db } from '@/lib/firestore';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';

export interface PromptProvenanceDocument extends PromptProvenance {
  /** Number of calls recorded against this prompt version for this project. */
  callCount: number;
  updatedAt: Timestamp;
}

const getProvenanceCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'promptProvenance');

/**
 * One doc per (project, prompt version). Several call sites fire inside
 * per-image loops, so append-per-call would put hundreds of near-identical
 * docs under a project to answer a question that only needs one. Firestore
 * document IDs may not contain `/`; `@` and the rest of a prompt stamp are
 * fine.
 */
const provenanceDocId = (promptStamp: string) => promptStamp.replace(/\//g, '_');

/**
 * Records one LLM call's provenance on the project ledger.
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
  provenance: PromptProvenance | PromptProvenance[] | undefined | null,
): Promise<void> {
  if (!projectId || !provenance) return;

  // Some routes render two templates into one call (a system and a user
  // prompt). Both ran, so both get an entry — attributing the output to only
  // one of them would make the ledger wrong in exactly the way it exists to
  // prevent.
  if (Array.isArray(provenance)) {
    await Promise.all(provenance.map((entry) => recordPromptProvenance(projectId, entry)));
    return;
  }

  try {
    await setDoc(
      doc(getProvenanceCollection(projectId), provenanceDocId(provenance.promptStamp)),
      {
        ...provenance,
        // No `createdAt`: a merge write cannot express "set only if absent", so
        // it would be overwritten on every call and mean nothing. `updatedAt`
        // (last use) plus `callCount` is what the ledger is actually asked.
        updatedAt: Timestamp.now(),
        callCount: increment(1),
      },
      { merge: true },
    );
  } catch (error) {
    console.error('[promptProvenance] failed to record prompt provenance', {
      projectId,
      promptStamp: provenance.promptStamp,
      error,
    });
  }
}

/**
 * Reads a project's ledger, most recently used first. Intended for debugging and for the
 * "what produced this project" question — not on any render path.
 */
export async function getPromptProvenance(
  projectId: string,
  promptStamp?: string,
): Promise<PromptProvenanceDocument[]> {
  const base = getProvenanceCollection(projectId);
  const q = promptStamp
    ? query(base, where('promptStamp', '==', promptStamp), orderBy('updatedAt', 'desc'))
    : query(base, orderBy('updatedAt', 'desc'));

  const snap = await getDocs(q);
  return snap.docs.map((d) => d.data() as PromptProvenanceDocument);
}
