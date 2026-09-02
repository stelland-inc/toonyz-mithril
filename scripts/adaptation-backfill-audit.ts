/**
 * Read-only audit: how many adaptation docs missing `originalScenes` can be recovered from
 * their job document (epic #733).
 *
 * `npm run pairs:stats` excludes every doc without `originalScenes` — the frozen AI draft
 * #734 introduced — which is most of them, so the first-pass rate rests on a small
 * denominator. The draft usually still exists on the job doc under
 * `story_adaptation_result` (`services/firestore.py:1884`), so this reports what a backfill
 * would actually recover before one is written.
 *
 * WRITES NOTHING. Every Firestore call here is a read.
 *
 * IMPORTANT: like `adaptation-pairs-stats.ts`, this uses the unauthenticated Firebase
 * Client SDK, so Firestore security rules must allow these reads.
 *
 * Usage:
 *   npm run pairs:backfill-audit
 *   npm run pairs:backfill-audit -- --project abc123
 *   npm run pairs:backfill-audit -- --sample 40
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';

// Env vars MUST load before any static import that reaches src/lib/firestore.ts, which
// reads process.env.NEXT_PUBLIC_FIREBASE_* at module top-level. Static ESM imports are
// hoisted, so the Firestore chain is pulled in via dynamic import inside main() instead.
const envDevelopmentPath = path.resolve(process.cwd(), '.env.development');
if (fs.existsSync(envDevelopmentPath)) {
  config({ path: envDevelopmentPath });
}
const envPath = path.resolve(process.cwd(), '.env');
if (fs.existsSync(envPath)) {
  config({ path: envPath });
}

// Pure module — types only, safe to import statically.
import { classifyDoc, renderAuditReport } from './lib/adaptationBackfillAudit';
import type {
  AdaptationDocSummary,
  AuditRow,
  JobResultSummary,
} from './lib/adaptationBackfillAudit';

interface Args {
  project?: string;
  sample: number;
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

  const sample = Number(args.sample);
  return {
    project: args.project,
    sample: Number.isFinite(sample) && sample > 0 ? sample : 10,
  };
}

async function main() {
  const { project, sample } = parseArgs(process.argv.slice(2));

  // Both reads live in the src service modules that own those collections. Importing
  // `firebase/firestore` here instead would resolve to a second copy of the SDK and fail
  // with "Expected type 'Firestore$1', but it was: a custom Firestore object" — the same
  // reason `adaptation-pairs-stats.ts` never touches the SDK directly either.
  const { listAdaptationDocSummaries } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );
  const { getStoryAdaptationResultSummary } = await import(
    '../src/components/Mithril/services/firestore/jobQueue'
  );

  const all = await listAdaptationDocSummaries();
  const docs: AdaptationDocSummary[] = project
    ? all.filter((entry) => entry.projectId === project)
    : all;

  // Only docs that need recovery need a job lookup. Deduped: re-reading a shared job id
  // would just cost another round trip.
  const jobIds = [
    ...new Set(
      docs.filter((entry) => !entry.hasOriginalScenes && entry.jobId).map((entry) => entry.jobId!)
    ),
  ];

  const jobs = new Map<string, JobResultSummary | null>();
  await Promise.all(
    jobIds.map(async (jobId) => {
      try {
        jobs.set(jobId, await getStoryAdaptationResultSummary(jobId));
      } catch {
        // A failed read is not evidence the job is gone, but the audit has no way to tell
        // the two apart, so it reports the conservative answer: unrecoverable. Erring the
        // other way would inflate the recoverable count with docs a backfill then skips.
        jobs.set(jobId, null);
      }
    })
  );

  const rows: AuditRow[] = docs.map((entry) =>
    classifyDoc(entry, entry.jobId ? jobs.get(entry.jobId) : undefined)
  );

  console.log(renderAuditReport(rows, sample));
}

main().then(
  // The Firestore client keeps its network channel open, so the process would otherwise
  // hang after the report is printed.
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
