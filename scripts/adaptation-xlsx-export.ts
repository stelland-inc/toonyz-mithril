/**
 * Fill the A workbook (`A_원문분석_각색_v1_5.xlsx`) with the frozen AI draft so adaptation
 * writers correct instead of hand-transcribing (#760, epic #733). Reads `originalScenes` —
 * never `adaptedScenes` — per #734.
 *
 * Usage:
 *   npm run adaptation:xlsx-export -- --project <projectId>
 *   npm run adaptation:xlsx-export -- --project <projectId> --part 0
 *   npm run adaptation:xlsx-export -- --project <projectId> --workbook outputs/adaptation/A.xlsx
 *
 * This does NOT generate a workbook of its own shape. It opens the team's template
 * (`scripts/templates/`), writes into A3/A4/A5 at the rows the file's own formulas expect,
 * and leaves A0/A1/A2/A4b/A5b/A6 untouched — A6's dashboard then works as written, because
 * its formulas read the ranges we filled.
 *
 * Cases accumulate in ONE workbook, which is how the file is designed (A3 holds 300 rows,
 * A6 aggregates across all of them). Re-exporting a case already in the workbook refreshes
 * the generated columns and never touches a column the writer owns.
 *
 * Uses exceljs, not the `xlsx` package used elsewhere in scripts/ — `xlsx` cannot preserve
 * the template's data validation, formulas, and sheet structure on rewrite.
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

// Both libs hold layout constants and pure sheet manipulation, so they are safe static —
// same as scripts/adaptation-pairs-stats.ts:39 imports its lib.
import {
  caseSequence,
  mintCaseId,
  mintPlanId,
  mintWorkId,
  planSequence,
  readJoinSheet,
  readPlanJoinSheet,
  writeJoinSheet,
  writePlanJoinSheet,
  type JoinRow,
  type PlanJoinRow,
} from './lib/adaptationWorkbook';
import { clearSampleRows, openWorkbookSheets, writeCase, writePlan } from './lib/adaptationWorkbookWriter';

const TEMPLATE_PATH = path.join('scripts', 'templates', 'A_원문분석_각색_v1_5.xlsx');
const DEFAULT_WORKBOOK = path.join('outputs', 'adaptation', 'A_원문분석_각색.xlsx');

interface CliArgs {
  project: string;
  part?: number;
  workbook: string;
  template: string;
}

function parseArgs(argv: string[]): CliArgs {
  const args: Record<string, string | undefined> = {};

  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (!token.startsWith('--')) continue;

    const key = token.slice(2);
    const next = argv[index + 1];
    if (!next || next.startsWith('--')) {
      args[key] = 'true';
      continue;
    }
    args[key] = next;
    index += 1;
  }

  if (!args.project) throw new Error('Missing required --project <projectId>');

  return {
    project: args.project,
    part: args.part !== undefined ? Number(args.part) : undefined,
    workbook: args.workbook ?? DEFAULT_WORKBOOK,
    template: args.template ?? TEMPLATE_PATH,
  };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));

  const { getStoryAdaptations } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );
  const { buildPairId } = await import(
    '../src/components/Mithril/services/firestore/adaptationPairs'
  );
  const { getProject } = await import('../src/components/Mithril/services/firestore/projects');
  const { getStorySplits } = await import(
    '../src/components/Mithril/services/firestore/storySplitter'
  );

  const [parts, project, splits] = await Promise.all([
    getStoryAdaptations(args.project),
    // A1's work_title / source_type. Absent (deleted project, permissions) just leaves
    // those columns for the writer — never a reason to abort the export.
    getProject(args.project).catch(() => null),
    // A2 is StorySplitter's output in their format. Same tolerance.
    getStorySplits(args.project).catch(() => null),
  ]);
  const partIndexes =
    args.part !== undefined ? [args.part] : Object.keys(parts).map(Number).sort((a, b) => a - b);

  if (partIndexes.length === 0) {
    console.log(`No storyAdaptation parts found for project ${args.project}.`);
    return;
  }

  const workbookPath = path.resolve(args.workbook);
  const isNewWorkbook = !fs.existsSync(workbookPath);
  if (isNewWorkbook) {
    const templatePath = path.resolve(args.template);
    if (!fs.existsSync(templatePath)) throw new Error(`Template not found: ${templatePath}`);
    fs.mkdirSync(path.dirname(workbookPath), { recursive: true });
    fs.copyFileSync(templatePath, workbookPath);
    console.log(`Created ${args.workbook} from the template.`);
  }

  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.readFile(workbookPath);
  const sheets = openWorkbookSheets(workbook);

  if (isNewWorkbook) {
    clearSampleRows(sheets);
    console.log("Cleared the template's example row (row 7) — its ids collide with minted ones.");
  }

  const joinRows = readJoinSheet(workbook);
  const planJoinRows = readPlanJoinSheet(workbook);
  const caseIdByPart = new Map(joinRows.map((row) => [`${row.projectId}_${row.partIndex}`, row.caseId]));
  let nextSequence = Math.max(0, ...joinRows.map((row) => caseSequence(row.caseId) ?? 0)) + 1;

  // One plan per project, reused across runs so A2's split_ids stay stable.
  const existingPlan = planJoinRows.find((row) => row.projectId === args.project);
  const planId =
    existingPlan?.planId ??
    mintPlanId(Math.max(0, ...planJoinRows.map((row) => planSequence(row.planId) ?? 0)) + 1);
  const workId = existingPlan?.workId ?? mintWorkId(planSequence(planId) ?? 1);

  // Rows for the cases this run rewrites are regenerated below; everything else carries.
  const carried = joinRows.filter(
    (row) => !(row.projectId === args.project && partIndexes.includes(row.partIndex))
  );
  const fresh: JoinRow[] = [];
  const written: { caseId: string; partIndex: number; sceneCount: number; isNew: boolean }[] = [];

  for (const partIndex of partIndexes) {
    const doc = parts[partIndex];
    if (!doc) {
      console.error(`Part ${partIndex} not found for project ${args.project}. Skipping.`);
      continue;
    }
    if (!doc.originalScenes || doc.originalScenes.length === 0) {
      console.error(
        `Part ${partIndex} has no originalScenes (#734 frozen draft) — either the document ` +
          'predates #734 or no generation job has run yet. Skipping.'
      );
      continue;
    }

    const existingCaseId = caseIdByPart.get(`${args.project}_${partIndex}`);
    const caseId = existingCaseId ?? mintCaseId(nextSequence);
    if (!existingCaseId) nextSequence += 1;

    const splitPart = splits?.parts?.[partIndex];
    const result = writeCase(sheets, {
      projectId: args.project,
      partIndex,
      caseId,
      doc,
      buildPairId,
      planId,
      workTitle: project?.name,
      projectType: project?.projectType,
      episodeNo: splitPart?.episodeNumber,
      nextEpisodeHook: splitPart?.cliffhangerSentence,
    });
    fresh.push(...result.joinRows);
    written.push({ ...result, isNew: !existingCaseId });
  }

  if (written.length === 0) {
    console.log('Nothing exported.');
    return;
  }

  // A1/A2 last: A2's case_id column links to the cases just written.
  const freshPlanRows: PlanJoinRow[] = writePlan(sheets, {
    projectId: args.project,
    planId,
    workId,
    project,
    splits,
    adaptations: parts,
    caseIdByPart: new Map(written.map((item) => [item.partIndex, item.caseId])),
  });

  writeJoinSheet(workbook, [...carried, ...fresh]);
  writePlanJoinSheet(workbook, [
    ...planJoinRows.filter((row) => row.projectId !== args.project),
    ...freshPlanRows,
  ]);
  await workbook.xlsx.writeFile(workbookPath);

  console.log(`  ${planId} — ${project?.name ?? '(unknown title)'}, ${splits?.parts?.length ?? 0} episode(s) in A2`);
  for (const item of written) {
    console.log(
      `  ${item.isNew ? 'added' : 'refreshed'} ${item.caseId} — part ${item.partIndex}, ${item.sceneCount} scenes`
    );
  }
  if (!splits?.parts?.length) {
    console.warn('  A2 left empty — no storySplits for this project.');
  }
  console.log(`Wrote ${args.workbook}`);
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
