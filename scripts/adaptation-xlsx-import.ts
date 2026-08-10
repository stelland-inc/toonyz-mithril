/**
 * Import a completed A workbook (produced by scripts/adaptation-xlsx-export.ts, #760) back
 * into `adaptationPairs` (#761, epic #733). This is the phase that replaces the in-app
 * capture path — see `src/components/Mithril/StoryAdaptation/index.tsx`'s `capturePair`
 * for the live-edit equivalent this mirrors.
 *
 * Usage:
 *   npm run adaptation:xlsx-import -- <file.xlsx> --director-id <id> --director-name <name>
 *   npm run adaptation:xlsx-import -- <file.xlsx> --director-id <id> --director-name <name> --dry-run
 *
 * `--director-id` / `--director-name` are required: the workbook carries no director
 * identity (#760 left it out of scope), and defaulting one silently would corrupt the
 * `byDirector` aggregate the same way pooling directors would (see the field comment on
 * `AdaptationPairDocument.directorId`).
 *
 * Op derivation, validation, and the sheet -> pair mapping live in
 * scripts/lib/adaptationXlsxImport.ts so they can be unit-tested without touching
 * Firestore. This file is IO only: parse args, read the xlsx, call the lib, write.
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';
import ExcelJS from 'exceljs';

// Env vars MUST load before any static import of the storyAdaptation/adaptationPairs module
// chain, which pulls in src/lib/firebase.ts (reads NEXT_PUBLIC_FIREBASE_* at module
// top-level). Static ESM imports below are type-only (erased at compile time) or pure,
// matching the pattern documented in scripts/adaptation-pairs-stats.ts:23-28.
const envDevelopmentPath = path.resolve(process.cwd(), '.env.development');
if (fs.existsSync(envDevelopmentPath)) {
  config({ path: envDevelopmentPath });
}
const envPath = path.resolve(process.cwd(), '.env');
if (fs.existsSync(envPath)) {
  config({ path: envPath });
}

// adaptationXlsxImport.ts is pure and imports only types + the reason-code constant, so it
// is safe static, same as scripts/adaptation-pairs-stats.ts:39 imports its lib.
import {
  deriveCorrection,
  expectedFirstPass,
  originalIndexOf,
  validateA5Coverage,
  type A5Row,
  type RowError,
} from './lib/adaptationXlsxImport';
import type { AdaptationPairDocument, AdaptedScene } from '../src/components/Mithril/services/firestore/types';

interface CliArgs {
  file: string;
  dryRun: boolean;
  directorId: string;
  directorName: string;
}

function parseArgs(argv: string[]): CliArgs {
  const args: Record<string, string | undefined> = {};
  let file: string | undefined;

  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (!token.startsWith('--')) {
      file = file ?? token;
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

  if (!file) {
    throw new Error('Missing required <file.xlsx> argument');
  }
  if (!args['director-id']) {
    throw new Error('Missing required --director-id <id>');
  }
  if (!args['director-name']) {
    throw new Error('Missing required --director-name <name>');
  }

  return {
    file,
    dryRun: args['dry-run'] === 'true',
    directorId: args['director-id'],
    directorName: args['director-name'],
  };
}

interface A4Row {
  rowNumber: number;
  sceneId: string;
  firstPass: string;
}

/** Maps header text -> column number, so row reads survive column reordering. */
function headerMap(sheet: ExcelJS.Worksheet): Map<string, number> {
  const map = new Map<string, number>();
  const headerRow = sheet.getRow(1);
  headerRow.eachCell((cell, colNumber) => {
    const text = String(cell.value ?? '').trim();
    if (text) map.set(text, colNumber);
  });
  return map;
}

function cellText(sheet: ExcelJS.Worksheet, row: number, col: number | undefined): string {
  if (col === undefined) return '';
  const value = sheet.getCell(row, col).value;
  if (value === null || value === undefined) return '';
  if (typeof value === 'object' && 'richText' in (value as object)) {
    return (value as { richText: { text: string }[] }).richText.map((r) => r.text).join('');
  }
  return String(value).trim();
}

