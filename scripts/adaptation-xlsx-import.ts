/**
 * Import a completed A workbook (produced by scripts/adaptation-xlsx-export.ts, #760) back
 * into `adaptationPairs` (#761, epic #733). This is the phase that replaces the in-app
 * capture path — see `src/components/Mithril/StoryAdaptation/index.tsx`'s `capturePair`
 * for the live-edit equivalent this mirrors.
 *
 * Usage:
 *   npm run adaptation:xlsx-import -- outputs/adaptation/A_원문분석_각색.xlsx
 *   npm run adaptation:xlsx-import -- <file.xlsx> --dry-run
 *   npm run adaptation:xlsx-import -- <file.xlsx> --director-id EXP-01 --director-name Kim
 *
 * The workbook holds every case (that is how the file is designed — A3 has 300 rows and A6
 * aggregates over all of them), so one run imports all of them.
 *
 * Director identity comes from A5's own `logged_by` column, per row. `--director-id` /
 * `--director-name` are a fallback for rows that left it blank; a row with neither is an
 * error rather than a guess, because pooling directors destroys the aggregate (see the
 * field comment on `AdaptationPairDocument.directorId`).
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

// Both libs are pure and import only types + constants, so they are safe static, same as
// scripts/adaptation-pairs-stats.ts:39 imports its lib.
import {
  deriveCorrection,
  expectedFirstPass,
  originalIndexOf,
  validateA5Coverage,
  type A5Row,
  type RowError,
} from './lib/adaptationXlsxImport';
import {
  SHEETS,
  mintSceneId,
  readA4Rows,
  readA5Rows,
  readJoinSheet,
  type A5SheetRow,
} from './lib/adaptationWorkbook';
import type { AdaptationPairDocument, AdaptedScene } from '../src/components/Mithril/services/firestore/types';

interface CliArgs {
  file: string;
  dryRun: boolean;
  directorId?: string;
  directorName?: string;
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

  if (!file) throw new Error('Missing required <file.xlsx> argument');

  return {
    file,
    dryRun: args['dry-run'] === 'true',
    directorId: args['director-id'],
    directorName: args['director-name'],
  };
}

interface PendingPair {
  pairId: string;
  projectId: string;
  partIndex: number;
  sceneUid: string;
  original: AdaptedScene;
  derived: NonNullable<ReturnType<typeof deriveCorrection>>;
  directorId: string;
  directorName: string;
  genre: string;
  targetDurationSeconds: number | null;
  originalJobId: string | null;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const resolvedPath = path.resolve(args.file);
  if (!fs.existsSync(resolvedPath)) {
    throw new Error(`Input file does not exist: ${resolvedPath}`);
  }

  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.readFile(resolvedPath);

  const joinRows = readJoinSheet(workbook);
  if (joinRows.length === 0) {
    throw new Error(
      `Workbook has no "${SHEETS.join}" sheet — it maps case_id/scene_id back to Firestore. ` +
        'Only workbooks produced by `npm run adaptation:xlsx-export` can be imported.'
    );
  }

  const caseMeta = new Map<string, { projectId: string; partIndex: number }>();
  const sceneUidBySceneId = new Map<string, string>();
  for (const row of joinRows) {
    caseMeta.set(row.caseId, { projectId: row.projectId, partIndex: row.partIndex });
    if (row.sceneUid) sceneUidBySceneId.set(row.sceneId, row.sceneUid);
  }

  const a4Rows = readA4Rows(workbook);
  const a5Rows = readA5Rows(workbook);
  const firstPassBySceneId = new Map(a4Rows.map((row) => [row.sceneId, row]));

  const { getStoryAdaptations } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );
  const { buildPairId } = await import(
    '../src/components/Mithril/services/firestore/adaptationPairs'
  );

  const errors: RowError[] = [];
  const pending: PendingPair[] = [];

  // Rows keep their physical order within each case — that order is what records a move.
  const rowsByCase = new Map<string, A5SheetRow[]>();
  for (const row of a5Rows) {
    if (!row.caseId) {
      errors.push({ sheet: SHEETS.pairs, row: row.rowNumber, message: 'Row has no case_id' });
      continue;
    }
    const bucket = rowsByCase.get(row.caseId);
    if (bucket) bucket.push(row);
    else rowsByCase.set(row.caseId, [row]);
  }

  for (const [caseId, caseRows] of rowsByCase) {
    const meta = caseMeta.get(caseId);
    if (!meta) {
      errors.push({
        sheet: SHEETS.pairs,
        row: caseRows[0].rowNumber,
        message: `Unknown case_id "${caseId}" — not present in the workbook's ${SHEETS.join} sheet`,
      });
      continue;
    }

    const { projectId, partIndex } = meta;
    const parts = await getStoryAdaptations(projectId);
    const storyDoc = parts[partIndex];
    if (!storyDoc) {
      errors.push({
        sheet: SHEETS.pairs,
        row: caseRows[0].rowNumber,
        message: `${caseId}: no storyAdaptation part ${partIndex} for project ${projectId}`,
      });
      continue;
    }

    const originalScenes = storyDoc.originalScenes;
    if (!originalScenes || originalScenes.length === 0) {
      errors.push({
        sheet: SHEETS.pairs,
        row: caseRows[0].rowNumber,
        message: `${caseId}: project ${projectId} part ${partIndex} has no originalScenes (#734 frozen draft) — nothing to pair against.`,
      });
      continue;
    }

    const expectedSceneIds = originalScenes.map((_, index) => mintSceneId(caseId, index + 1));
    const coverage = validateA5Coverage(caseRows, expectedSceneIds);
    if (coverage.length > 0) {
      errors.push(...coverage);
      continue;
    }

    caseRows.forEach((row, sheetPosition) => {
      const sceneUid = sceneUidBySceneId.get(row.sceneId);
      if (!sceneUid) {
        errors.push({
          sheet: SHEETS.pairs,
          row: row.rowNumber,
          message: `scene_id "${row.sceneId}" has no sceneUid in ${SHEETS.join} — the scene predates #734 and cannot be paired.`,
        });
        return;
      }

      const fromIndex = originalIndexOf(originalScenes, sceneUid);
      if (fromIndex === -1) {
        errors.push({
          sheet: SHEETS.pairs,
          row: row.rowNumber,
          message: `scene_id "${row.sceneId}" maps to a sceneUid absent from originalScenes — the AI draft was re-seeded since export. Re-export this case.`,
        });
        return;
      }

      const original = originalScenes[fromIndex];
      const derived = deriveCorrection(row, original, fromIndex, sheetPosition, errors);

      // Cross-check every scene, not only the corrected ones — a row the worker marked 수정
      // that produced no correction is as much a signal of a mis-filled sheet as the reverse.
      // A6's own first-pass rate reads this column, so a wrong value skews their dashboard.
      const expected = expectedFirstPass(derived);
      const a4Row = firstPassBySceneId.get(row.sceneId);
      if (a4Row && a4Row.firstPass && a4Row.firstPass !== expected) {
        console.warn(
          `${SHEETS.scenes} row ${a4Row.rowNumber}: first_pass is "${a4Row.firstPass}", expected "${expected}" for ${row.sceneId}`
        );
      }

      if (!derived) return;

      const directorId = row.loggedBy || args.directorId;
      if (!directorId) {
        errors.push({
          sheet: SHEETS.pairs,
          row: row.rowNumber,
          message:
            'No logged_by on this row and no --director-id given. Pairs are scoped per director; ' +
            'attributing one to the wrong person is worse than not importing it.',
        });
        return;
      }

      pending.push({
        pairId: buildPairId(projectId, partIndex, sceneUid),
        projectId,
        partIndex,
        sceneUid,
        original,
        derived,
        directorId,
        directorName: row.loggedBy || args.directorName || directorId,
        genre: storyDoc.genre ?? '',
        targetDurationSeconds: storyDoc.targetDurationSeconds ?? null,
        originalJobId: storyDoc.originalJobId ?? null,
      });
    });
  }

  if (errors.length > 0) {
    console.error(`${errors.length} validation error(s):`);
    for (const error of errors) {
      console.error(`  ${error.sheet} row ${error.row}: ${error.message}`);
    }
    process.exit(1);
  }

  if (pending.length === 0) {
    console.log('No corrected scenes found — nothing to import.');
    return;
  }

  console.log(
    `${pending.length} corrected scene(s) across ${rowsByCase.size} case(s)` +
      (args.dryRun ? ' (dry run — nothing will be written)' : '')
  );

  const { db } = await import('../src/lib/firestore');
  const { doc, getDoc, setDoc, Timestamp } = await import('firebase/firestore');

  for (const item of pending) {
    const ref = doc(db, 'adaptationPairs', item.pairId);
    const existing = await getDoc(ref);
    const prev = existing.exists() ? (existing.data() as AdaptationPairDocument) : null;
    const now = Timestamp.now();

    const pair: AdaptationPairDocument = {
      pairId: item.pairId,
      projectId: item.projectId,
      partIndex: item.partIndex,
      sceneUid: item.sceneUid,
      op: item.derived.op,
      original: item.original,
      edited: item.derived.edited,
      fromIndex: item.derived.fromIndex,
      toIndex: item.derived.toIndex,
      reasonCode: item.derived.reasonCode,
      reasonNote: item.derived.reasonNote,
      // Omitted, never `undefined`: Firestore's setDoc rejects a literal undefined value,
      // and a blank (or 보류) `adopted` cell is the documented default ("모르면 비웁니다").
      // Same reason `stripUndefined` exists in services/firestore/storyAdaptation.ts.
      ...(item.derived.adopted !== undefined ? { adopted: item.derived.adopted } : {}),
      directorId: item.directorId,
      directorName: item.directorName,
      genre: item.genre,
      targetDurationSeconds: item.targetDurationSeconds,
      originalJobId: item.originalJobId,
      createdAt: prev?.createdAt ?? now,
      updatedAt: now,
    };

    console.log(
      `  ${prev ? 'update' : 'create'} ${item.pairId} — op=${pair.op} reasonCode=${pair.reasonCode ?? '(blank)'} adopted=${pair.adopted ?? '(blank)'} by=${pair.directorId}`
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
