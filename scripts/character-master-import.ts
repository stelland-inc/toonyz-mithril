/**
 * Seed a series' character master dataset into Firestore.
 *
 * Reads a CharacterMasterImportDataset JSON file (produced by
 * scripts/character-master-xlsx-to-json.ts) and writes it via
 * importMasterDataset(): upserts series/IP metadata, master characters, and
 * per-project episode overrides.
 *
 * IMPORTANT: this script uses the unauthenticated Firebase Client SDK (the
 * same `src/lib/firebase.ts` config the web app uses). There is no Firebase
 * Auth sign-in step, so Firestore security rules must allow these writes
 * (e.g. via a permissive rule for this environment, or by running against an
 * emulator). If you see permission-denied errors, that's the likely cause.
 *
 * Usage:
 *   npx tsx scripts/character-master-import.ts \
 *     --input outputs/character-master.this-life.json \
 *     --series-id "this-life"
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';

// Env vars MUST be loaded before any static import of characterMasters.ts,
// because that module chain imports src/lib/firebase.ts, which reads
// process.env.NEXT_PUBLIC_FIREBASE_* at module top-level. Static ESM imports
// are hoisted/evaluated before any local top-level code runs, so the only
// static import from that chain allowed here is a type-only import (erased
// at compile time). The actual importMasterDataset function is loaded via a
// dynamic import inside main(), after this env loading has already run.
const envDevelopmentPath = path.resolve(process.cwd(), '.env.development');
if (fs.existsSync(envDevelopmentPath)) {
  config({ path: envDevelopmentPath });
}
const envPath = path.resolve(process.cwd(), '.env');
if (fs.existsSync(envPath)) {
  config({ path: envPath });
}

import type { CharacterMasterImportDataset } from '../src/components/Mithril/services/firestore/types';

interface CliArgs {
  input: string;
  seriesId: string;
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

  const input = args.input;
  if (!input) {
    throw new Error('Missing required --input <path to CharacterMasterImportDataset JSON>');
  }

  const seriesId = args['series-id'];
  if (!seriesId) {
    throw new Error('Missing required --series-id <id>');
  }

  return { input, seriesId };
}

function loadDataset(inputPath: string): CharacterMasterImportDataset {
  const resolvedPath = path.resolve(inputPath);

  if (!fs.existsSync(resolvedPath)) {
    throw new Error(`Input file does not exist: ${resolvedPath}`);
  }

  const raw = fs.readFileSync(resolvedPath, 'utf8');

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error(`Input file is not valid JSON: ${resolvedPath}`);
  }

  if (
    !parsed ||
    typeof parsed !== 'object' ||
    !Array.isArray((parsed as { characters?: unknown }).characters)
  ) {
    throw new Error(
      `Input file does not look like a CharacterMasterImportDataset (missing "characters" array): ${resolvedPath}`
    );
  }

  return parsed as CharacterMasterImportDataset;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const dataset = loadDataset(args.input);

  const { importMasterDataset } = await import(
    '../src/components/Mithril/services/firestore/characterMasters'
  );

  try {
    const summary = await importMasterDataset(args.seriesId, dataset);

    console.log(`Series doc: series/${summary.seriesId} (${summary.seriesCreated ? 'upserted' : 'unchanged'})`);
    console.log(`Characters upserted: ${summary.charactersImported}`);
    console.log(`Episode overrides upserted: ${summary.episodeOverridesImported}`);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    if (message.toLowerCase().includes('permission-denied')) {
      console.error(
        'This script uses the unauthenticated Firebase Client SDK (no Firebase Auth sign-in). ' +
          'Firestore security rules may be rejecting this write.'
      );
    }
    throw error;
  }
}

main().catch((error) => {
  const message = error instanceof Error ? error.message : String(error);
  console.error(message);
  process.exit(1);
});
