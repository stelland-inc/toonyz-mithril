/**
 * Read surface for the adaptation pairs collected at Stage 05 (#737, epic #733).
 *
 * Without this the pairs are write-only and the loop never closes: collect ~20 pairs,
 * read the counts *and* the sentences, then decide whether a prompt rule is warranted or
 * whether the taxonomy itself needs revising.
 *
 * IMPORTANT: this script uses the unauthenticated Firebase Client SDK (the same
 * `src/lib/firebase.ts` config the web app uses). There is no Firebase Auth sign-in step,
 * so Firestore security rules must allow this read.
 *
 * Usage:
 *   npm run pairs:stats
 *   npm run pairs:stats -- --director "Kim"
 *   npm run pairs:stats -- --genre romance
 *   npm run pairs:stats -- --project abc123
 *   npm run pairs:stats -- --language ko
 *   npm run pairs:stats -- --include-copies   (also count projects made with Copy, #978)
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';

// Env vars MUST be loaded before any static import of adaptationPairs.ts, because that
// module chain imports src/lib/firebase.ts, which reads process.env.NEXT_PUBLIC_FIREBASE_*
// at module top-level. Static ESM imports are hoisted/evaluated before any local top-level
// code runs, so the only static imports from that chain allowed here are type-only ones
// (erased at compile time). listAllAdaptationPairs is loaded via a dynamic import inside
// main(), after this env loading has already run.
const envDevelopmentPath = path.resolve(process.cwd(), '.env.development');
if (fs.existsSync(envDevelopmentPath)) {
  config({ path: envDevelopmentPath });
}
const envPath = path.resolve(process.cwd(), '.env');
if (fs.existsSync(envPath)) {
  config({ path: envPath });
}

// scripts/lib/adaptationPairStats.ts is pure and imports only types, so it is safe static.
import {
  aggregatePairs,
  computeFirstPassRate,
  filterPairs,
  renderFirstPassReport,
  renderReport,
  selectReviewedCases,
} from './lib/adaptationPairStats';
import type { PairFilters } from './lib/adaptationPairStats';

function parseArgs(argv: string[]): PairFilters {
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

  return {
    director: args.director,
    genre: args.genre,
    project: args.project,
    language: args.language,
  };
}

async function main() {
  const argv = process.argv.slice(2);
  const filters = parseArgs(argv);
  const includeCopies = argv.includes('--include-copies');

  const { listAllAdaptationPairs } = await import(
    '../src/components/Mithril/services/firestore/adaptationPairs'
  );
  const { listAdaptationSceneCounts } = await import(
    '../src/components/Mithril/services/firestore/storyAdaptation'
  );

  const [all, { cases, excludedCases }] = await Promise.all([
    listAllAdaptationPairs(),
    listAdaptationSceneCounts({ includeCopies }),
  ]);

  const pairs = filterPairs(all, filters);
  // Unfiltered `all`, not `pairs`: a case's touched-scene set must reflect every director's
  // corrections, or filtering to one director would count another director's edits as passes.
  //
  // The headline is the reviewed set only (#733). A case nobody signed off on has no edits
  // for the same reason it has no reviewer, and counting it as a clean pass is what made the
  // pooled rate read 98.7% while the reviewed cases sat at 46.7%.
  console.log(
    renderFirstPassReport(
      computeFirstPassRate(all, selectReviewedCases(all, cases), excludedCases, filters),
      computeFirstPassRate(all, cases, excludedCases, filters)
    )
  );
  console.log('');

  if (all.length === 0) {
    console.log('No adaptation pairs recorded yet.');
    return;
  }

  console.log(renderReport(aggregatePairs(pairs), filters));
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
