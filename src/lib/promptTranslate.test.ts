import { describe, expect, it } from 'vitest';
import {
  containsHangul,
  isPredominantlyKorean,
  collectVerbatimTokens,
  collectBackgroundIdTokens,
  buildTokenList,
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

describe('isPredominantlyKorean', () => {
  it('is false for an English template with interpolated Korean fragments', () => {
    // The shape that broke the reading layer: a built design-sheet prompt whose
    // only Korean is the character description and the genre label.
    const prompt =
      '2d anime character reference panels for "C_AREN_YOUNG", drawn on one ' +
      'continuous unbroken mid-grey page. Label every panel in English only. ' +
      '검은색 여행자 로브를 깊게 눌러쓴 젊은 여행자. 서양 판타지.';
    expect(containsHangul(prompt)).toBe(true);
    expect(isPredominantlyKorean(prompt)).toBe(false);
  });

  it('is true for text a director actually wrote in Korean', () => {
    expect(isPredominantlyKorean('검은 로브를 입은 젊은 여행자, 정면과 측면 turnaround')).toBe(true);
  });

  it('is false without any Hangul', () => {
    expect(isPredominantlyKorean('A wide establishing shot of the city at dawn.')).toBe(false);
    expect(isPredominantlyKorean('')).toBe(false);
  });

  it('ignores digits and punctuation, which carry no script signal', () => {
    expect(isPredominantlyKorean('한여름 (1-2), 30%!')).toBe(true);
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

describe('collectBackgroundIdTokens', () => {
  it('collects N-M ids and dedupes them', () => {
    expect(collectBackgroundIdTokens('background 3-2, then 3-2 again, then 12-4.')).toEqual([
      '3-2',
      '12-4',
    ]);
  });

  it('ignores digit runs embedded in words or longer dash chains', () => {
    expect(collectBackgroundIdTokens('shot A3-2B at 2026-08-25')).toEqual([]);
    expect(collectBackgroundIdTokens('no ids here at all')).toEqual([]);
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

  it('does not mask a name occurring inside a longer Korean word', () => {
    const tokens = collectVerbatimTokens([{ name: '한여', variants: [] }]);
    // `한여름` contains `한여`; masking it would strand `름` for the model to
    // translate around.
    const text = '한여름이 창가에 선다.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    expect(masked).toBe(text);
    expect(placeholders.size).toBe(0);
  });

  it('masks a Korean name that carries a particle', () => {
    const tokens = collectVerbatimTokens([{ name: '한여름', variants: [] }]);
    const text = '한여름이 창가에 선다.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    // The particle stays outside the placeholder and is translated normally.
    expect(masked).not.toContain('한여름');
    expect(masked).toContain('이 창가에');
    expect(restoreVerbatimTokens(masked, placeholders)).toBe(text);
  });

  it('skips single-syllable Hangul names as unmaskable', () => {
    const tokens = collectVerbatimTokens([{ name: '비', variants: [] }]);
    const text = '그녀의 비밀이 드러난다.';
    const { masked, placeholders, skipped } = maskVerbatimTokens(text, tokens);

    expect(masked).toBe(text);
    expect(placeholders.size).toBe(0);
    expect(skipped).toContain('비');
  });

  it('does not mask a Latin name occurring inside a longer word', () => {
    const tokens = collectVerbatimTokens([{ name: 'Elisa', variants: [] }]);
    const text = 'Elisabeth turns away from the window.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    expect(masked).toBe(text);
    expect(placeholders.size).toBe(0);
  });

  it('masks a bare variant id inside its prefixed form and restores it exactly', () => {
    // Variant ids are stored bare (`ELISA_BEFORE_30`) while prompt text
    // carries the prefixed form — the tail masks, and the prefix survives
    // because the token is restored byte-identical.
    const tokens = collectVerbatimTokens([
      { name: 'x', variants: [{ id: 'ELISA_BEFORE_30' }] },
    ]);
    const text = 'C_ELISA_BEFORE_30 stands near the window.';
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    expect(masked).not.toContain('ELISA_BEFORE_30');
    expect(restoreVerbatimTokens(masked, placeholders)).toBe(text);
  });

  it('masks a background id found in the text and restores it exactly', () => {
    const text = '한여름이 background 3-2 앞에 선다.';
    const tokens = buildTokenList([{ name: '한여름', variants: [] }], text);
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    expect(masked).not.toContain('3-2');
    expect(restoreVerbatimTokens(masked, placeholders)).toBe(text);
  });

  it('is a no-op round-trip when no tokens are present', () => {
    const text = 'A cinematic wide shot with no glossary tokens at all.';
    const { masked, placeholders } = maskVerbatimTokens(text, []);
    expect(masked).toBe(text);
    expect(placeholders.size).toBe(0);
    expect(restoreVerbatimTokens(masked, placeholders)).toBe(text);
  });
});
