import { doc, getDoc, setDoc } from 'firebase/firestore';
import { db } from '@/lib/firestore';

export interface PromptTranslationCacheEntry {
  en: string;
  ko: string;
  model: string;
  promptVersion: string;
}

const getCacheRef = (projectId: string, hash: string) =>
  doc(db, 'projects', projectId, 'promptTranslations', hash);

/** EN->KO reading-layer translation cache (#804). Never holds write-side canonical text. */
export async function getCachedPromptTranslation(
  projectId: string,
  hash: string
): Promise<PromptTranslationCacheEntry | null> {
  const snap = await getDoc(getCacheRef(projectId, hash));
  if (!snap.exists()) return null;
  return snap.data() as PromptTranslationCacheEntry;
}

export async function setCachedPromptTranslation(
  projectId: string,
  hash: string,
  data: PromptTranslationCacheEntry
): Promise<void> {
  await setDoc(getCacheRef(projectId, hash), data);
}
