import { collection, doc, onSnapshot, type QuerySnapshot, type Unsubscribe } from 'firebase/firestore';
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
  voiceId?: string | null;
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
  /** Audio V3: a voice for a language other than the main one. */
  languageVoices?: Record<string, { voiceId: string; by?: string | null }>;
  /** VS-1: the life stage (glossary ageCategory) this profile speaks for; absent on a base profile. */
  stage?: string | null;
  /** VS-1: the character's base key, shared by its stage profiles and its base profile. */
  baseKey?: string | null;
  /** CD-103: a draft for a person only the script names (no glossary entry). */
  scriptOnly?: boolean;
  /** CD-103: the known people such a draft may be (the PD checks before approving); absent when nothing suggests one. */
  mayBeSameAs?: string[];
}

const bibleCollection = (projectId: string, seriesId: string | null) =>
  seriesId ? collection(db, 'series', seriesId, 'voiceBible') : collection(db, 'projects', projectId, 'voiceBible');

export function subscribeToRc3VoiceBible(
  projectId: string,
  seriesId: string | null,
  callback: (profiles: Rc3VoiceProfile[]) => void,
  onError?: (error: Error) => void
): Unsubscribe {
  const ref = bibleCollection(projectId, seriesId);
  const next = (snapshot: QuerySnapshot) =>
    callback(
      snapshot.docs
        .map((d) => ({ ...(d.data() as Omit<Rc3VoiceProfile, 'docId'>), docId: d.id }))
        .filter((p) => p.characterKey)
        .sort((a, b) => (a.displayName || '').localeCompare(b.displayName || ''))
    );
  // Owner decision R3: a reader that only annotates clips passes `onError`, so a refused read stays quiet.
  return onError ? onSnapshot(ref, next, onError) : onSnapshot(ref, next);
}

/** Audio V3: the series pronunciation lexicon (`series/{s}/pronunciation/lexicon`, or the project's). */
export interface Rc3Lexicon {
  terms: { term: string; lang: string; alias: string | null; ipa: string | null; source?: string }[];
  version: number;
  updatedBy?: string | null;
  provider?: {
    elevenlabs?: { dictionaryId?: string; versionId?: string; syncedVersion?: number; rulesCount?: number };
  };
}

export function subscribeToRc3Lexicon(
  projectId: string,
  seriesId: string | null,
  callback: (lexicon: Rc3Lexicon | null) => void
): Unsubscribe {
  const ref = seriesId
    ? doc(db, 'series', seriesId, 'pronunciation', 'lexicon')
    : doc(db, 'projects', projectId, 'pronunciation', 'lexicon');
  return onSnapshot(ref, (snapshot) => callback(snapshot.exists() ? (snapshot.data() as Rc3Lexicon) : null));
}
