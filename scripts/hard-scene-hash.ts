/**
 * Probe M2 for #971: does the browser's effective prompt hash equal the Python port's?
 *
 * Reads the DA export written by `mithril-backend/scripts/probe_hard_scene_tags.py --export-da`
 * (`[{clip_key, da, python: {A,B,C,D}}]`, each `python` value a hash from `app/core/hard_scene.py`),
 * rebuilds each variant with `assembleSeedanceVariantPrompt`, hashes it with `textHash`, and
 * prints the agreement rate. Writes nothing; the export holds client text, keep it outside the repo.
 *
 * Usage:
 *   npx tsx scripts/hard-scene-hash.ts <da-export.json>
 */

import fs from 'node:fs';
import { assembleSeedanceVariantPrompt } from '../src/components/Mithril/VideoGenerator/utils/assembleSeedancePrompt';
import { textHash } from '../src/components/Mithril/WebnovelTrailer/utils/hardSceneLookup';
import type { DirectionAnalysis } from '../src/components/Mithril/services/firestore/types';

const VARIANTS = ['A', 'B', 'C', 'D'] as const;

interface ExportRow {
  clip_key: string;
  da: DirectionAnalysis;
  python: Record<(typeof VARIANTS)[number], string>;
}

async function main(): Promise<void> {
  const file = process.argv[2];
  if (!file) {
    console.error('usage: npx tsx scripts/hard-scene-hash.ts <da-export.json>');
    process.exit(2);
  }
  const rows = JSON.parse(fs.readFileSync(file, 'utf-8')) as ExportRow[];

  let total = 0;
  let match = 0;
  const misses: string[] = [];
  for (const row of rows) {
    for (const variant of VARIANTS) {
      total += 1;
      const ts = await textHash(assembleSeedanceVariantPrompt(row.da, variant));
      if (ts === row.python[variant]) match += 1;
      else misses.push(`${row.clip_key}:${variant}`);
    }
  }

  const pct = total ? ((match / total) * 100).toFixed(1) : 'n/a';
  console.log(`M2 TS = Python hash: ${match}/${total} (${pct}%) over ${rows.length} clips`);
  if (misses.length) console.log(`  mismatches: ${misses.slice(0, 20).join(', ')}${misses.length > 20 ? ' ...' : ''}`);
  process.exit(match === total ? 0 : 1);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
