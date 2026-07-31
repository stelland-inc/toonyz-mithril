/**
 * #715 — every frontend PromptTemplate's version must match its content hash.
 *
 * If this fails, a prompt module's source changed without its `version`
 * being bumped (or a template was added/removed without regenerating the
 * lockfile). Fix: bump the template's `version`, then run:
 *
 *   npm run prompts:lock
 */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import { hashPromptModule, type PromptHashEntry } from '../lockHash';
import { PROMPT_MODULE_FILES } from '../lockRegistry';

const LOCKFILE_PATH = path.join(__dirname, '..', '..', '..', '..', '..', 'prompts.lock.json');

function currentEntries(): PromptHashEntry[] {
  return PROMPT_MODULE_FILES.flatMap(hashPromptModule);
}

describe('prompt lockfile guard', () => {
  it('prompts.lock.json exists', () => {
    expect(fs.existsSync(LOCKFILE_PATH)).toBe(true);
  });

  const entries = currentEntries();
  const lock = fs.existsSync(LOCKFILE_PATH)
    ? (JSON.parse(fs.readFileSync(LOCKFILE_PATH, 'utf8')) as Record<
        string,
        { version: string; hash: string }
      >)
    : {};

  it('has at least one registered template', () => {
    expect(entries.length).toBeGreaterThan(0);
  });

  it('has no orphaned lockfile entries', () => {
    const registeredIds = new Set(entries.map((e) => e.id));
    const orphaned = Object.keys(lock).filter((id) => !registeredIds.has(id));
    expect(orphaned, `stale lockfile entries — run: npm run prompts:lock`).toEqual([]);
  });

  it.each(entries)('$id matches prompts.lock.json', (entry) => {
    const locked = lock[entry.id];
    expect(locked, `'${entry.id}' missing from prompts.lock.json — run: npm run prompts:lock`).toBeDefined();

    const versionMatches = locked.version === entry.version;
    const hashMatches = locked.hash === entry.hash;

    if (versionMatches && !hashMatches) {
      throw new Error(
        `Prompt '${entry.id}' source changed but version is still '${entry.version}'. ` +
          `Either bump the version, or if intentional, run: npm run prompts:lock`,
      );
    }

    expect(hashMatches && versionMatches, `'${entry.id}' lockfile entry is stale — run: npm run prompts:lock`).toBe(
      true,
    );
  });
});

describe('prompt hash stability across builds', () => {
  // hashPromptModule reads source text directly (fs + TS compiler API), never
  // a runtime function via `.render.toString()`. Prove that by showing the
  // hash is unaffected by what a bundler would do to the *runtime* function
  // (minify/rename it) — a `.toString()`-based hash would break here.
  it('hash is unaffected by minifying the runtime render function', async () => {
    const trailerFile = PROMPT_MODULE_FILES.find((f) => f.endsWith('trailer.ts'))!;
    const before = hashPromptModule(trailerFile);

    const mod = await import('../trailer');
    const original = mod.trailerCinematicAV1.render;
    // Simulate what a production bundler does: rename + strip whitespace from
    // the function's runtime representation. A toString()-based hash would
    // change here; a source-based hash must not.
    const minified: typeof original = (() => original()) as typeof original;
    Object.defineProperty(mod.trailerCinematicAV1, 'render', {
      value: minified,
      configurable: true,
    });

    const after = hashPromptModule(trailerFile);
    expect(after).toEqual(before);

    // restore
    Object.defineProperty(mod.trailerCinematicAV1, 'render', {
      value: original,
      configurable: true,
    });
  });
});
