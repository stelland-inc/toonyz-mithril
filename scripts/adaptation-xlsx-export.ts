/**
 * Export a case-ready A workbook (`A_원문분석_각색_v1_5.xlsx` shape) pre-filled with the
 * frozen AI draft, so adaptation writers correct instead of hand-transcribing (#760,
 * epic #733). Reads `originalScenes` — never `adaptedScenes` — per #734.
 *
 * Usage:
 *   npm run adaptation:xlsx-export -- --project <projectId>
 *   npm run adaptation:xlsx-export -- --project <projectId> --part 0
 *   npm run adaptation:xlsx-export -- --project <projectId> --out outputs/adaptation-xlsx
 *
 * Uses exceljs, not the `xlsx` package used elsewhere in scripts/ — the community `xlsx`
 * writer cannot emit sheet protection or data-validation dropdowns, both required here
 * (locked ai_draft column, reason_code dropdown).
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';
import ExcelJS from 'exceljs';

// Env vars MUST load before any static import of the storyAdaptation module chain, which
// pulls in src/lib/firebase.ts (reads NEXT_PUBLIC_FIREBASE_* at module top-level). Static
// ESM imports below are type-only (erased at compile time) or pure, matching the pattern
// documented in scripts/adaptation-pairs-stats.ts:23-28.
const envDevelopmentPath = path.resolve(process.cwd(), '.env.development');
if (fs.existsSync(envDevelopmentPath)) {
  config({ path: envDevelopmentPath });
}
const envPath = path.resolve(process.cwd(), '.env');
if (fs.existsSync(envPath)) {
  config({ path: envPath });
}

// reasonCodes.ts imports only `type { ReasonCode }` from firestore/types.ts, so this chain
// never touches src/lib/firebase.ts. Safe as a static import.
import { REASON_CODES } from '../src/components/Mithril/StoryAdaptation/constants/reasonCodes';
import type { AdaptedScene, StoryAdaptationDocument } from '../src/components/Mithril/services/firestore/types';

interface CliArgs {
  project: string;
  part?: number;
  out: string;
}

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

  const project = args.project;
  if (!project) {
    throw new Error('Missing required --project <projectId>');
  }

  return {
    project,
    part: args.part !== undefined ? Number(args.part) : undefined,
    out: args.out ?? path.join('outputs', 'adaptation-xlsx-export', project),
  };
}

const LOCKED_FILL: ExcelJS.Fill = {
  type: 'pattern',
  pattern: 'solid',
  fgColor: { argb: 'FFE8E8E8' },
};

function sceneDraftText(scene: AdaptedScene): string {
  const parts: string[] = [scene.sceneTitle, scene.narrativeBeat].filter(Boolean);
  const actionLines = Array.isArray(scene.actionScript)
    ? scene.actionScript
    : scene.actionScript
      ? [scene.actionScript]
      : [];
  parts.push(...actionLines);
  return parts.join('\n');
}

function joinDialogue(scene: AdaptedScene): string {
  const lines = scene.clips
    .map((clip) => clip.dialogue?.trim())
    .filter((line): line is string => Boolean(line));
  return lines.length > 0 ? lines.join('\n') : '무대사';
}

function caseId(projectId: string, partIndex: number): string {
  return `${projectId}_${partIndex}`;
}

/** #734 backfills `sceneUid` on save; a scene from a doc predating that backfill has none.
 *  Fall back to a positional id so the export still round-trips within this one workbook —
 *  it just won't survive a reorder the way a real sceneUid does. */
function sceneId(scene: AdaptedScene, index: number): string {
  return scene.sceneUid ?? `pos_${index}`;
}

function lockColumn(sheet: ExcelJS.Worksheet, colLetter: string, rowCount: number, locked: boolean) {
  for (let row = 2; row <= rowCount + 1; row += 1) {
    const cell = sheet.getCell(`${colLetter}${row}`);
    cell.protection = { locked };
    if (locked) {
      cell.fill = LOCKED_FILL;
    }
  }
}

