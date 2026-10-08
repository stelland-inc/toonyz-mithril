import { describe, expect, it } from 'vitest';

import {
  STYLE_LOCK_MAX_CHARS,
  appendStyleLock,
  hashSourceText,
  normalizeStyleLock,
} from '../styleLock';
import { characterMasterSheetV1, characterStyleLockV1 } from '../prompts/character-sheet';

describe('appendStyleLock', () => {
  it('returns the prompt untouched when there is no style lock', () => {
    expect(appendStyleLock('base prompt')).toBe('base prompt');
    expect(appendStyleLock('base prompt', '   ')).toBe('base prompt');
    expect(appendStyleLock('base prompt', null)).toBe('base prompt');
  });

  it('appends the rules after the original prompt', () => {
    const out = appendStyleLock('base prompt', 'Joseon-era hanbok; no modern items');
    expect(out.startsWith('base prompt')).toBe(true);
    expect(out).toContain('STYLE LOCK');
    expect(out).toContain('Joseon-era hanbok; no modern items');
  });

  it('flows through the master sheet template details', () => {
    const details = appendStyleLock('Name: Hana', 'gritty cyberpunk, neon-lit');
    const rendered = characterMasterSheetV1.render({ characterName: 'Hana', characterDetails: details });
    expect(rendered).toContain('gritty cyberpunk, neon-lit');
  });
});

describe('normalizeStyleLock', () => {
  it('drops non-strings and strips code fences', () => {
    expect(normalizeStyleLock(undefined)).toBe('');
    expect(normalizeStyleLock(42)).toBe('');
    expect(normalizeStyleLock('```\nrule\n```')).toBe('rule');
  });

  it('clamps overlong output', () => {
    expect(normalizeStyleLock('x'.repeat(STYLE_LOCK_MAX_CHARS + 500)).length).toBe(STYLE_LOCK_MAX_CHARS);
  });
});

describe('hashSourceText', () => {
  it('is stable and sensitive to text changes', () => {
    expect(hashSourceText('abc')).toBe(hashSourceText('abc'));
    expect(hashSourceText('abc')).not.toBe(hashSourceText('abd'));
  });
});

describe('characterStyleLockV1', () => {
  it('embeds the story text and asks for rules, not a summary', () => {
    const rendered = characterStyleLockV1.render({ text: 'Once upon a time in Hanyang' });
    expect(rendered).toContain('Once upon a time in Hanyang');
    expect(rendered.toLowerCase()).toContain('rules');
  });
});
