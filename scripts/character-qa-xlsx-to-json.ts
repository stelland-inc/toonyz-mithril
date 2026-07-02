/**
 * Convert an episode-level character QA workbook into review proposals.
 *
 * The output intentionally mirrors the character_labeling job's review payload:
 * extractedCharacters + proposedUpserts. It does not write to Firestore and does
 * not auto-merge into the master. If --master-json is provided, exact name/alias
 * matches are marked changed/unchanged; otherwise rows are proposed as new.
 *
 * Usage:
 *   npx tsx scripts/character-qa-xlsx-to-json.ts \
 *     --input "C:\path\이번생_1화_캐릭터QA.xlsx" \
 *     --series-id "this-life" \
 *     --project-id "episode-001" \
 *     --episode-label "1화" \
 *     --master-json outputs/character-master.this-life.json \
 *     --out outputs/character-qa.this-life.ep001.review.json
 */

import fs from 'node:fs';
import path from 'node:path';
import * as XLSX from 'xlsx';
import type {
  EpisodeOverrideAttribute,
  MasterCharacterAttribute,
  MasterCharacterDocument,
  MasterCharacterItem,
  MasterCharacterRelationship,
} from '../src/components/Mithril/services/firestore/types';
import type {
  CharacterLabelingExtractedCharacter,
  CharacterLabelingMatchStatus,
  CharacterLabelingProposal,
} from '../src/components/Mithril/services/firestore/jobQueue';

type WorkbookRow = Record<string, unknown>;

interface CliArgs {
  input: string;
  out: string;
  seriesId?: string;
  projectId?: string;
  episodeLabel?: string;
  masterJson?: string;
}

interface CharacterQaReviewDataset {
  schemaVersion: 1;
  source: {
    inputFile: string;
    sheetNames: string[];
    generatedAt: string;
  };
  seriesId?: string;
  projectId?: string;
  episodeLabel?: string;
  extractedCharacters: CharacterLabelingExtractedCharacter[];
  proposedUpserts: CharacterLabelingProposal[];
  qaHistory: WorkbookRow[];
  warnings: string[];
}

interface CharacterGroup {
  name: string;
  summary?: WorkbookRow;
  attributes: WorkbookRow[];
  items: WorkbookRow[];
  relationships: WorkbookRow[];
}

interface IdentityMatch {
  status: CharacterLabelingMatchStatus;
  confidenceScore: number;
  needsConfirmation: boolean;
  reason: string;
  matchedCharacter: MasterCharacterDocument | null;
  candidates: Array<{
    character_id: string;
    name: string;
    matched_on: string;
    score: number;
    reason: string;
  }>;
}

const SHEETS = {
  summary: '캐릭터 요약',
  attributes: '속성 상세',
  items: '아이템',
  relationships: '인물 관계',
  qaHistory: 'QA 검증 이력',
} as const;

const EMPTY_TEXT = new Set(['', '-', '없음', 'null', 'NULL', 'undefined']);

function parseArgs(argv: string[]): CliArgs {
  const args: Record<string, string | undefined> = {};

  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (!token.startsWith('--')) {
      continue;
    }

    const key = token.slice(2);
    const next = argv[index + 1];
    if (!next || next.startsWith('--')) {
      args[key] = 'true';
      continue;
    }

    args[key] = next;
    index += 1;
  }

  const input = args.input;
  if (!input) {
    throw new Error('Missing required --input <xlsx path>');
  }

  return {
    input,
    out: args.out ?? defaultOutputPath(input, args['project-id']),
    seriesId: args['series-id'],
    projectId: args['project-id'],
    episodeLabel: args['episode-label'],
    masterJson: args['master-json'],
  };
}

function defaultOutputPath(input: string, projectId?: string): string {
  const baseName = path.basename(input, path.extname(input));
  const suffix = projectId ? `.${projectId}` : '';
  return path.join('outputs', `${baseName}${suffix}.review.json`);
}

function readRows(workbook: XLSX.WorkBook, sheetName: string): WorkbookRow[] {
  const sheet = workbook.Sheets[sheetName];
  if (!sheet) {
    return [];
  }

  return XLSX.utils.sheet_to_json<WorkbookRow>(sheet, {
    defval: null,
    raw: false,
  });
}

function text(value: unknown): string | null {
  if (value === null || value === undefined) {
    return null;
  }

  const normalized = String(value).trim();
  return EMPTY_TEXT.has(normalized) ? null : normalized;
}

function optionalText(row: WorkbookRow | undefined, key: string): string | null {
  return row ? text(row[key]) : null;
}

function aliasesFromCell(value: unknown): string[] {
  const normalized = text(value);
  if (!normalized) {
    return [];
  }

  return normalized
    .split(/[,;、]/)
    .map((alias) => alias.trim())
    .filter(Boolean);
}