function buildA3Sheet(workbook: ExcelJS.Workbook, id: string, doc: StoryAdaptationDocument) {
  const sheet = workbook.addWorksheet('A3_회차');
  sheet.columns = [
    { header: 'case_id', key: 'case_id', width: 24 },
    { header: 'project_id', key: 'project_id', width: 24 },
    { header: 'part_index', key: 'part_index', width: 12 },
    { header: 'genre', key: 'genre', width: 16 },
    { header: 'scene_count', key: 'scene_count', width: 12 },
    { header: 'target_duration_sec', key: 'target_duration_sec', width: 18 },
  ];
  sheet.addRow({
    case_id: id,
    project_id: doc.projectId,
    part_index: doc.partIndex ?? 0,
    genre: doc.genre,
    scene_count: (doc.originalScenes ?? []).length,
    target_duration_sec: doc.targetDurationSeconds ?? '',
  });
  sheet.getRow(1).font = { bold: true };
}

function buildA4Sheet(workbook: ExcelJS.Workbook, id: string, scenes: AdaptedScene[]) {
  const sheet = workbook.addWorksheet('A4_씬_스크립트');
  sheet.columns = [
    { header: 'scene_id', key: 'scene_id', width: 16 },
    { header: 'case_id', key: 'case_id', width: 24 },
    { header: 'scene_no', key: 'scene_no', width: 10 },
    { header: 'start_sec', key: 'start_sec', width: 10 },
    { header: 'end_sec', key: 'end_sec', width: 10 },
    { header: 'scene_role', key: 'scene_role', width: 16 },
    { header: 'characters_in_scene', key: 'characters_in_scene', width: 24 },
    { header: 'source_excerpt', key: 'source_excerpt', width: 40 },
    { header: 'compression_note', key: 'compression_note', width: 30 },
    { header: 'scene_summary', key: 'scene_summary', width: 40 },
    { header: 'dialogue', key: 'dialogue', width: 40 },
    { header: 'source_segment_id', key: 'source_segment_id', width: 18 },
    { header: 'first_pass', key: 'first_pass', width: 12 },
    { header: 'note', key: 'note', width: 24 },
  ];

  let cursorSec = 0;
  scenes.forEach((scene, index) => {
    const durationSec = scene.clips.reduce(
      (sum, clip) => sum + (clip.estimatedDurationSeconds ?? 0),
      0
    );
    const startSec = cursorSec;
    const endSec = cursorSec + durationSec;
    cursorSec = endSec;

    sheet.addRow({
      scene_id: sceneId(scene, index),
      case_id: id,
      scene_no: index + 1,
      start_sec: startSec,
      end_sec: endSec,
      scene_role: scene.hookType,
      characters_in_scene: scene.charactersFeatured.join(', '),
      source_excerpt: scene.sourceExcerpt ?? '',
      compression_note: scene.compressionNote ?? '',
      scene_summary: scene.narrativeBeat,
      dialogue: joinDialogue(scene),
      source_segment_id: scene.sourceSegmentId ?? '',
      first_pass: '통과',
      note: '',
    });
  });

  sheet.getRow(1).font = { bold: true };
  sheet.getCell('F1').note =
    'scene_role approximates hookType only — the model also tracks scenePurpose and ' +
    'narrativeFunction on separate axes. Do not invent a fourth field here.';

  // Generated/derived columns: everything except first_pass and note.
  const editableCols = new Set(['M', 'N']); // first_pass, note
  const allCols = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N'];
  for (const col of allCols) {
    lockColumn(sheet, col, scenes.length, !editableCols.has(col));
  }

  sheet.protect('', { selectLockedCells: false, selectUnlockedCells: true });
}

