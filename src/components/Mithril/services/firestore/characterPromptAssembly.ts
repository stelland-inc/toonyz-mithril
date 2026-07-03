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
  referenceImageUrls: string[];
}

interface AssembleReferencedCharacterPromptsInput {
  prompt: string;
  masters: MasterCharacterDocument[];
  overrides: EpisodeOverrideDocument[];
  emotionLabels?: CharacterPromptEmotionLabels;
}

interface CollectReferencedCharacterImageUrlsInput {
  prompt: string;
  masters: MasterCharacterDocument[];
  maxPerCharacter?: number;
  maxTotal?: number;
}

interface CollectSuccessfulCharacterFrameRefsInput<TFrame> {
  prompt: string;
  masters: MasterCharacterDocument[];
  frames: TFrame[];
  getPrompt: (frame: TFrame) => string;
  getImageUrl: (frame: TFrame) => string | null | undefined;
  maxPerCharacter?: number;
  maxTotal?: number;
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
  const overridesByCharacterId = new Map(overrides.map((override) => [override.characterId, override]));

  return findReferencedMasterCharacters(prompt, masters)
    .map((master) => ({
      characterId: master.id,
      characterName: master.name,
      prompt: assembleCharacterPrompt(master, overridesByCharacterId.get(master.id), emotionLabels),
      referenceImageUrls: getMasterReferenceImageUrls(master),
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

export function findReferencedMasterCharacters(
  prompt: string,
  masters: MasterCharacterDocument[]
): MasterCharacterDocument[] {
  const normalizedPrompt = normalizeForMatch(prompt);
  return masters.filter((master) => characterMatchesPrompt(master, normalizedPrompt));
}

export function collectReferencedCharacterImageUrls({
  prompt,
  masters,
  maxPerCharacter = 2,
  maxTotal = 4,
}: CollectReferencedCharacterImageUrlsInput): string[] {
  const urls = findReferencedMasterCharacters(prompt, masters)
    .flatMap((master) => getMasterReferenceImageUrls(master).slice(0, maxPerCharacter));

  return uniqueStrings(urls).slice(0, maxTotal);
}

export function collectSuccessfulCharacterFrameRefs<TFrame>({
  prompt,
  masters,
  frames,
  getPrompt,
  getImageUrl,
  maxPerCharacter = 2,
  maxTotal = 4,
}: CollectSuccessfulCharacterFrameRefsInput<TFrame>): string[] {
  const referencedMasters = findReferencedMasterCharacters(prompt, masters);
  if (referencedMasters.length === 0) {
    return [];
  }

  const urls: string[] = [];
  for (const master of referencedMasters) {
    const masterUrls = frames
      .filter((frame) => {
        const imageUrl = getImageUrl(frame);
        return Boolean(imageUrl) && characterMatchesPrompt(master, normalizeForMatch(getPrompt(frame)));
      })
      .map((frame) => getImageUrl(frame))
      .filter((url): url is string => Boolean(url))
      .slice(-maxPerCharacter)
      .reverse();

    urls.push(...masterUrls);
  }

  return uniqueStrings(urls).slice(0, maxTotal);
}

function characterMatchesPrompt(master: MasterCharacterDocument, normalizedPrompt: string): boolean {
  const candidates = [
    master.id,
    master.name,
    ...(master.aliases ?? []),
    ...(master.canonicalIds ?? []),
  ]
    .map(normalizeForMatch)
    .filter(Boolean);

  return candidates.some((candidate) => containsNormalizedPhrase(normalizedPrompt, candidate));
}

/**
 * Build just the fixed-appearance seed text for a master character — no role,
 * summary, or emotion labels — suitable as a starting point for a visual
 * design-sheet prompt (e.g. in PropDesigner), so generated art stays grounded
 * in the same canonical description used for prompt continuity elsewhere.
 */
export function buildMasterAppearanceSeed(master: MasterCharacterDocument): string {
  const attributes = (master.fixedAttributes ?? []).map(formatMasterAttribute).filter(Boolean);
  return attributes.join('; ');
}

function getMasterReferenceImageUrls(master: MasterCharacterDocument): string[] {
  const promptAssemblyUrls = (master.promptAssemblies ?? [])
    .map((assembly) => assembly.referenceImagePath)
    .filter((url): url is string => Boolean(url?.trim()))
    .reverse();

  return uniqueStrings([
    master.referenceImagePath ?? '',
    ...promptAssemblyUrls,
  ]);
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

function uniqueStrings(values: string[]): string[] {
  return Array.from(new Set(values.map((value) => value.trim()).filter(Boolean)));
}
