/**
 * Convert the user-authored character master workbook into the normalized
 * CharacterMasterImportDataset JSON accepted by importMasterDataset().
 *
 * Usage:
 *   npx tsx scripts/character-master-xlsx-to-json.ts \
 *     --input "C:\path\character_master_db.xlsx" \
 *     --series-id "this-life" \
 *     --series-name "이번 생은 제대로 키워 드리겠습니다, 폐하!" \
 *     --ip-code "THIS_LIFE" \
 *     --project-id "episode-001" \
 *     --out outputs/character-master.this-life.json
 */

import fs from 'node:fs';
import path from 'node:path';
import * as XLSX from 'xlsx';
import type {
  CharacterMasterImportDataset,
  EpisodeOverrideAttribute,
  EpisodeOverrideDocument,
  MasterCharacterAttribute,
  MasterCharacterDocument,
  MasterCharacterItem,
  MasterCharacterPromptAssembly,
  MasterCharacterRelationship,
} from '../src/components/Mithril/services/firestore/types';

type WorkbookRow = Record<string, unknown>;

interface CliArgs {
  input: string;
  out: string;
  projectId?: string;
  seriesId?: string;
  seriesName?: string;
  ipCode?: string;
}

const REQUIRED_SHEETS = [
  '캐릭터 마스터',
  '속성_고정',
  '속성_화별변동',
  '아이템',
  '인물관계',
  '프롬프트조립',
] as const;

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
    out: args.out ?? defaultOutputPath(input, args['series-id']),
    projectId: args['project-id'],
    seriesId: args['series-id'],
    seriesName: args['series-name'],
    ipCode: args['ip-code'],
  };
}

function defaultOutputPath(input: string, seriesId?: string): string {
  const baseName = path.basename(input, path.extname(input));
  const suffix = seriesId ? `.${seriesId}` : '';
  return path.join('outputs', `${baseName}${suffix}.json`);
}