function readA3(workbook: ExcelJS.Workbook): { projectId: string; partIndex: number } {
  const sheet = workbook.getWorksheet('A3_회차');
  if (!sheet) throw new Error('Workbook is missing required sheet: A3_회차');

  const headers = headerMap(sheet);
  const projectId = cellText(sheet, 2, headers.get('project_id'));
  const partIndexRaw = cellText(sheet, 2, headers.get('part_index'));

  if (!projectId) throw new Error('A3_회차 row 2 is missing project_id');
  if (partIndexRaw === '' || Number.isNaN(Number(partIndexRaw))) {
    throw new Error('A3_회차 row 2 is missing a numeric part_index');
  }

  return { projectId, partIndex: Number(partIndexRaw) };
}

function readA4(workbook: ExcelJS.Workbook): A4Row[] {
  const sheet = workbook.getWorksheet('A4_씬_스크립트');
  if (!sheet) throw new Error('Workbook is missing required sheet: A4_씬_스크립트');

  const headers = headerMap(sheet);
  const rows: A4Row[] = [];
  sheet.eachRow((_row, rowNumber) => {
    if (rowNumber === 1) return;
    const sceneId = cellText(sheet, rowNumber, headers.get('scene_id'));
    if (!sceneId) return;
    rows.push({
      rowNumber,
      sceneId,
      firstPass: cellText(sheet, rowNumber, headers.get('first_pass')),
    });
  });
  return rows;
}

