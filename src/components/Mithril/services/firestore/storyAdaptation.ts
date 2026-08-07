import {
  collection,
  deleteDoc,
  doc,
  getDoc,
  getDocs,
  setDoc,
  Timestamp,
  writeBatch,
} from 'firebase/firestore';
import { nanoid } from 'nanoid';
import { db } from '@/lib/firestore';
import { StoryAdaptationDocument, AdaptedScene } from './types';

export type { AdaptedScene };

const getRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'storyAdaptation', 'data');

const getPartsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'storyAdaptation', 'data', 'parts');

const getPartRef = (projectId: string, partIndex: number) =>
  doc(db, 'projects', projectId, 'storyAdaptation', 'data', 'parts', `part_${partIndex}`);

export async function getStoryAdaptation(
  projectId: string
): Promise<StoryAdaptationDocument | null> {
  const docRef = getRef(projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  return docSnap.data() as StoryAdaptationDocument;
}

export async function getStoryAdaptations(
  projectId: string
): Promise<Record<number, StoryAdaptationDocument>> {
  const snapshot = await getDocs(getPartsCollection(projectId));
  const parts: Record<number, StoryAdaptationDocument> = {};

  snapshot.docs.forEach((docSnapshot) => {
    const data = docSnapshot.data() as StoryAdaptationDocument;
    const partIndex = data.partIndex ?? Number(docSnapshot.id.replace('part_', ''));
    if (!Number.isNaN(partIndex)) {
      parts[partIndex] = { ...data, partIndex };
    }
  });

  if (Object.keys(parts).length > 0) {
    return parts;
  }

  const legacy = await getStoryAdaptation(projectId);
  if (!legacy) {
    return {};
  }

  const partIndex = legacy.partIndex ?? 0;
  return {
    [partIndex]: { ...legacy, partIndex },
  };
}

/** Firestore's setDoc rejects any field whose value is literally `undefined`.
 *  Callers frequently pass optional fields (ragReferences, ragSkipped,
 *  directionValidation) as undefined, so drop those keys before writing. */
function stripUndefined<T extends Record<string, unknown>>(obj: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(obj).filter(([, v]) => v !== undefined)
  ) as Partial<T>;
}

type FrozenOriginal = Pick<
  StoryAdaptationDocument,
  'originalScenes' | 'originalJobId' | 'originalCapturedAt'
>;

/** #734: every scene gets a stable id that survives reorder and delete. Backfilled here
 *  rather than at the call sites, because `saveStoryAdaptation` is a `setDoc` *without*
 *  merge — a field threaded through callers would be wiped by whichever caller omits it
 *  (the JSON-import path passes only six fields). */
function withSceneUids(scenes: AdaptedScene[] | undefined): AdaptedScene[] | undefined {
  if (!Array.isArray(scenes)) return scenes;
  return scenes.map((scene) => (scene?.sceneUid ? scene : { ...scene, sceneUid: nanoid() }));
}

/** #734: decide whether this write seeds a new frozen AI original, carries the existing
 *  one forward, or clears it.
 *
 *  Keyed on the previous doc's `originalJobId` rather than its `jobId`, so a
 *  backend-promoted regen (`promote_story_adaptation_result`, which writes a fresh
 *  `jobId` with `merge=True` and never seeds an original) re-seeds on the next frontend
 *  save instead of silently pairing new scenes against a stale original. */
function resolveFrozenOriginal(
  jobId: string | undefined,
  scenes: AdaptedScene[] | undefined,
  prev: StoryAdaptationDocument | null
): FrozenOriginal {
  // JSON import — there is no AI draft to compare against, so drop any stale one.
  if (jobId === undefined) return {};

  // Same job that produced the frozen original: this is a director edit. Keep it.
  if (prev?.originalJobId === jobId) {
    return {
      originalScenes: prev.originalScenes,
      originalJobId: prev.originalJobId,
      originalCapturedAt: prev.originalCapturedAt,
    };
  }

  // A new AI result — it becomes the new original.
  return {
    originalScenes: scenes,
    originalJobId: jobId,
    originalCapturedAt: Timestamp.now(),
  };
}

export async function saveStoryAdaptation(
  projectId: string,
  data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>
): Promise<void> {
  const partIndex = data.partIndex ?? 0;
  const docRef = getPartRef(projectId, partIndex);
  const existing = await getDoc(docRef);
  const prev = existing.exists() ? (existing.data() as StoryAdaptationDocument) : null;

  const adaptedScenes = withSceneUids(data.adaptedScenes);
  // Seeded from the backfilled array so original and edited scenes share sceneUids.
  const frozenOriginal = resolveFrozenOriginal(data.jobId, adaptedScenes, prev);

  await setDoc(docRef, {
    ...stripUndefined(data),
    ...(adaptedScenes !== undefined ? { adaptedScenes } : {}),
    ...stripUndefined(frozenOriginal),
    partIndex,
    projectId,
    createdAt: prev?.createdAt ?? Timestamp.now(),
    updatedAt: Timestamp.now(),
  });

  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

export async function deleteStoryAdaptation(projectId: string, partIndex?: number): Promise<void> {
  if (partIndex !== undefined) {
    await deleteDoc(getPartRef(projectId, partIndex));
    return;
  }

  const snapshot = await getDocs(getPartsCollection(projectId));
  const batch = writeBatch(db);
  snapshot.docs.forEach((docSnapshot) => {
    batch.delete(docSnapshot.ref);
  });
  batch.delete(getRef(projectId));
  await batch.commit();
}
