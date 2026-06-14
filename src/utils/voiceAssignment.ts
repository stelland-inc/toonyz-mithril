export const OPENAI_VOICES = [
  'alloy',
  'echo',
  'fable',
  'onyx',
  'nova',
  'shimmer',
] as const;

export type OpenAIVoice = (typeof OPENAI_VOICES)[number];

/**
 * Deterministically assign a voice to a character based on their ID.
 * The same characterId always maps to the same voice.
 */
export function assignVoiceToCharacter(characterId: string): OpenAIVoice {
  let hash = 0;
  for (let i = 0; i < characterId.length; i++) {
    hash = (hash * 31 + characterId.charCodeAt(i)) >>> 0;
  }
  return OPENAI_VOICES[hash % OPENAI_VOICES.length];
}

/**
 * Build a voice assignment map from a list of characters.
 */
export function buildVoiceMap(
  characters: Array<{ id: string; name?: string; nameEn?: string }>
): Array<{ characterId: string; characterName: string; voiceId: OpenAIVoice }> {
  return characters.map((c) => ({
    characterId: c.id,
    characterName: c.nameEn ?? c.name ?? c.id,
    voiceId: assignVoiceToCharacter(c.id),
  }));
}