function readA5(workbook: ExcelJS.Workbook): A5Row[] {
  const sheet = workbook.getWorksheet('A5_수정페어');
  if (!sheet) throw new Error('Workbook is missing required sheet: A5_수정페어');

  const headers = headerMap(sheet);
  const rows: A5Row[] = [];
  sheet.eachRow((_row, rowNumber) => {
    if (rowNumber === 1) return;
    const sceneId = cellText(sheet, rowNumber, headers.get('scene_id'));
    if (!sceneId) return;
    rows.push({
      rowNumber,
      sceneId,
      aiDraft: cellText(sheet, rowNumber, headers.get('ai_draft')),
      expertRevision: cellText(sheet, rowNumber, headers.get('expert_revision')),
      reasonCode: cellText(sheet, rowNumber, headers.get('reason_code')),
      whyOneLine: cellText(sheet, rowNumber, headers.get('why_one_line')),
      adopted: cellText(sheet, rowNumber, headers.get('adopted')),
    });
  });
  return rows;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const resolvedPath = path.resolve(args.file);
  if (!fs.existsSync(resolvedPath)) {
    throw new Error(`Input file does not exist: ${resolvedPath}`);
  }

  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.readFile(resolvedPath);

  const { projectId, partIndex } = readA3(workbook);
  const a4Rows = readA4(workbook);
  const a5Rows = readA5(workbook);

  const { getStoryAdaptations } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );
  const { buildPairId } = await import(
    '../src/components/Mithril/services/firestore/adaptationPairs'
  );
  const { db } = await import('../src/lib/firestore');
  const { doc, getDoc, setDoc, Timestamp } = await import('firebase/firestore');

  const parts = await getStoryAdaptations(projectId);
  const storyDoc = parts[partIndex];
  if (!storyDoc) {
    throw new Error(`Unknown case_id: no storyAdaptation part ${partIndex} for project ${projectId}`);
  }

  const originalScenes = storyDoc.originalScenes;
  if (!originalScenes || originalScenes.length === 0) {
    throw new Error(
      `Project ${projectId} part ${partIndex} has no originalScenes (#734 frozen draft) — nothing to pair against.`
    );
  }

  // Row order is only meaningful when every scene is present exactly once — see
  // validateA5Coverage. Checked before anything is derived, because a deleted row makes
  // every toIndex below it wrong rather than just that one row.
  const errors: RowError[] = validateA5Coverage(a5Rows, originalScenes);
  const firstPassBySceneId = new Map(a4Rows.map((row) => [row.sceneId, row]));

  // toIndex = physical row order within A5, counting only rows that resolve to a known
  // scene. A director reorders scenes by moving rows in Excel — there is no separate
  // "new position" column (#761: "fromIndex/toIndex from scene_no reordering within the
  // sheet").
  let sheetPosition = 0;
  const corrections: { sceneUid: string; original: AdaptedScene; derived: NonNullable<ReturnType<typeof deriveCorrection>> }[] = [];

  for (const row of a5Rows) {
    const fromIndex = originalIndexOf(originalScenes, row.sceneId);
    if (fromIndex === -1) {
      errors.push({
        sheet: 'A5_수정페어',
        row: row.rowNumber,
        message: `Unknown scene_id "${row.sceneId}" — not present in originalScenes for ${projectId} part ${partIndex}`,
      });
      continue;
    }

    const original = originalScenes[fromIndex];
    const toIndex = sheetPosition;
    sheetPosition += 1;

    const derived = deriveCorrection(row, original, fromIndex, toIndex, errors);
    if (derived) {
      corrections.push({ sceneUid: derived.sceneUid, original, derived });
    }

    // Cross-check every scene, not only the corrected ones — a row the worker marked 수정
    // that produced no correction is as much a signal of a mis-filled sheet as the reverse.
    const expected = expectedFirstPass(derived);
    const a4Row = firstPassBySceneId.get(row.sceneId);
    if (a4Row && a4Row.firstPass && a4Row.firstPass !== expected) {
      console.warn(
        `A4_씬_스크립트 row ${a4Row.rowNumber}: first_pass is "${a4Row.firstPass}", expected "${expected}" for scene ${row.sceneId}`
      );
    }
  }

  if (errors.length > 0) {
    console.error(`${errors.length} validation error(s):`);
    for (const error of errors) {
      console.error(`  ${error.sheet} row ${error.row}: ${error.message}`);
    }
    process.exit(1);
  }

  if (corrections.length === 0) {
    console.log('No corrected scenes found — nothing to import.');
    return;
  }

  console.log(
    `${corrections.length} corrected scene(s) in ${projectId} part ${partIndex}` +
      (args.dryRun ? ' (dry run — nothing will be written)' : '')
  );

  for (const { sceneUid, original, derived } of corrections) {
    const pairId = buildPairId(projectId, partIndex, sceneUid);
    const ref = doc(db, 'adaptationPairs', pairId);
    const existing = await getDoc(ref);
    const prev = existing.exists() ? (existing.data() as AdaptationPairDocument) : null;
    const now = Timestamp.now();

    const pair: AdaptationPairDocument = {
      pairId,
      projectId,
      partIndex,
      sceneUid,
      op: derived.op,
      original,
      edited: derived.edited,
      fromIndex: derived.fromIndex,
      toIndex: derived.toIndex,
      reasonCode: derived.reasonCode,
      reasonNote: derived.reasonNote,
      // Omitted, never `undefined`: Firestore's setDoc rejects a literal undefined value,
      // and a blank `adopted` cell is the documented default ("모르면 비웁니다"). Same
      // reason `stripUndefined` exists in services/firestore/storyAdaptation.ts.
      ...(derived.adopted !== undefined ? { adopted: derived.adopted } : {}),
      directorId: args.directorId,
      directorName: args.directorName,
      genre: storyDoc.genre,
      targetDurationSeconds: storyDoc.targetDurationSeconds ?? null,
      originalJobId: storyDoc.originalJobId ?? null,
      createdAt: prev?.createdAt ?? now,
      updatedAt: now,
    };

    console.log(
      `  ${prev ? 'update' : 'create'} ${pairId} — op=${pair.op} reasonCode=${pair.reasonCode ?? '(blank)'} adopted=${pair.adopted ?? '(blank)'}`
    );

    if (!args.dryRun) {
      await setDoc(ref, pair);
    }
  }

  console.log(args.dryRun ? 'Dry run complete — no writes made.' : 'Import complete.');
}

main().catch((error) => {
  const message = error instanceof Error ? error.message : String(error);
  if (message.toLowerCase().includes('permission-denied')) {
    console.error(
      'This script uses the unauthenticated Firebase Client SDK (no Firebase Auth sign-in). ' +
        'Firestore security rules may be rejecting this read/write.'
    );
  }
  console.error(message);
  process.exit(1);
});
