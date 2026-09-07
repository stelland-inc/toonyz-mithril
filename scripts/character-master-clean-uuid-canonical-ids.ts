/**
 * #841 one-shot cleanup: drop UUID entries from characterMasters/*\/characters/*
 * canonicalIds. Linking a character used to write the prop's Firestore
 * document id (crypto.randomUUID()) instead of its canonical ID token, so
 * every UUID entry is dead weight that can never match prompt text. Nothing
 * else writes this field, so a UUID there is unambiguously this bug.
 *
 * IMPORTANT: this script uses the unauthenticated Firebase Client SDK (the
 * same `src/lib/firebase.ts` config the web app uses). There is no Firebase
 * Auth sign-in step, so Firestore security rules must allow these writes
 * (e.g. via a permissive rule for this environment, or by running against an
 * emulator). If you see permission-denied errors, that's the likely cause.
 *
 * Usage:
 *   npx tsx scripts/character-master-clean-uuid-canonical-ids.ts [--dry-run] [--series-id "this-life"]
 *
 * Without --series-id, scans every series.
 */

import fs from 'node:fs';
import path from 'node:path';
import { config } from 'dotenv';

// Env vars MUST be loaded before any static import of characterMasters.ts —
// see character-master-import.ts for why. Only type-only imports from that
// chain are allowed statically here.
const envDevelopmentPath = path.resolve(process.cwd(), '.env.development');
if (fs.existsSync(envDevelopmentPath)) {
  config({ path: envDevelopmentPath });
}
const envPath = path.resolve(process.cwd(), '.env');
if (fs.existsSync(envPath)) {
  config({ path: envPath });
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface CliArgs {
  seriesId?: string;
  dryRun: boolean;
}

function parseArgs(argv: string[]): CliArgs {
  const args: Record<string, string | undefined> = {};
  let dryRun = false;

  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === '--dry-run') {
      dryRun = true;
      continue;
    }
    if (!token.startsWith('--')) continue;
    const key = token.slice(2);
    const next = argv[index + 1];
    if (!next || next.startsWith('--')) {
      args[key] = 'true';
    } else {
      args[key] = next;
      index += 1;
    }
  }

  return { seriesId: args['series-id'], dryRun };
}

async function main() {
  const { seriesId, dryRun } = parseArgs(process.argv.slice(2));

  const { listSeries, getMasterCharacters, upsertMasterCharacter } = await import(
    '../src/components/Mithril/services/firestore/characterMasters'
  );

  const seriesList = seriesId
    ? [{ id: seriesId } as { id: string }]
    : await listSeries();

  let totalCharacters = 0;
  let totalCleanedCharacters = 0;
  let totalRemovedIds = 0;

  for (const series of seriesList) {
    const characters = await getMasterCharacters(series.id);

    for (const character of characters) {
      totalCharacters += 1;
      const canonicalIds = character.canonicalIds ?? [];
      const kept = canonicalIds.filter((id) => !UUID_PATTERN.test(id));
      const removedCount = canonicalIds.length - kept.length;

      if (removedCount === 0) continue;

      totalCleanedCharacters += 1;
      totalRemovedIds += removedCount;

      console.log(
        `[${series.id}] ${character.id} (${character.name}): removing ${removedCount} UUID entr${removedCount === 1 ? 'y' : 'ies'}, keeping ${kept.length}`
      );

      if (!dryRun) {
        await upsertMasterCharacter(series.id, {
          id: character.id,
          name: character.name,
          aliases: character.aliases,
          canonicalIds: kept,
          role: character.role,
          firstAppearance: character.firstAppearance,
          summary: character.summary,
          latestBatch: character.latestBatch,
          referenceImagePath: character.referenceImagePath,
          fixedAttributes: character.fixedAttributes,
          items: character.items,
          relationships: character.relationships,
        });
      }
    }
  }

  console.log(
    `\n${dryRun ? '[dry run] would clean' : 'Cleaned'} ${totalCleanedCharacters}/${totalCharacters} characters across ${seriesList.length} series, removing ${totalRemovedIds} UUID canonicalIds entries.`
  );
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