function readRows(workbook: XLSX.WorkBook, sheetName: string): WorkbookRow[] {
  const sheet = workbook.Sheets[sheetName];
  if (!sheet) {
    throw new Error(`Missing required sheet: ${sheetName}`);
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

function requiredText(row: WorkbookRow, key: string, context: string): string {
  const value = text(row[key]);
  if (!value) {
    throw new Error(`Missing "${key}" in ${context}`);
  }

  return value;
}

function optionalText(row: WorkbookRow, key: string): string | null {
  return text(row[key]);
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

function nameCandidates(character: Pick<MasterCharacterDocument, 'name' | 'aliases'>): string[] {
  const candidates = new Set<string>([character.name, ...character.aliases]);
  const shortName = character.name.split(/\s+/)[0]?.trim();

  if (shortName && shortName !== character.name) {
    candidates.add(shortName);
  }

  return [...candidates];
}

function buildCharacterShell(row: WorkbookRow): MasterCharacterDocument {
  const id = requiredText(row, '고유ID', '캐릭터 마스터');

  return {
    id,
    name: requiredText(row, '캐릭터명', `캐릭터 마스터 ${id}`),
    aliases: aliasesFromCell(row['별칭']),
    role: requiredText(row, '역할', `캐릭터 마스터 ${id}`),
    firstAppearance: requiredText(row, '첫 등장', `캐릭터 마스터 ${id}`),
    summary: requiredText(row, '요약', `캐릭터 마스터 ${id}`),
    latestBatch: optionalText(row, '최근 갱신 배치'),
    referenceImagePath: optionalText(row, '레퍼런스 이미지 경로'),
    fixedAttributes: [],
    items: [],
    relationships: [],
    promptAssemblies: [],
  };
}

function buildFixedAttribute(row: WorkbookRow): MasterCharacterAttribute {
  return {
    category: requiredText(row, '카테고리', '속성_고정'),
    attributeName: requiredText(row, '속성명', '속성_고정'),
    value: requiredText(row, '값', '속성_고정'),
    evidenceStatus: requiredText(row, '근거상태', '속성_고정'),
    quote: optionalText(row, '원문인용'),
    location: optionalText(row, '위치'),
    creativeSupplement: optionalText(row, '창작보완'),
    creativeRationale: optionalText(row, '창작근거'),
    registeredBatch: optionalText(row, '등록배치'),
    status: optionalText(row, '상태'),
  };
}

function buildItem(row: WorkbookRow): MasterCharacterItem {
  return {
    itemName: requiredText(row, '아이템명', '아이템'),
    category: requiredText(row, '분류', '아이템'),
    description: requiredText(row, '설명', '아이템'),
    evidenceStatus: requiredText(row, '근거상태', '아이템'),
    quote: optionalText(row, '원문인용'),
    location: optionalText(row, '위치'),
    creativeSupplement: optionalText(row, '창작보완'),
    registeredBatch: optionalText(row, '등록배치'),
  };
}

function buildRelationship(
  row: WorkbookRow,
  nameToId: Map<string, string>
): MasterCharacterRelationship {
  const targetName = requiredText(row, '관계대상', '인물관계');

  return {
    targetName,
    targetCharacterId: nameToId.get(targetName) ?? null,
    relationshipType: requiredText(row, '관계유형', '인물관계'),
    description: requiredText(row, '설명', '인물관계'),
    evidenceStatus: requiredText(row, '근거상태', '인물관계'),
    quote: optionalText(row, '원문인용'),
    location: optionalText(row, '위치'),
    creativeSupplement: optionalText(row, '창작보완'),
    registeredBatch: optionalText(row, '등록배치'),
  };
}

function buildPromptAssembly(row: WorkbookRow): MasterCharacterPromptAssembly {
  return {
    episodeLabel: requiredText(row, '화', '프롬프트조립'),
    batch: requiredText(row, '배치', '프롬프트조립'),
    prompt: requiredText(row, '조립된 프롬프트', '프롬프트조립'),
    actionEmotionLabel: optionalText(row, '행동/감정 라벨(직접 입력)'),
    referenceImagePath: optionalText(row, '레퍼런스 이미지 경로'),
    evidenceMemo: optionalText(row, '근거 메모'),
  };
}

function buildEpisodeOverrideAttribute(row: WorkbookRow): EpisodeOverrideAttribute {
  return {
    episodeLabel: requiredText(row, '화', '속성_화별변동'),
    batch: requiredText(row, '배치', '속성_화별변동'),
    category: requiredText(row, '카테고리', '속성_화별변동'),
    attributeName: requiredText(row, '속성명', '속성_화별변동'),
    value: requiredText(row, '값', '속성_화별변동'),
    evidenceStatus: requiredText(row, '근거상태', '속성_화별변동'),
    quote: optionalText(row, '원문인용'),
    creativeSupplement: optionalText(row, '창작보완'),
    creativeRationale: optionalText(row, '창작근거'),
  };
}

function getCharacter(
  charactersById: Map<string, MasterCharacterDocument>,
  characterId: string,
  sheetName: string
): MasterCharacterDocument {
  const character = charactersById.get(characterId);
  if (!character) {
    throw new Error(`Sheet "${sheetName}" references unknown 고유ID: ${characterId}`);
  }

  return character;
}

function buildDataset(workbook: XLSX.WorkBook, args: CliArgs): CharacterMasterImportDataset {
  for (const sheetName of REQUIRED_SHEETS) {
    if (!workbook.SheetNames.includes(sheetName)) {
      throw new Error(`Workbook is missing required sheet: ${sheetName}`);
    }
  }

  const charactersById = new Map<string, MasterCharacterDocument>();
  const nameCandidatesById = new Map<string, string[]>();

  for (const row of readRows(workbook, '캐릭터 마스터')) {
    const character = buildCharacterShell(row);
    if (charactersById.has(character.id)) {
      throw new Error(`Duplicate 고유ID in 캐릭터 마스터: ${character.id}`);
    }

    charactersById.set(character.id, character);
    nameCandidatesById.set(character.id, nameCandidates(character));
  }

  const candidateCounts = new Map<string, number>();
  for (const candidates of nameCandidatesById.values()) {
    for (const candidate of candidates) {
      candidateCounts.set(candidate, (candidateCounts.get(candidate) ?? 0) + 1);
    }
  }

  const nameToId = new Map<string, string>();
  for (const [characterId, candidates] of nameCandidatesById.entries()) {
    for (const candidate of candidates) {
      if (candidateCounts.get(candidate) === 1) {
        nameToId.set(candidate, characterId);
      }
    }
  }

  for (const row of readRows(workbook, '속성_고정')) {
    const characterId = requiredText(row, '고유ID', '속성_고정');
    getCharacter(charactersById, characterId, '속성_고정').fixedAttributes.push(
      buildFixedAttribute(row)
    );
  }

  for (const row of readRows(workbook, '아이템')) {
    const characterId = requiredText(row, '고유ID', '아이템');
    getCharacter(charactersById, characterId, '아이템').items.push(buildItem(row));
  }

  for (const row of readRows(workbook, '인물관계')) {
    const characterId = requiredText(row, '고유ID', '인물관계');
    getCharacter(charactersById, characterId, '인물관계').relationships.push(
      buildRelationship(row, nameToId)
    );
  }

  for (const row of readRows(workbook, '프롬프트조립')) {
    const characterId = requiredText(row, '고유ID', '프롬프트조립');
    getCharacter(charactersById, characterId, '프롬프트조립').promptAssemblies?.push(
      buildPromptAssembly(row)
    );
  }

  const dataset: CharacterMasterImportDataset = {
    ...(args.seriesName
      ? { series: { name: args.seriesName, ipCode: args.ipCode } }
      : {}),
    characters: [...charactersById.values()],
  };

  if (args.projectId) {
    const overridesByCharacterId = new Map<string, EpisodeOverrideDocument>();

    for (const row of readRows(workbook, '속성_화별변동')) {
      const characterId = requiredText(row, '고유ID', '속성_화별변동');
      const character = getCharacter(charactersById, characterId, '속성_화별변동');
      const existing = overridesByCharacterId.get(characterId);

      if (existing) {
        existing.attributes.push(buildEpisodeOverrideAttribute(row));
      } else {
        overridesByCharacterId.set(characterId, {
          id: args.projectId,
          projectId: args.projectId,
          characterId,
          characterName: character.name,
          attributes: [buildEpisodeOverrideAttribute(row)],
        });
      }
    }

    dataset.episodeOverrides = [...overridesByCharacterId.values()];
  }

  return dataset;
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  const workbook = XLSX.readFile(args.input, { cellDates: false });
  const dataset = buildDataset(workbook, args);
  const outputPath = path.resolve(args.out);

  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  fs.writeFileSync(outputPath, `${JSON.stringify(dataset, null, 2)}\n`, 'utf8');

  console.log(`Wrote ${dataset.characters.length} master characters to ${outputPath}`);
  if (dataset.episodeOverrides) {
    console.log(`Wrote ${dataset.episodeOverrides.length} episode override documents`);
  } else {
    console.log('Skipped episode overrides because --project-id was not provided');
  }
}

main();