function normalizeIdentity(value: string): string {
  return value.toLocaleLowerCase('ko-KR').trim();
}

function identityKey(value: string): string {
  return normalizeIdentity(value).replace(/[^0-9a-z가-힣]+/gi, '');
}

function roleToEnum(role: string | null): string {
  const normalized = role ?? '';
  if (normalized.includes('주인공')) return 'protagonist';
  if (normalized.includes('악') || normalized.includes('빌런') || normalized.includes('적대')) return 'antagonist';
  if (normalized.includes('조력') || normalized.includes('황제') || normalized.includes('스승')) return 'supporting';
  return 'minor';
}

function proposeCharacterId(name: string): string {
  const normalized = name.trim().replace(/[^0-9A-Za-z가-힣]+/g, '_').replace(/^_+|_+$/g, '');
  return `C_${(normalized || 'UNKNOWN').toUpperCase()}`;
}

function loadMasterCharacters(masterJsonPath?: string): MasterCharacterDocument[] {
  if (!masterJsonPath) {
    return [];
  }

  const raw = JSON.parse(fs.readFileSync(masterJsonPath, 'utf8'));
  if (Array.isArray(raw)) {
    return raw as MasterCharacterDocument[];
  }
  if (Array.isArray(raw.characters)) {
    return raw.characters as MasterCharacterDocument[];
  }
  throw new Error(`Unsupported --master-json shape: ${masterJsonPath}`);
}

function buildGroups(workbook: XLSX.WorkBook, warnings: string[]): CharacterGroup[] {
  if (!workbook.SheetNames.includes(SHEETS.summary)) {
    throw new Error(`Workbook is missing required sheet: ${SHEETS.summary}`);
  }

  const groups = new Map<string, CharacterGroup>();
  const getGroup = (name: string): CharacterGroup => {
    const existing = groups.get(name);
    if (existing) {
      return existing;
    }

    const created: CharacterGroup = {
      name,
      attributes: [],
      items: [],
      relationships: [],
    };
    groups.set(name, created);
    return created;
  };

  for (const row of readRows(workbook, SHEETS.summary)) {
    const name = optionalText(row, '캐릭터명');
    if (!name) {
      warnings.push(`Skipped ${SHEETS.summary} row without 캐릭터명`);
      continue;
    }
    getGroup(name).summary = row;
  }

  for (const row of readRows(workbook, SHEETS.attributes)) {
    const name = optionalText(row, '캐릭터명');
    if (!name) {
      warnings.push(`Skipped ${SHEETS.attributes} row without 캐릭터명`);
      continue;
    }
    getGroup(name).attributes.push(row);
  }

  for (const row of readRows(workbook, SHEETS.items)) {
    const name = optionalText(row, '캐릭터명');
    if (!name) {
      warnings.push(`Skipped ${SHEETS.items} row without 캐릭터명`);
      continue;
    }
    getGroup(name).items.push(row);
  }

  for (const row of readRows(workbook, SHEETS.relationships)) {
    const name = optionalText(row, '캐릭터') ?? optionalText(row, '캐릭터명');
    if (!name) {
      warnings.push(`Skipped ${SHEETS.relationships} row without 캐릭터`);
      continue;
    }
    getGroup(name).relationships.push(row);
  }

  return [...groups.values()];
}

function buildExtractedCharacter(group: CharacterGroup): CharacterLabelingExtractedCharacter {
  const role = optionalText(group.summary, '역할');
  const attributes = group.attributes;
  const appearance = valuesFor(attributes, ['외모', '신체', '머리', '눈']);
  const clothing = valuesFor(attributes, ['의상', '복장', '옷']);
  const personality = valuesFor(attributes, ['성격', '가치관']);
  const age = firstValueFor(attributes, ['나이', '연령', '나이대']);
  const gender = firstValueFor(attributes, ['성별', '젠더']);
  const traits = valuesFor(attributes, ['외모', '능력', '특징']);

  return {
    name: group.name,
    role: roleToEnum(role),
    is_protagonist: role?.includes('주인공') ?? false,
    age,
    gender,
    traits,
    appearance,
    clothing,
    personality,
    background_story: optionalText(group.summary, '요약') ?? '',
  };
}

function valuesFor(rows: WorkbookRow[], keywords: string[]): string {
  return rows
    .filter((row) => rowMatches(row, keywords))
    .map((row) => {
      const label = optionalText(row, '속성명') ?? optionalText(row, '카테고리') ?? '속성';
      const value = optionalText(row, '값');
      return value ? `${label}: ${value}` : '';
    })
    .filter(Boolean)
    .join('; ');
}

function firstValueFor(rows: WorkbookRow[], keywords: string[]): string {
  const row = rows.find((candidate) => rowMatches(candidate, keywords));
  return optionalText(row, '값') ?? '';
}

