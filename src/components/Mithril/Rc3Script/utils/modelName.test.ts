import { describe, expect, it } from 'vitest';
import { formatModelName } from './modelName';

describe('formatModelName', () => {
  it('capitalises words and keeps dotted versions', () => {
    expect(formatModelName('gemini-3.8-flash')).toBe('Gemini 3.8 Flash');
    expect(formatModelName('gemini-3.5-flash-lite')).toBe('Gemini 3.5 Flash Lite');
  });

  it('joins split version numbers with a dot', () => {
    expect(formatModelName('claude-sonnet-5-5')).toBe('Claude Sonnet 5.5');
    expect(formatModelName('gpt-5.6-terra')).toBe('Gpt 5.6 Terra');
  });
});
