import { collection, onSnapshot, type Unsubscribe } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * Audio V1 (intent rc3-voices-have-no-identity): the Series Voice Bible, read only here.
 * `series/{s}/voiceBible/{sha1(characterKey)}` in a series, else `projects/{p}/voiceBible/...`.
 * Writes go through the backend (`src/lib/rc3/rc3VoiceBible.ts`).
 */
export interface Rc3VoiceReference {
  assetKey?: string | null;
  url?: string | null;
  lang?: string | null;
  delivery?: string | null;
  text?: string | null;
  approvedBy?: string | null;
}

export interface Rc3VoiceHistoryEntry {
  version: number;
  voiceId: string;
  model?: string | null;
  origin?: string | null;
  change?: string | null;
  by?: string | null;
  at?: string | null;
}

export interface Rc3VoicePreview {
  generatedVoiceId: string;
  url: string;
  durationSec?: number | null;
  language?: string | null;
}

export interface Rc3VoiceProfile {
  docId: string;
  characterKey: string;
  displayName: string;
  masterId?: string | null;
  names?: string[];
  variantIds?: string[];
  role?: string | null;
  status: 'draft' | 'approved' | string;
  version: number;
  voice?: { providerVoiceId?: string; origin?: string; model?: string; expressiveness?: string } | null;
  source?: string | null;
  traits?: Record<string, string>;
  languages?: { primary?: string; secondary?: string[] } | null;
  references?: Rc3VoiceReference[];
  history?: Rc3VoiceHistoryEntry[];
  designPreviews?: Rc3VoicePreview[];
  design?: { text?: string | null } | null;
  approvedBy?: string | null;
  approvedVersion?: number | null;
}

const bibleCollection = (projectId: string, seriesId: string | null) =>
  seriesId ? collection(db, 'series', seriesId, 'voiceBible') : collection(db, 'projects', projectId, 'voiceBible');

export function subscribeToRc3VoiceBible(
  projectId: string,
  seriesId: string | null,
  callback: (profiles: Rc3VoiceProfile[]) => void
): Unsubscribe {
  return onSnapshot(bibleCollection(projectId, seriesId), (snapshot) => {
    callback(
      snapshot.docs
        .map((d) => ({ ...(d.data() as Omit<Rc3VoiceProfile, 'docId'>), docId: d.id }))
        .filter((p) => p.characterKey)
        .sort((a, b) => (a.displayName || '').localeCompare(b.displayName || ''))
    );
  });
}
