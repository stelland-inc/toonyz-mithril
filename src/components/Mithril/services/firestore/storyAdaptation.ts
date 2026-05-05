import { doc, getDoc, setDoc, deleteDoc, Timestamp } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { StoryAdaptationDocument, AdaptedScene } from './types';

export type { AdaptedScene };

const getRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'storyAdaptation', 'data');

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

export async function saveStoryAdaptation(
  projectId: string,
  data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>
): Promise<void> {
  const docRef = getRef(projectId);
  const existing = await getDoc(docRef);

  await setDoc(docRef, {
    ...data,
    projectId,
    createdAt: existing.exists() ? existing.data().createdAt : Timestamp.now(),
    updatedAt: Timestamp.now(),
  });

  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

export async function deleteStoryAdaptation(projectId: string): Promise<void> {
  const docRef = getRef(projectId);
  await deleteDoc(docRef);
}
