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

export async function saveStoryAdaptation(
  projectId: string,
  data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>
): Promise<void> {
  const partIndex = data.partIndex ?? 0;
  const docRef = getPartRef(projectId, partIndex);
  const existing = await getDoc(docRef);

  await setDoc(docRef, {
    ...stripUndefined(data),
    partIndex,
    projectId,
    createdAt: existing.exists() ? existing.data().createdAt : Timestamp.now(),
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