function buildA5Sheet(workbook: ExcelJS.Workbook, id: string, scenes: AdaptedScene[]) {
  const sheet = workbook.addWorksheet('A5_수정페어');
  sheet.columns = [
    { header: 'case_id', key: 'case_id', width: 24 },
    { header: 'scene_id', key: 'scene_id', width: 16 },
    { header: 'ai_draft', key: 'ai_draft', width: 50 },
    { header: 'expert_revision', key: 'expert_revision', width: 50 },
    { header: 'reason_code', key: 'reason_code', width: 14 },
    { header: 'why_one_line', key: 'why_one_line', width: 40 },
    { header: 'adopted', key: 'adopted', width: 10 },
  ];

  scenes.forEach((scene, index) => {
    sheet.addRow({
      case_id: id,
      scene_id: sceneId(scene, index),
      ai_draft: sceneDraftText(scene),
      expert_revision: '',
      reason_code: '',
      why_one_line: '',
      adopted: '',
    });
  });

  sheet.getRow(1).font = { bold: true };

  // reason_code dropdown — sourced from REASON_CODES so it can never drift from the
  // in-app taxonomy (#733 §9, sheet A5b_사유코드).
  const codeList = REASON_CODES.map((option) => option.code).join(',');
  for (let row = 2; row <= scenes.length + 1; row += 1) {
    sheet.getCell(`E${row}`).dataValidation = {
      type: 'list',
      allowBlank: true,
      formulae: [`"${codeList}"`],
    };
    // 채택/미채택, matching sheet A5 of the workbook the writers were handed — not Y/N,
    // which the importer still accepts for workbooks exported before this alignment.
    sheet.getCell(`G${row}`).dataValidation = {
      type: 'list',
      allowBlank: true,
      formulae: ['"채택,미채택"'],
    };
  }

  // Generated/locked: case_id, scene_id, ai_draft. Editable: everything else.
  lockColumn(sheet, 'A', scenes.length, true);
  lockColumn(sheet, 'B', scenes.length, true);
  lockColumn(sheet, 'C', scenes.length, true);
  lockColumn(sheet, 'D', scenes.length, false);
  lockColumn(sheet, 'E', scenes.length, false);
  lockColumn(sheet, 'F', scenes.length, false);
  lockColumn(sheet, 'G', scenes.length, false);

  sheet.protect('', { selectLockedCells: false, selectUnlockedCells: true });
}

async function exportPart(
  projectId: string,
  partIndex: number,
  doc: StoryAdaptationDocument,
  outDir: string
): Promise<string> {
  const scenes = doc.originalScenes;
  if (!scenes || scenes.length === 0) {
    throw new Error(
      `Part ${partIndex} has no originalScenes (#734 frozen draft). ` +
        'Either the document predates #734 or no generation job has run yet.'
    );
  }

  const id = caseId(projectId, partIndex);
  const workbook = new ExcelJS.Workbook();
  buildA3Sheet(workbook, id, doc);
  buildA4Sheet(workbook, id, scenes);
  buildA5Sheet(workbook, id, scenes);

  fs.mkdirSync(outDir, { recursive: true });
  const outputPath = path.join(outDir, `${id}.xlsx`);
  await workbook.xlsx.writeFile(outputPath);
  return outputPath;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));

  const { getStoryAdaptations } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );

  const parts = await getStoryAdaptations(args.project);
  const partIndexes =
    args.part !== undefined ? [args.part] : Object.keys(parts).map(Number).sort((a, b) => a - b);

  if (partIndexes.length === 0) {
    console.log(`No storyAdaptation parts found for project ${args.project}.`);
    return;
  }

  for (const partIndex of partIndexes) {
    const doc = parts[partIndex];
    if (!doc) {
      console.error(`Part ${partIndex} not found for project ${args.project}. Skipping.`);
      continue;
    }

    const outputPath = await exportPart(args.project, partIndex, doc, args.out);
    console.log(`Wrote ${outputPath}`);
  }
}

main().then(
  () => process.exit(0)
).catch((error) => {
  const message = error instanceof Error ? error.message : String(error);
  if (message.toLowerCase().includes('permission-denied')) {
    console.error(
      'This script uses the unauthenticated Firebase Client SDK (no Firebase Auth sign-in). ' +
        'Firestore security rules may be rejecting this read.'
    );
  }
  console.error(message);
  process.exit(1);
});
