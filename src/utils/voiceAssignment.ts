import { RC3_VOICES, type Rc3VoiceGroup } from '@/lib/rc3/voices';

export interface TtsVoiceOption {
  id: string;
  name: string;
  // Optional display metadata — absent for env-overridden custom pools.
  gender?: 'male' | 'female';
  group?: Rc3VoiceGroup;
}

export type TtsVoice = string;

// The character voices of the vetted Korean list, in its order: the backend's pool (voice_assignment.py) is the same.
// Until 2026-12-31 this was ten old English premades, which ElevenLabs has retired. ELEVENLABS_VOICE_POOL still
// replaces the whole pool.
const DEFAULT_VOICE_POOL: TtsVoiceOption[] = RC3_VOICES.filter((v) => !v.narrator).map(
  ({ id, name, gender, group }) => ({ id, name, gender, group })
);

/** The old pool, by voice ID: offered to nobody, only named where a stored choice still is one. */
export const RETIRED_VOICES: Readonly<Record<string, string>> = {
  '21m00Tcm4TlvDq8ikWAM': 'Rachel',
  '29vD33N1CtxCmqQRPOHJ': 'Drew',
  '2EiwWnXFnvU5JabPnv8n': 'Clyde',
  'AZnzlk1XvdvUeBnXmlld': 'Domi',
  'CYw3kZ02Hs0563khs1Fj': 'Dave',
  'D38z5RcWu1voky8WS1ja': 'Fin',
  'EXAVITQu4vr4xnSDxMaL': 'Bella',
  'ErXwobaYiN019PkySvjV': 'Antoni',
  'MF3mGyEYCl7XYWbV9V6O': 'Elli',
  'TxGEqnHWrfWFTfGW9XjX': 'Josh',
};

function loadVoicePool(): TtsVoiceOption[] {
  const raw =
    process.env.ELEVENLABS_VOICE_POOL ??
    process.env.NEXT_PUBLIC_ELEVENLABS_VOICE_POOL;
  if (!raw) return DEFAULT_VOICE_POOL;

  try {
    const parsed = JSON.parse(raw) as unknown;
    if (
      Array.isArray(parsed) &&
      parsed.length > 0 &&
      parsed.every(
        (v) =>
          typeof v === 'object' &&
          v !== null &&
          typeof (v as TtsVoiceOption).id === 'string' &&
          typeof (v as TtsVoiceOption).name === 'string'
      )
    ) {
      return parsed as TtsVoiceOption[];
    }
  } catch {
    // Fall through to default pool on malformed JSON
  }
  return DEFAULT_VOICE_POOL;
}

/** Curated ElevenLabs voice pool, sourced from ELEVENLABS_VOICE_POOL config. */
export const TTS_VOICES: TtsVoiceOption[] = loadVoicePool();

/** The old voice's name when `voiceId` is a retired one the pool no longer offers; else null. */
export function retiredVoiceName(voiceId: string | null | undefined): string | null {
  if (!voiceId || TTS_VOICES.some((v) => v.id === voiceId)) return null;
  return RETIRED_VOICES[voiceId] ?? null;
}

/**
 * Deterministically assign a voice to a character based on their ID.
 * The same characterId always maps to the same voice.
 */
export function assignVoiceToCharacter(characterId: string): TtsVoice {
  let hash = 0;
  for (let i = 0; i < characterId.length; i++) {
    hash = (hash * 31 + characterId.charCodeAt(i)) >>> 0;
  }
  return TTS_VOICES[hash % TTS_VOICES.length].id;
}

/**
 * Build a voice assignment map from a list of characters. A character's own
 * `voiceId` (manually picked in the character card) wins; characters without
 * one fall back to the deterministic hash assignment.
 */
export function buildVoiceMap(
  characters: Array<{ id: string; name?: string; nameEn?: string; voiceId?: string }>
): Array<{ characterId: string; characterName: string; voiceId: TtsVoice }> {
  return characters.map((c) => ({
    characterId: c.id,
    characterName: c.nameEn ?? c.name ?? c.id,
    voiceId: c.voiceId || assignVoiceToCharacter(c.id),
  }));
}
