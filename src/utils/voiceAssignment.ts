export interface TtsVoiceOption {
  id: string;
  name: string;
  // Optional display metadata — absent for env-overridden custom pools.
  gender?: 'male' | 'female';
}

export type TtsVoice = string;

// Public, well-known ElevenLabs premade voice IDs — used only when
// ELEVENLABS_VOICE_POOL is not set. Real deployments should override via
// env JSON (or later, a Firestore config doc) so the pool can grow or swap
// in cloned voice IDs without a code deploy.
const DEFAULT_VOICE_POOL: TtsVoiceOption[] = [
  { id: '21m00Tcm4TlvDq8ikWAM', name: 'Rachel', gender: 'female' },
  { id: '29vD33N1CtxCmqQRPOHJ', name: 'Drew', gender: 'male' },
  { id: '2EiwWnXFnvU5JabPnv8n', name: 'Clyde', gender: 'male' },
  { id: 'AZnzlk1XvdvUeBnXmlld', name: 'Domi', gender: 'female' },
  { id: 'CYw3kZ02Hs0563khs1Fj', name: 'Dave', gender: 'male' },
  { id: 'D38z5RcWu1voky8WS1ja', name: 'Fin', gender: 'male' },
  { id: 'EXAVITQu4vr4xnSDxMaL', name: 'Bella', gender: 'female' },
  { id: 'ErXwobaYiN019PkySvjV', name: 'Antoni', gender: 'male' },
  { id: 'MF3mGyEYCl7XYWbV9V6O', name: 'Elli', gender: 'female' },
  { id: 'TxGEqnHWrfWFTfGW9XjX', name: 'Josh', gender: 'male' },
];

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
