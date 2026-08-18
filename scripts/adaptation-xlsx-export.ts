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
import { splitProvenanceStatus, type SplitProvenanceStatus } from './lib/splitProvenance';
import type { StorySplitsDocument } from '../src/components/Mithril/services/firestore/types';

const TEMPLATE_PATH = path.join('scripts', 'templates', 'A_원문분석_각색_v1_5.xlsx');
const DEFAULT_WORKBOOK = path.join('outputs', 'adaptation', 'A_원문분석_각색.xlsx');

interface CliArgs {
  project: string;
  part?: number;
  workbook: string;
  template: string;
  /** Overrides the project's `ownerId` when recovering split parts from the backend. */
  userId?: string;
}

/**
 * StorySplitter's parts, for A1/A2.
 *
 * `getStorySplits` is browser-only when `parts` is empty: it falls back to a *relative*
 * `/api/story-splitter/orchestrator/status` fetch, which throws `ERR_INVALID_URL` under
 * Node and leaves A2 silently blank. Plenty of projects are in exactly that state — the
 * splitter writes `jobId` immediately and the parts only reach Firestore when the stage
 * page persists them.
 *
 * Since #763 the backend writes `partsMetadata` — the cut record minus the episode text —
 * on job completion, which covers A1/A2 with nothing running. The backend recovery below
 * stays for splits made before that, and for ones too large to persist.
 *
 * So: read the document directly, and when it carries a jobId but no parts, call the
 * backend ourselves with the same credentials the Next proxy uses
 * (`src/app/api/story-splitter/orchestrator/status/route.ts`). The backend requires BOTH
 * `X-Internal-Secret` and `X-User-Id`; the user id is only echoed back into `CurrentUser`
 * for this read, so the script identifies itself rather than impersonating anyone.
 */
/**
 * `userId` is not decoration: the backend authenticates the internal secret but still
 * authorizes per job (`job.user_id != user.uid` -> 403 "You do not have access to this
 * job"), so this must be the project's real `ownerId`, not a synthetic script identity.
 */
async function fetchBackendJson(pathname: string, userId: string): Promise<unknown | null> {
  const backendUrl = (process.env.MITHRIL_BACKEND_URL || 'http://localhost:8000').replace(/\/$/, '');
  const secret = process.env.INTERNAL_SERVICE_SECRET;
  if (!secret) {
    console.warn('  INTERNAL_SERVICE_SECRET is unset — cannot ask the backend for the split parts.');
    return null;
  }
  if (!userId) {
    console.warn('  No project ownerId available — the backend authorizes split jobs per user.');
    return null;
  }

  try {
    const response = await fetch(`${backendUrl}${pathname}`, {
      headers: {
        'Content-Type': 'application/json',
        'X-Internal-Secret': secret,
        'X-User-Id': userId,
      },
    });
    if (!response.ok) {
      console.warn(`  Backend ${pathname} returned ${response.status}.`);
      return null;
    }
    return await response.json();
  } catch (error) {
    console.warn(
      `  Could not reach the backend at ${backendUrl} ` +
        `(${error instanceof Error ? error.message : String(error)}).`
    );
    return null;
  }
}

function partsOf(job: unknown): StorySplitsDocument['parts'] | null {
  const record = job as { status?: string; parts?: unknown } | null;
  if (!record || record.status !== 'completed') return null;
  if (!Array.isArray(record.parts) || record.parts.length === 0) return null;
  return record.parts as StorySplitsDocument['parts'];
}

