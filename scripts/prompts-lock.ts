/**
 * Frontend prompt lockfile CLI (#715).
 *
 * Usage:
 *   npm run prompts:lock         # regenerate prompts.lock.json from current source
 *   npm run prompts:lock:check   # verify prompts.lock.json matches current source
 *
 * Regeneration is always explicit — never run automatically as part of a
 * build or test. Bumping a template's `version` and running this is the
 * conscious act that says "yes, I meant to change this prompt."
 */
import fs from 'fs';
import path from 'path';

import { hashPromptModule } from '../src/lib/ai/prompts/lockHash';
import { PROMPT_MODULE_FILES } from '../src/lib/ai/prompts/lockRegistry';

const LOCKFILE_PATH = path.join(__dirname, '..', 'prompts.lock.json');

function buildLock(): Record<string, { version: string; hash: string }> {
  const lock: Record<string, { version: string; hash: string }> = {};
  for (const file of PROMPT_MODULE_FILES) {
    for (const entry of hashPromptModule(file)) {
      lock[entry.id] = { version: entry.version, hash: entry.hash };
    }
  }
  return lock;
}

function cmdLock(): number {
  const lock = buildLock();
  const sorted = Object.fromEntries(Object.entries(lock).sort(([a], [b]) => a.localeCompare(b)));
  fs.writeFileSync(LOCKFILE_PATH, JSON.stringify(sorted, null, 2) + '\n');
  console.log(`Wrote ${LOCKFILE_PATH} (${Object.keys(lock).length} templates)`);
  return 0;
}

function cmdCheck(): number {
  if (!fs.existsSync(LOCKFILE_PATH)) {
    console.log(`${LOCKFILE_PATH} does not exist. Run: npm run prompts:lock`);
    return 1;
  }
  const recorded = JSON.parse(fs.readFileSync(LOCKFILE_PATH, 'utf8'));
  const current = buildLock();
  const failures: string[] = [];

  for (const [id, entry] of Object.entries(current)) {
    const locked = recorded[id];
    if (!locked) {
      failures.push(`'${id}' is registered but missing from prompts.lock.json. Run: npm run prompts:lock`);
      continue;
    }
    if (locked.hash !== entry.hash && locked.version === entry.version) {
      failures.push(
        `'${id}' prompt text changed but version is still '${entry.version}'. ` +
          `Bump the template's version, then run: npm run prompts:lock. ` +
          `Relocking without a bump records the new text under the old version — ` +
          `the exact lie this guard exists to catch.`,
      );
    } else if (locked.version !== entry.version || locked.hash !== entry.hash) {
      failures.push(`'${id}' lockfile entry is stale. Run: npm run prompts:lock`);
    }
  }

  for (const id of Object.keys(recorded)) {
    if (!current[id]) {
      failures.push(`'${id}' is in prompts.lock.json but no longer registered. Run: npm run prompts:lock`);
    }
  }

  if (failures.length > 0) {
    console.log('Prompt lockfile check FAILED:');
    for (const f of failures) console.log(`  - ${f}`);
    return 1;
  }

  console.log(`Prompt lockfile OK (${Object.keys(current).length} templates)`);
  return 0;
}

const mode = process.argv[2];
if (mode === 'lock') {
  process.exit(cmdLock());
} else if (mode === 'check') {
  process.exit(cmdCheck());
} else {
  console.log('Usage: tsx scripts/prompts-lock.ts <lock|check>');
  process.exit(1);
}
