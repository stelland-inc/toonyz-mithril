import { collection, doc, onSnapshot, serverTimestamp, setDoc, type Unsubscribe } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * Batch 8/11 (intent rc3-episodes-forget-the-episode-before): the series voice cast.
 * `series/{s}/rc3VoiceCast/{sha1(identity)}` when the project is in a series, else
 * `projects/{p}/rc3VoiceCast/...`. The backend casts an identity on first use (an atomic create);
 * the PD's pick overwrites the doc, and the backend then reads it for every later clip.
 */
export interface Rc3CastVoice {
  key: string;
  identity: string;
  voiceId: string;
  gender?: string | null;
  overriddenBy?: string | null;
}

const castCollection = (projectId: string, seriesId: string | null) =>
  seriesId ? collection(db, 'series', seriesId, 'rc3VoiceCast') : collection(db, 'projects', projectId, 'rc3VoiceCast');

/** The doc id the backend uses: the SHA-1 hex of the identity (UTF-8). */
export async function rc3CastKey(identity: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(identity));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

export function subscribeToRc3VoiceCast(
  projectId: string,
  seriesId: string | null,
  callback: (cast: Rc3CastVoice[]) => void
): Unsubscribe {
  return onSnapshot(castCollection(projectId, seriesId), (snapshot) => {
    callback(
      snapshot.docs
        .map((d) => ({ key: d.id, ...(d.data() as Omit<Rc3CastVoice, 'key'>) }))
        .filter((c) => c.identity && c.voiceId)
        .sort((a, b) => a.identity.localeCompare(b.identity))
    );
  });
}

export async function setRc3CastVoice(
  projectId: string,
  seriesId: string | null,
  identity: string,
  voiceId: string,
  by: string
): Promise<void> {
  await setDoc(
    doc(castCollection(projectId, seriesId), await rc3CastKey(identity)),
    { identity, voiceId, projectId, overriddenBy: by, overriddenAt: serverTimestamp() },
    { merge: true }
  );
}
