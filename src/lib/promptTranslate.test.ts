import { describe, expect, it } from 'vitest';
import {
  containsHangul,
  collectVerbatimTokens,
  maskVerbatimTokens,
  restoreVerbatimTokens,
  type PromptTranslateGlossary,
} from './promptTranslate';

describe('containsHangul', () => {
  it('detects Korean characters', () => {
    expect(containsHangul('한여름이 걷는다')).toBe(true);
    expect(containsHangul('mixed 한글 and english')).toBe(true);
  });

  it('returns false for English-only text', () => {
    expect(containsHangul('A wide establishing shot of the city at dawn.')).toBe(false);
    expect(containsHangul('C_ELISA_BEFORE_30 walks into frame.')).toBe(false);
    expect(containsHangul('')).toBe(false);
  });
});

describe('collectVerbatimTokens', () => {
  const glossary: PromptTranslateGlossary = [
    {
      name: '한여름',
      variants: [{ id: 'C_HANYEOREUM_ORIGINAL_YOUNG' }, { id: 'C_ELISA_BEFORE_30' }],
    },
    {
      name: 'Elisa',
      variants: [{ id: 'L_CASTLE' }],
    },
  ];

  it('collects every entity name and variant id, deduped and sorted longest-first', () => {
    const tokens = collectVerbatimTokens(glossary);
    expect(tokens).toContain('한여름');
    expect(tokens).toContain('C_HANYEOREUM_ORIGINAL_YOUNG');
    expect(tokens).toContain('C_ELISA_BEFORE_30');
    expect(tokens).toContain('Elisa');
    expect(tokens).toContain('L_CASTLE');

    for (let i = 1; i < tokens.length; i++) {
      expect(tokens[i - 1].length).toBeGreaterThanOrEqual(tokens[i].length);
    }
  });

  it('handles null/undefined glossary', () => {
    expect(collectVerbatimTokens(null)).toEqual([]);
    expect(collectVerbatimTokens(undefined)).toEqual([]);
  });
});

describe('maskVerbatimTokens / restoreVerbatimTokens', () => {
  it('round-trips a glossary ID byte-identical, including variant suffixes', () => {
    const tokens = collectVerbatimTokens([
      { name: '한여름', variants: [{ id: 'C_ELISA_BEFORE_30' }] },
    ]);
    const text = 'C_ELISA_BEFORE_30 stands near the window, background 3-2.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    expect(masked).not.toContain('C_ELISA_BEFORE_30');
    expect(masked).toMatch(/⟦TOK\d+⟧/);

    // Simulate the LLM round-trip: only the masked text passes through.
    const restored = restoreVerbatimTokens(masked, placeholders);
    expect(restored).toBe(text);
  });

  it('keeps a character name verbatim in Korean through mask -> restore', () => {
    const tokens = collectVerbatimTokens([
      { name: '한여름', variants: [{ id: 'C_HANYEOREUM_ORIGINAL_YOUNG' }] },
    ]);
    const text = '한여름 walks into the room wearing C_HANYEOREUM_ORIGINAL_YOUNG outfit.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    expect(masked).not.toContain('한여름');
    expect(masked).not.toContain('C_HANYEOREUM_ORIGINAL_YOUNG');

    const restored = restoreVerbatimTokens(masked, placeholders);
    expect(restored).toBe(text);
    expect(restored).toContain('한여름');
  });

  it('does not partially mask a shorter token overlapping a longer one', () => {
    const tokens = collectVerbatimTokens([
      {
        name: 'x',
        variants: [{ id: 'C_ELISA' }, { id: 'C_ELISA_BEFORE_30' }],
      },
    ]);
    const text = 'C_ELISA_BEFORE_30 enters.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);
    const restored = restoreVerbatimTokens(masked, placeholders);
    expect(restored).toBe(text);
  });

  it('is a no-op round-trip when no tokens are present', () => {
    const text = 'A cinematic wide shot with no glossary tokens at all.';
    const { masked, placeholders } = maskVerbatimTokens(text, []);
    expect(masked).toBe(text);
    expect(placeholders.size).toBe(0);
    expect(restoreVerbatimTokens(masked, placeholders)).toBe(text);
  });
});
