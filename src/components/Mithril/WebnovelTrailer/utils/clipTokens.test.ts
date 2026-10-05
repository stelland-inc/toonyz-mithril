import { describe, it, expect } from 'vitest';
import { clipTokenText, clipTokens } from './clipTokens';

describe('clipTokenText', () => {
  it('collects every variant prompt, the dialogue and the video prompt', () => {
    const text = clipTokenText(
      { imagePromptA: 'Close-up of a spearhead.', imagePromptB: 'C_설용호_ADULT screams.', dialogue: 'C_신지현[공포](안 돼)' },
      'Action: he strikes I_진홍빛_바위_심장.',
    );
    expect(clipTokens(text, 'C')).toEqual(['C_설용호_ADULT', 'C_신지현']);
    expect(clipTokens(text, 'I')).toEqual(['I_진홍빛_바위_심장']);
  });

  it('finds a character that only a later variant names (the A prompt has none)', () => {
    const text = clipTokenText({ imagePromptA: 'Extreme close-up of a broken spearhead.', imagePromptC: 'Over the shoulder of C_설용호_ADULT.' });
    expect(clipTokens(text, 'C')).toEqual(['C_설용호_ADULT']);
  });

  it('skips empty parts and reports each token once', () => {
    const text = clipTokenText({ imagePromptA: '', imagePromptB: null, story: 'C_가 and C_가 again' });
    expect(clipTokens(text, 'C')).toEqual(['C_가']);
  });

  it('does not read a token out of the middle of a word', () => {
    expect(clipTokens('ABC_def and xI_foo', 'C')).toEqual([]);
    expect(clipTokens('ABC_def and xI_foo', 'I')).toEqual([]);
  });
});
