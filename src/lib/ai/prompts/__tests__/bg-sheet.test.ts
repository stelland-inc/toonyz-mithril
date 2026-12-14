import { describe, expect, it } from 'vitest';
import { rc3BackgroundSetV1 } from '../bg-sheet';
import { promptTranslateV1 } from '../prompt-translate';

describe('rc3BackgroundSetV1 (#1121 R1)', () => {
  const description = 'A downtown cafe with ivy, where Suah drank coffee.';
  const out = rc3BackgroundSetV1.render({ description });

  it('has its id, version and the translate model', () => {
    expect(rc3BackgroundSetV1.id).toBe('rc3-background-set-v1');
    expect(rc3BackgroundSetV1.version).toBe('1.0.0');
    expect(rc3BackgroundSetV1.model).toBe(promptTranslateV1.model);
  });

  it('contains the description, last and fenced', () => {
    expect(out).toContain(`Description:\n"""\n${description}\n"""`);
    expect(out.trimEnd().endsWith('"""')).toBe(true);
  });

  it('states keep, drop and end rules in that order, with the limits and the JSON shape', () => {
    const keep = out.indexOf('KEEP:');
    const drop = out.indexOf('DROP:');
    const end = out.indexOf('END with');
    expect(keep).toBeGreaterThan(-1);
    expect(drop).toBeGreaterThan(keep);
    expect(end).toBeGreaterThan(drop);
    expect(out).toContain('80 words');
    expect(out).toContain('no lists');
    expect(out).toContain('{"en": "...", "ko": "..."}');
    expect(out).toContain('empty');
  });
});
