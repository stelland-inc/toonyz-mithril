/**
 * Backfill `originalScenes` on adaptation documents written before #734 (epic #733).
 *
 * The frozen AI draft those documents never got is still on their job document under
 * `story_adaptation_result` (`services/firestore.py:1884`). This copies it back so the case
 * becomes scoreable by `npm run pairs:stats`, whose first-pass rate currently excludes every
 * document without one.
 *
 * DRY RUN BY DEFAULT. Nothing is written without `--apply`. Run `npm run pairs:backfill-audit`
 * first for the read-only breakdown of what is recoverable.
 *
 * The write is additive and idempotent: `backfillOriginalScenes` uses `merge: true`, re-reads
 * the document, and skips any that already has an original — so a second run reports
 * `already_frozen` and changes nothing. `adaptedScenes` is never touched, and `updatedAt` is
 * deliberately left alone (a backfill is not a director edit).
 *
 * Usage:
 *   npm run pairs:backfill                     # dry run, all recoverable docs
 *   npm run pairs:backfill -- --limit 5        # dry run, first 5
 *   npm run pairs:backfill -- --limit 5 --apply
 *   npm run pairs:backfill -- --project abc123 --apply
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';

// Env vars MUST load before anything reaches src/lib/firestore.ts (top-level env reads), so
// the Firestore chain is pulled in via dynamic import inside main().
for (const file of ['.env.development', '.env']) {
  const full = path.resolve(process.cwd(), file);
  if (fs.existsSync(full)) config({ path: full });
}

import { classifyDoc } from './lib/adaptationBackfillAudit';
import type { JobResultSummary } from './lib/adaptationBackfillAudit';

interface Args {
  project?: string;
  limit?: number;
  apply: boolean;
}

function parseArgs(argv: string[]): Args {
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

  const limit = Number(args.limit);
  return {
    project: args.project,
    limit: Number.isFinite(limit) && limit > 0 ? limit : undefined,
    apply: args.apply === 'true',
  };
}

async function main() {
  const { project, limit, apply } = parseArgs(process.argv.slice(2));

  // Both reads live in the src service modules that own their collections — importing
  // `firebase/firestore` here would resolve to a second copy of the SDK and throw
  // "Expected type 'Firestore$1'". Same constraint as the other scripts in this directory.
  const { listAdaptationDocSummaries, backfillOriginalScenes } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );
  const { getStoryAdaptationJobDraft } = await import(
    '../src/components/Mithril/services/firestore/jobQueue'
  );

  const all = await listAdaptationDocSummaries();
  const docs = project ? all.filter((entry) => entry.projectId === project) : all;

  // Fetch the draft first, then classify on what it actually holds. The audit's own
  // `classifyDoc` is reused so this script can never disagree with the report that
  // authorized it — including the `persist_result: false` exclusion, which is the one case
  // where a job has a result that must not be frozen.
  const candidates = docs.filter((entry) => !entry.hasOriginalScenes && entry.jobId);

  let backfilled = 0;
  let skipped = 0;
  let failed = 0;
  let planned = 0;

  for (const entry of candidates) {
    if (limit !== undefined && planned >= limit) break;

    const draft = await getStoryAdaptationJobDraft(entry.jobId!);
    const summary: JobResultSummary | null = draft
      ? {
          hasResult: draft.scenes.length > 0,
          sceneCount: draft.scenes.length,
          persistResult: draft.persistResult,
        }
      : null;

    const row = classifyDoc(entry, summary);
    if (row.status !== 'recoverable' || !draft) {
      skipped += 1;
      continue;
    }

    planned += 1;
    const label = `${entry.projectId} part ${entry.partIndex}  ${draft.scenes.length} scenes`;

    if (!apply) {
      console.log(` would backfill  ${label}`);
      continue;
    }

    // The draft's own age, not now(): `originalCapturedAt` claims when the AI produced it.
    // Passed as a Date — `backfillOriginalScenes` builds the Timestamp with the SDK
    // instance that owns the write.
    const capturedAt = draft.capturedAtIso ? new Date(draft.capturedAtIso) : null;

    try {
      const outcome = await backfillOriginalScenes(
        entry.projectId,
        entry.partIndex,
        draft.scenes,
        entry.jobId!,
        capturedAt,
        entry.isLegacyRoot
      );
      if (outcome === 'backfilled') {
        backfilled += 1;
        console.log(` backfilled      ${label}`);
      } else {
        skipped += 1;
        console.log(` skipped (${outcome})  ${label}`);
      }
    } catch (error) {
      failed += 1;
      console.error(` FAILED          ${label}: ${error instanceof Error ? error.message : error}`);
    }
  }

  console.log('');
  if (apply) {
    console.log(`backfilled ${backfilled}, skipped ${skipped}, failed ${failed}`);
    console.log('Run `npm run pairs:stats` to see the rate over the widened denominator.');
  } else {
    console.log(`DRY RUN — ${planned} document(s) would be written, ${skipped} skipped.`);
    console.log('Nothing was written. Re-run with --apply to perform the backfill.');
  }
}

main().then(
  // The Firestore client keeps its network channel open, so the process would otherwise hang.
  () => process.exit(0)
).catch((error) => {
  const message = error instanceof Error ? error.message : String(error);
  if (message.toLowerCase().includes('permission-denied')) {
    console.error(
      'This script uses the unauthenticated Firebase Client SDK (no Firebase Auth sign-in). ' +
        'Firestore security rules may be rejecting this write.'
    );
  }
  console.error(message);
  process.exit(1);
});
