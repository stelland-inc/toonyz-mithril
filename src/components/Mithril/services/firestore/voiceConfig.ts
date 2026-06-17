import { doc, getDoc, setDoc, serverTimestamp } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { ProjectVoiceConfig } from './types';

/**
 * Get the voice config for a project.
 * Stored at projects/<projectId>/voice_config/default.
 */
export async function getVoiceConfig(
  projectId: string
): Promise<ProjectVoiceConfig | null> {
  const ref = doc(db, 'projects', projectId, 'voice_config', 'default');
  const snap = await getDoc(ref);
  return snap.exists() ? (snap.data() as ProjectVoiceConfig) : null;
}

/**
 * Save (merge) the voice config for a project.
 */
export async function saveVoiceConfig(
  projectId: string,
  config: Omit<ProjectVoiceConfig, 'updatedAt'>
): Promise<void> {
  const ref = doc(db, 'projects', projectId, 'voice_config', 'default');
  await setDoc(ref, { ...config, updatedAt: serverTimestamp() }, { merge: true });
}
