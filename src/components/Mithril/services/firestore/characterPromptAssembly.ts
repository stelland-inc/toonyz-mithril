import type {
  EpisodeOverrideDocument,
  MasterCharacterDocument,
} from './types';

export type CharacterPromptEmotionLabels =
  | string[]
  | Record<string, string | number | boolean | null | undefined>;

export interface ReferencedCharacterPromptAssembly {
  characterId: string;
  characterName: string;
  prompt: string;
}

interface AssembleReferencedCharacterPromptsInput {
  prompt: string;
  masters: MasterCharacterDocument[];
  overrides: EpisodeOverrideDocument[];
  emotionLabels?: CharacterPromptEmotionLabels;
}

/**
 * Build the read-only visual prompt fragment for one character.
 *
 * The assembly is intentionally pure and never writes back to master data.
 */
export function assembleCharacterPrompt(
  master: MasterCharacterDocument,
  override: EpisodeOverrideDocument | null | undefined,
  emotionLabels: CharacterPromptEmotionLabels = []
): string {
  const sections = [
    buildLine('Character', [master.id, master.name].filter(Boolean).join(' / ')),
    buildLine('Role', master.role),
    buildLine('Summary', master.summary),
    buildList('Fixed master appearance', master.fixedAttributes?.map(formatMasterAttribute) ?? []),
    buildList('Episode deltas', override?.attributes?.map(formatEpisodeAttribute) ?? []),
    buildList('Emotion/action labels', normalizeEmotionLabels(emotionLabels)),
  ].filter(Boolean);

  return sections.join('\n');
}

export function assembleReferencedCharacterPrompts({
  prompt,
  masters,
  overrides,
  emotionLabels = [],
}: AssembleReferencedCharacterPromptsInput): ReferencedCharacterPromptAssembly[] {
  const normalizedPrompt = normalizeForMatch(prompt);
  const overridesByCharacterId = new Map(overrides.map((override) => [override.characterId, override]));

  return masters
    .filter((master) => characterMatchesPrompt(master, normalizedPrompt))
    .map((master) => ({
      characterId: master.id,
      characterName: master.name,
      prompt: assembleCharacterPrompt(master, overridesByCharacterId.get(master.id), emotionLabels),
    }));
}

export function appendCharacterPromptContext(
  basePrompt: string,
  assemblies: ReferencedCharacterPromptAssembly[]
): string {
  if (assemblies.length === 0) {
    return basePrompt;
  }

  const block = assemblies
    .map((assembly) => `[${assembly.characterId}] ${assembly.prompt}`)
    .join('\n\n');

  return `${basePrompt.trim()}\n\nCharacter continuity:\n${block}`.trim();
}

function characterMatchesPrompt(master: MasterCharacterDocument, normalizedPrompt: string): boolean {
  const candidates = [master.id, master.name, ...(master.aliases ?? [])]
    .map(normalizeForMatch)
    .filter(Boolean);

  return candidates.some((candidate) => containsNormalizedPhrase(normalizedPrompt, candidate));
}

function buildLine(label: string, value: string | null | undefined): string {
  const trimmed = value?.trim();
  return trimmed ? `${label}: ${trimmed}` : '';
}

function buildList(label: string, values: string[]): string {
  const cleaned = values.map((value) => value.trim()).filter(Boolean);
  if (cleaned.length === 0) {
    return '';
  }

  return `${label}:\n${cleaned.map((value) => `- ${value}`).join('\n')}`;
}

function formatMasterAttribute(attribute: MasterCharacterDocument['fixedAttributes'][number]): string {
  return [
    joinLabel(attribute.category, attribute.attributeName),
    attribute.value,
  ].filter(Boolean).join(': ');
}

function formatEpisodeAttribute(attribute: EpisodeOverrideDocument['attributes'][number]): string {
  return [
    joinLabel(attribute.category, attribute.attributeName),
    attribute.value,
  ].filter(Boolean).join(': ');
}

function joinLabel(category: string, attributeName: string): string {
  if (!category) {
    return attributeName;
  }
  if (!attributeName || attributeName === category) {
    return category;
  }
  return `${category} / ${attributeName}`;
}

function normalizeEmotionLabels(labels: CharacterPromptEmotionLabels): string[] {
  if (Array.isArray(labels)) {
    return labels.filter((label) => typeof label === 'string' && label.trim());
  }

  return Object.entries(labels)
    .filter(([, value]) => value !== undefined && value !== null && value !== '')
    .map(([key, value]) => `${key}: ${String(value)}`);
}

function normalizeForMatch(value: string): string {
  return value
    .toLowerCase()
    .replace(/[_-]+/g, ' ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function containsNormalizedPhrase(normalizedText: string, normalizedPhrase: string): boolean {
  return ` ${normalizedText} `.includes(` ${normalizedPhrase} `);
}