async function loadStorySplits(
  projectId: string,
  ownerId: string,
  getStorySplitsDocument: (id: string) => Promise<StorySplitsDocument | null>
): Promise<StorySplitsDocument | null> {
  const stored = await getStorySplitsDocument(projectId).catch(() => null);
  if (stored?.parts && stored.parts.length > 0) return stored;

  // #763: the backend now persists the cut record without the episode text, which is
  // everything A1/A2 read. `text` is filled with '' so the rest of the export keeps one
  // part shape — no A-sheet column reads it.
  if (stored?.partsMetadata && stored.partsMetadata.length > 0) {
    return {
      ...stored,
      parts: stored.partsMetadata.map((part) => ({
        ...part,
        text: '',
        cliffhangers: part.cliffhangers ?? [],
      })),
    };
  }

  // Ask by job id first, then sweep the project's jobs. Both are needed: the stored
  // `jobId` can be stale (a re-split writes a new one only on submit) or absent
  // entirely, and the project sweep is the only path that works then.
  if (stored?.jobId) {
    const parts = partsOf(await fetchBackendJson(
      `/api/v1/story-splitter-jobs/${encodeURIComponent(stored.jobId)}/status`,
      ownerId
    ));
    if (parts) {
      console.log(`  Recovered ${parts.length} split part(s) from job ${stored.jobId}.`);
      return { ...(stored ?? { guidelines: '', parts: [] }), parts };
    }
    console.warn(`  Story splitter job ${stored.jobId} had no completed parts — sweeping the project's jobs.`);
  }

  const jobs = await fetchBackendJson(
    `/api/v1/story-splitter-jobs/project/${encodeURIComponent(projectId)}`,
    ownerId
  );
  if (Array.isArray(jobs)) {
    // Newest completed job wins; the endpoint does not guarantee an order.
    const completed = jobs
      .filter((job) => partsOf(job))
      .sort((a, b) => String(b?.completed_at ?? b?.created_at ?? '').localeCompare(String(a?.completed_at ?? a?.created_at ?? '')));
    const parts = completed.length > 0 ? partsOf(completed[0]) : null;
    if (parts) {
      console.log(
        `  Recovered ${parts.length} split part(s) from job ${completed[0]?.job_id} ` +
          '(the split was never persisted to Firestore — only single-part splits are).'
      );
      return { ...(stored ?? { guidelines: '', parts: [], generatedAt: null as never }), parts };
    }
  }

  return stored;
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
    userId: args['user-id'],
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
  const { getStorySplitsDocument } = await import(
    '../src/components/Mithril/services/firestore/storySplitter'
  );

  const [parts, project] = await Promise.all([
    getStoryAdaptations(args.project),
    // A1's work_title / source_type. Absent (deleted project, permissions) just leaves
    // those columns for the writer — never a reason to abort the export.
    getProject(args.project).catch(() => null),
  ]);

  // Sequenced after the project read, not parallel with it: recovering split parts from
  // the backend needs the project's ownerId to pass the per-job authorization.
  // A2 is StorySplitter's output in their format; missing it is never fatal.
  const splits = await loadStorySplits(
    args.project,
    args.userId ?? project?.ownerId ?? '',
    getStorySplitsDocument
  );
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
  // Cases the current split cannot be shown to describe (#764).
  const unlinked: { caseId: string; partIndex: number; provenance: SplitProvenanceStatus }[] = [];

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

    // #764: only let the split speak for this case when the case says it came from this
    // split. On a mismatch the columns are dropped rather than filled with a plausible
    // value from the wrong episode; `episode_no` falls back to `partIndex + 1` inside
    // writeCase, which claims nothing about the split.
    const provenance = splitProvenanceStatus({ splits, doc });
    if (provenance !== 'match') {
      unlinked.push({ caseId, partIndex, provenance });
    }
    const splitPart = provenance === 'match' ? splits?.parts?.[partIndex] : undefined;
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
    // #764: A2 describes the split that is in Firestore now, so its rows stand on their
    // own — but `case_id` is the positional join, and linking a mismatched case would put
    // this episode's cut record against an adaptation made from a different one.
    caseIdByPart: new Map(
      written
        .filter((item) => !unlinked.some((entry) => entry.partIndex === item.partIndex))
        .map((item) => [item.partIndex, item.caseId])
    ),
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
  const mismatched = unlinked.filter((entry) => entry.provenance === 'mismatch');
  if (mismatched.length > 0) {
    console.warn(
      `  Split-derived columns left empty for ${mismatched.length} case(s) — ` +
        `${mismatched.map((entry) => `${entry.caseId} (part ${entry.partIndex})`).join(', ')}. ` +
        'These were adapted from a different story split than the one in Firestore now, so ' +
        'episode_no, next_episode_hook and the A2 case_id link would name the wrong episode. ' +
        'Re-run Stage 05 for them, or re-export after restoring the split they were made from.'
    );
  }
  const unprovable = unlinked.filter((entry) => entry.provenance === 'unknown');
  if (unprovable.length > 0) {
    console.warn(
      `  Split-derived columns left empty for ${unprovable.length} case(s) with no recorded ` +
        `split — ${unprovable.map((entry) => entry.caseId).join(', ')}. These documents predate ` +
        '#764 and no longer say which split they came from; the positional guess they used to ' +
        'get is right only if the project was never re-split. One re-save per case records it.'
    );
  }
  if (!splits?.parts?.length) {
    console.warn(
      '  A2 left empty — no split parts found. Splits made before #763 wrote only the ' +
        'jobId to Firestore, so theirs have to come from the backend: start it with ' +
        '`cd mithril-backend && docker compose up` and re-run. A split made since then ' +
        'carries its own `partsMetadata` and needs nothing running; if this one has ' +
        'none, it was too large to persist and the backend log says so.'
    );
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
