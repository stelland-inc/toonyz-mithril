import {
  collection,
  doc,
  getDoc,
  getDocs,
  query,
  setDoc,
  Timestamp,
  where,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type {
  AdaptationPairDocument,
  AdaptationPairOp,
  AdaptedScene,
  ReasonCode,
} from './types';

/** Top level, not a project subcollection — aggregation is cross-project (#733). */
const PAIRS_COLLECTION = 'adaptationPairs';

const getPairsCollection = () => collection(db, PAIRS_COLLECTION);

const getPairRef = (pairId: string) => doc(db, PAIRS_COLLECTION, pairId);

/** Deterministic, so repeated edits to one scene upsert into a single pair instead of
 *  accumulating a row per keystroke-batch. */
export function buildPairId(projectId: string, partIndex: number, sceneUid: string): string {
  return `${projectId}_${partIndex}_${sceneUid}`;
}

const HANGUL_RE = /[가-힣]/;

/** Language of `scene`'s AI-draft action/dialogue text (#886) — checked against the clip
 *  text directly rather than IdConverter's gate, since a scene can be re-adapted long after
 *  the chunk that fed it, and the text itself is the only thing this needs to be accurate
 *  about. First clip with any text decides it; a scene with no clip text falls back to `en`,
 *  matching pre-gate behavior. */
export function detectSceneSourceLanguage(scene: AdaptedScene): 'ko' | 'en' {
  for (const clip of scene.clips ?? []) {
    const text = `${clip.action ?? ''} ${clip.dialogue ?? ''}`;
    if (text.trim() && HANGUL_RE.test(text)) return 'ko';
    if (text.trim()) return 'en';
  }
  return 'en';
}

export interface CaptureAdaptationPairInput {
  projectId: string;
  partIndex: number;
  sceneUid: string;
  op: AdaptationPairOp;
  /** The director's version. `null` for a delete. */
  edited: AdaptedScene | null;
  /** Reorder only — where the scene came from and landed. */
  fromIndex?: number | null;
  toIndex?: number | null;
  /** The frozen AI draft array (`StoryAdaptationDocument.originalScenes`). */
  originalScenes: AdaptedScene[] | undefined;
  genre?: string;
  targetDurationSeconds?: number | null;
  originalJobId?: string;
  directorId: string;
  directorName: string;
}

/**
 * Record (or refresh) one director correction.
 *
 * Skips silently — returns `null` — when there is nothing to pair against: a legacy
 * document with no `originalScenes`, a scene with no `sceneUid`, or a `sceneUid` the
 * frozen original does not contain (a scene the director added by hand).
 *
 * Never throws into the caller's save path: capture is observational, and an edit must
 * persist whether or not the pair does.
 */
export async function captureAdaptationPair(
  input: CaptureAdaptationPairInput
): Promise<AdaptationPairDocument | null> {
  const { projectId, partIndex, sceneUid, originalScenes } = input;

  if (!projectId || !sceneUid || !Array.isArray(originalScenes)) return null;

  const original = originalScenes.find((scene) => scene?.sceneUid === sceneUid);
  if (!original) return null;

  const pairId = buildPairId(projectId, partIndex, sceneUid);
  const ref = getPairRef(pairId);

  try {
    const existing = await getDoc(ref);
    const prev = existing.exists() ? (existing.data() as AdaptationPairDocument) : null;
    const now = Timestamp.now();

    const pair: AdaptationPairDocument = {
      pairId,
      projectId,
      partIndex,
      sceneUid,
      op: input.op,
      // Always re-derived from the frozen original, so the pair stays AI-draft vs
      // latest-director-version rather than drifting into edit-vs-previous-edit.
      original,
      edited: input.edited,
      // A later patch to a scene that was also moved must not erase the move: `op` records
      // only the last operation, so these indices are the pair's only record that a
      // reorder happened at all.
      fromIndex: input.fromIndex ?? prev?.fromIndex ?? null,
      toIndex: input.toIndex ?? prev?.toIndex ?? null,
      // A reason already given survives later edits to the same scene.
      reasonCode: prev?.reasonCode ?? null,
      reasonNote: prev?.reasonNote ?? '',
      directorId: input.directorId,
      directorName: input.directorName,
      genre: input.genre ?? '',
      sourceLanguage: detectSceneSourceLanguage(original),
      targetDurationSeconds: input.targetDurationSeconds ?? null,
      originalJobId: input.originalJobId ?? null,
      createdAt: prev?.createdAt ?? now,
      updatedAt: now,
    };

    await setDoc(ref, pair);
    return pair;
  } catch (error) {
    console.error('Error capturing adaptation pair:', error);
    return null;
  }
}

/** Every pair for one project. Filtering by `reasonCode` happens client-side to keep
 *  this a single-field query — the volume is tens of rows, and a second equality filter
 *  would need a composite index. */
export async function listAdaptationPairs(projectId: string): Promise<AdaptationPairDocument[]> {
  const snapshot = await getDocs(
    query(getPairsCollection(), where('projectId', '==', projectId))
  );
  return snapshot.docs.map((docSnapshot) => docSnapshot.data() as AdaptationPairDocument);
}

/** Pairs the director has not yet given a reason for. */
export async function listUnlabeledAdaptationPairs(
  projectId: string
): Promise<AdaptationPairDocument[]> {
  const pairs = await listAdaptationPairs(projectId);
  return pairs.filter((pair) => !pair.reasonCode);
}

/** All pairs, every project — the aggregation read for `npm run pairs:stats` (#737). */
export async function listAllAdaptationPairs(): Promise<AdaptationPairDocument[]> {
  const snapshot = await getDocs(getPairsCollection());
  return snapshot.docs.map((docSnapshot) => docSnapshot.data() as AdaptationPairDocument);
}

export async function setAdaptationPairReason(
  pairId: string,
  reasonCode: ReasonCode,
  reasonNote: string
): Promise<void> {
  await setDoc(
    getPairRef(pairId),
    { reasonCode, reasonNote, updatedAt: Timestamp.now() },
    { merge: true }
  );
}
