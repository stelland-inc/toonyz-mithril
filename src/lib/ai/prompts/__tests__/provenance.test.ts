/**
 * #712 — provenance entries must be usable as the durable record of what
 * produced a direct-route artifact, so the fields that make them queryable
 * (stamp shape, hash, resolved model) are worth pinning.
 */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import { buildPromptProvenance } from '../provenance';
import { ACTIVE_CHARACTER_SHEET_PROMPT } from '../character-sheet';

const LOCKFILE_PATH = path.join(__dirname, '..', '..', '..', '..', '..', 'prompts.lock.json');

describe('buildPromptProvenance', () => {
  it('carries the hash recorded in prompts.lock.json', () => {
    const lock = JSON.parse(fs.readFileSync(LOCKFILE_PATH, 'utf8')) as Record<string, { hash: string }>;
    const entry = buildPromptProvenance(ACTIVE_CHARACTER_SHEET_PROMPT, 'gemini-2.5-flash', 'character-analyze');

    expect(entry.promptHash).toBe(lock[ACTIVE_CHARACTER_SHEET_PROMPT.id].hash);
  });

  it('reports the resolved model, not the template default', () => {
    // Routes hardcode a model in `params` that need not match the template's
    // declared one. Recording the declared default would make the ledger lie
    // about which model produced the artifact — same rule as the backend's
    // resolved_model (#716).
    const entry = buildPromptProvenance(ACTIVE_CHARACTER_SHEET_PROMPT, 'some-other-model', 'character-analyze');

    expect(entry.promptModel).toBe('some-other-model');
    expect(entry.promptModel).not.toBe(ACTIVE_CHARACTER_SHEET_PROMPT.model);
  });

  it('builds a flat id@version stamp for array-free equality queries', () => {
    const entry = buildPromptProvenance({ id: 'example-v1', version: '2.0.0' }, 'm', 'stage');

    expect(entry.promptStamp).toBe('example-v1@2.0.0');
  });

  it('omits the hash rather than throwing for an unregistered template', () => {
    // A template missing from the lockfile is a #715 guard failure. It must not
    // take a generation down with it.
    const entry = buildPromptProvenance({ id: 'not-in-lockfile', version: '1.0.0' }, 'm', 'stage');

    expect(entry.promptHash).toBeUndefined();
    expect(entry.promptStamp).toBe('not-in-lockfile@1.0.0');
  });

  it('has no undefined-valued keys — Firestore rejects those', () => {
    const entry = buildPromptProvenance({ id: 'not-in-lockfile', version: '1.0.0' }, 'm', 'stage');

    expect(Object.values(entry).every((v) => v !== undefined)).toBe(true);
  });
});
