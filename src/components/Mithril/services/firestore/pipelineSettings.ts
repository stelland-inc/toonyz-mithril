import { doc, getDoc, setDoc, deleteDoc, deleteField, onSnapshot, type Unsubscribe } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { PipelineSettings } from './types';

/**
 * Pipeline-wide config (target duration / genre / custom instruction / episode
 * count) set at Stage 1 (IdConverter) and consumed downstream by StorySplitter
 * and StoryAdaptation as their defaults.
 *
 * Deliberately its own document: it is written before any chapter exists, so
 * storing it on `chapter/data` would both create a contentless chapter doc
 * (every `getChapter().content` consumer treats a present doc as real) and get
 * wiped by `saveChapter`, which is a full overwrite.
 */
const getPipelineSettingsRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'settings', 'pipeline');

export async function getPipelineSettings(projectId: string): Promise<PipelineSettings> {
  const docRef = getPipelineSettingsRef(projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return {};
  }

  return docSnap.data() as PipelineSettings;
}

/**
 * UX follow-up to the final E2E (21 Nov): the saved settings, live, so a change made in Story setup in another tab
 * reaches an open Script page. Server-confirmed values only: a pending local write is not saved yet (audit F8 shows a
 * value only once it is saved). The callback gets what `getPipelineSettings` would read.
 */
export function subscribeToPipelineSettings(
  projectId: string,
  onChange: (settings: PipelineSettings) => void
): Unsubscribe {
  return onSnapshot(getPipelineSettingsRef(projectId), (snap) => {
    if (snap.metadata.hasPendingWrites) return;
    onChange(snap.exists() ? (snap.data() as PipelineSettings) : {});
  });
}

/**
 * Merge-write a partial patch, so saving one field never drops the others.
 * An explicit `characterRefFormat: undefined` deletes the field (Default, #978).
 */
export async function savePipelineSettings(
  projectId: string,
  patch: PipelineSettings
): Promise<void> {
  const docRef = getPipelineSettingsRef(projectId);
  const data: Record<string, unknown> = { ...patch };
  if ('characterRefFormat' in patch && patch.characterRefFormat === undefined) {
    data.characterRefFormat = deleteField();
  }
  await setDoc(docRef, data, { merge: true });
}

export async function deletePipelineSettings(projectId: string): Promise<void> {
  const docRef = getPipelineSettingsRef(projectId);
  await deleteDoc(docRef);
}