function rowMatches(row: WorkbookRow, keywords: string[]): boolean {
  const haystack = [
    optionalText(row, '카테고리'),
    optionalText(row, '속성명'),
  ].filter(Boolean).join(' ');

  return keywords.some((keyword) => haystack.includes(keyword));
}

function buildMasterAttributes(group: CharacterGroup): MasterCharacterAttribute[] {
  return group.attributes.map((row) => ({
    category: optionalText(row, '카테고리') ?? 'episode_attribute',
    attributeName: optionalText(row, '속성명') ?? optionalText(row, '카테고리') ?? 'attribute',
    value: optionalText(row, '값') ?? '',
    evidenceStatus: optionalText(row, '근거 상태') ?? 'qa_sheet',
    quote: optionalText(row, '원문 인용'),
    location: optionalText(row, '위치'),
    creativeSupplement: optionalText(row, '창작 보완'),
    creativeRationale: optionalText(row, '창작 근거'),
    registeredBatch: null,
    status: null,
  })).filter((attribute) => attribute.value);
}

function buildEpisodeAttributes(group: CharacterGroup, episodeLabel: string): EpisodeOverrideAttribute[] {
  return group.attributes.map((row) => ({
    episodeLabel,
    batch: optionalText(row, '배치') ?? 'qa_sheet',
    category: optionalText(row, '카테고리') ?? 'episode_attribute',
    attributeName: optionalText(row, '속성명') ?? optionalText(row, '카테고리') ?? 'attribute',
    value: optionalText(row, '값') ?? '',
    evidenceStatus: optionalText(row, '근거 상태') ?? 'qa_sheet',
    quote: optionalText(row, '원문 인용'),
    creativeSupplement: optionalText(row, '창작 보완'),
    creativeRationale: optionalText(row, '창작 근거'),
  })).filter((attribute) => attribute.value);
}

function buildItems(group: CharacterGroup): MasterCharacterItem[] {
  return group.items.map((row) => ({
    itemName: optionalText(row, '아이템명') ?? '',
    category: optionalText(row, '분류') ?? 'item',
    description: optionalText(row, '설명') ?? '',
    evidenceStatus: optionalText(row, '근거 상태') ?? 'qa_sheet',
    quote: optionalText(row, '원문 인용'),
    location: optionalText(row, '위치'),
    creativeSupplement: optionalText(row, '창작 보완'),
    registeredBatch: null,
  })).filter((item) => item.itemName);
}

function buildRelationships(group: CharacterGroup): MasterCharacterRelationship[] {
  return group.relationships.map((row) => ({
    targetName: optionalText(row, '관계 대상') ?? '',
    targetCharacterId: null,
    relationshipType: optionalText(row, '관계 유형') ?? '',
    description: optionalText(row, '설명') ?? '',
    evidenceStatus: optionalText(row, '근거 상태') ?? 'qa_sheet',
    quote: optionalText(row, '원문 인용'),
    location: optionalText(row, '위치'),
    creativeSupplement: optionalText(row, '창작 보완'),
    registeredBatch: null,
  })).filter((relationship) => relationship.targetName);
}

function resolveIdentity(
  group: CharacterGroup,
  extracted: CharacterLabelingExtractedCharacter,
  masterCharacters: MasterCharacterDocument[]
): IdentityMatch {
  const nameKey = identityKey(group.name);
  const candidates = masterCharacters
    .map((character) => scoreMasterCandidate(nameKey, character))
    .filter((candidate): candidate is NonNullable<typeof candidate> => Boolean(candidate))
    .sort((a, b) => b.score - a.score);

  if (candidates.length === 0) {
    return {
      status: 'new',
      confidenceScore: 0,
      needsConfirmation: false,
      reason: masterCharacters.length > 0 ? 'no_master_match' : 'no_master_json',
      matchedCharacter: null,
      candidates: [],
    };
  }

  const top = candidates[0];
  const tied = candidates.filter((candidate) => top.score - candidate.score <= 0.02);
  if (tied.length > 1 || top.score < 0.9) {
    return {
      status: 'ambiguous',
      confidenceScore: top.score,
      needsConfirmation: true,
      reason: tied.length > 1 ? 'multiple_close_matches' : top.reason,
      matchedCharacter: null,
      candidates,
    };
  }

  const changed = hasChanges(top.character, extracted);
  return {
    status: changed ? 'changed' : 'unchanged',
    confidenceScore: top.score,
    needsConfirmation: false,
    reason: top.reason,
    matchedCharacter: top.character,
    candidates,
  };
}

function scoreMasterCandidate(nameKey: string, character: MasterCharacterDocument) {
  const names = [character.name, ...(character.aliases ?? [])].filter(Boolean);
  let best: { matchedOn: string; score: number; reason: string } | null = null;

  for (const candidate of names) {
    const candidateKey = identityKey(candidate);
    if (!candidateKey) {
      continue;
    }

    let score = 0;
    let reason = 'similarity_match';
    if (candidateKey === nameKey) {
      score = candidate === character.name ? 1 : 0.98;
      reason = candidate === character.name ? 'exact_name_match' : 'exact_alias_match';
    } else if (candidateKey.includes(nameKey) || nameKey.includes(candidateKey)) {
      score = 0.84;
      reason = 'partial_match';
    }

    if (!best || score > best.score) {
      best = { matchedOn: candidate, score, reason };
    }
  }

  if (!best || best.score <= 0) {
    return null;
  }

  return {
    character,
    character_id: character.id,
    name: character.name,
    matched_on: best.matchedOn,
    score: best.score,
    reason: best.reason,
  };
}

function hasChanges(
  master: MasterCharacterDocument,
  extracted: CharacterLabelingExtractedCharacter
): boolean {
  const masterText = [
    master.role,
    master.summary,
    ...(master.fixedAttributes ?? []).map((attribute) => attribute.value),
  ].join('\n');

  return [
    extracted.role,
    extracted.traits,
    extracted.appearance,
    extracted.personality,
    extracted.background_story,
  ].some((value) => value && !masterText.includes(value));
}

function buildProposal(
  group: CharacterGroup,
  extracted: CharacterLabelingExtractedCharacter,
  identity: IdentityMatch,
  args: CliArgs
): CharacterLabelingProposal {
  const matchedId = identity.matchedCharacter?.id ?? null;
  const characterId = matchedId ?? proposeCharacterId(group.name);
  const aliases = aliasesFromCell(group.summary?.['별칭']);
  const episodeLabel = args.episodeLabel ?? optionalText(group.summary, '첫 등장') ?? '';
  const fixedAttributes = buildMasterAttributes(group);

  return {
    character_name: group.name,
    proposed_character_id: characterId,
    match_status: identity.status,
    confidence_score: identity.confidenceScore,
    needs_confirmation: identity.needsConfirmation,
    matched_character_id: matchedId,
    match_reason: identity.reason,
    candidates: identity.candidates,
    master_patch: {
      id: characterId,
      series_id: args.seriesId,
      name: identity.matchedCharacter?.name ?? group.name,
      aliases: identity.matchedCharacter?.aliases ?? aliases,
      role: extracted.role,
      summary: extracted.background_story ?? optionalText(group.summary, '요약') ?? '',
      fixed_attributes: fixedAttributes,
      items: buildItems(group),
      relationships: buildRelationships(group),
    },
    episode_override_patch: {
      project_id: args.projectId,
      character_id: characterId,
      character_name: identity.matchedCharacter?.name ?? group.name,
      episode_label: episodeLabel,
      attributes: buildEpisodeAttributes(group, episodeLabel),
    },
    evidence: 'Imported from episode character QA workbook; requires human review before master import.',
  };
}

function buildDataset(workbook: XLSX.WorkBook, args: CliArgs): CharacterQaReviewDataset {
  const warnings: string[] = [];
  const groups = buildGroups(workbook, warnings);
  const masterCharacters = loadMasterCharacters(args.masterJson);

  const extractedCharacters: CharacterLabelingExtractedCharacter[] = [];
  const proposedUpserts: CharacterLabelingProposal[] = [];

  for (const group of groups) {
    const extracted = buildExtractedCharacter(group);
    const identity = resolveIdentity(group, extracted, masterCharacters);
    extractedCharacters.push(extracted);
    proposedUpserts.push(buildProposal(group, extracted, identity, args));
  }

  return {
    schemaVersion: 1,
    source: {
      inputFile: path.resolve(args.input),
      sheetNames: workbook.SheetNames,
      generatedAt: new Date().toISOString(),
    },
    seriesId: args.seriesId,
    projectId: args.projectId,
    episodeLabel: args.episodeLabel,
    extractedCharacters,
    proposedUpserts,
    qaHistory: readRows(workbook, SHEETS.qaHistory),
    warnings,
  };
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  const workbook = XLSX.readFile(args.input, { cellDates: false });
  const dataset = buildDataset(workbook, args);
  const outputPath = path.resolve(args.out);

  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  fs.writeFileSync(outputPath, `${JSON.stringify(dataset, null, 2)}\n`, 'utf8');

  const counts = dataset.proposedUpserts.reduce<Record<string, number>>((acc, proposal) => {
    acc[proposal.match_status] = (acc[proposal.match_status] ?? 0) + 1;
    return acc;
  }, {});

  console.log(`Wrote ${dataset.extractedCharacters.length} QA extracted characters to ${outputPath}`);
  console.log(`Proposal statuses: ${JSON.stringify(counts)}`);
  if (dataset.warnings.length > 0) {
    console.warn(`Warnings: ${dataset.warnings.length}`);
  }
}

main();
