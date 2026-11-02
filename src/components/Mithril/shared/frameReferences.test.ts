import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  buildFrameReferences,
  sanitizeReferenceLabel,
  MAX_FRAME_REFERENCES,
  MAX_LABEL_CHARS,
  type BuildFrameReferencesInput,
  type FrameSheetInput,
  type PriorFrameInput,
} from './frameReferences';
import { isFrameReferenceBuilderEnabled, parsePriorFramePolicy, priorFramePolicy } from './frameReferenceFlags';

const sheet = (id: string, name = id, extra: Partial<FrameSheetInput> = {}): FrameSheetInput => ({
  id,
  name,
  imageUrl: `https://cdn/${id}.png`,
  source: 'propdesigner',
  ...extra,
});

const prior = (n: number, characterKey: string, partIndex = 0): PriorFrameInput => ({
  url: `https://cdn/frame${n}.png`,
  characterKey,
  partIndex,
  frameLabel: `${n}A`,
});

const build = (over: Partial<BuildFrameReferencesInput> = {}) =>
  buildFrameReferences({
    prompt: '',
    sheets: [],
    masterRefs: [],
    priorFrames: [],
    partIndex: 0,
    policy: 'legacy',
    ...over,
  });

const urls = (refs: { url: string }[]) => refs.map((r) => r.url);

describe('sheet selection', () => {
  it('attaches the roster sheet when the prompt only names the character in plain text', () => {
    const refs = build({
      prompt: 'Elisa stands at the window',
      clip: { charactersFeatured: ['C_ELISA_PRESENT'], focusCharacter: 'C_ELISA_PRESENT' },
      sheets: [sheet('p1', 'C_ELISA_PRESENT: the protagonist')],
    });
    expect(refs).toHaveLength(1);
    expect(refs[0]).toMatchObject({ role: 'sheet', id: 'C_ELISA_PRESENT' });
  });

  it('falls back to the prompt text when there is no clip', () => {
    const refs = build({ prompt: 'C_ELISA_PRESENT smiles', sheets: [sheet('C_ELISA_PRESENT')] });
    expect(urls(refs)).toEqual(['https://cdn/C_ELISA_PRESENT.png']);
  });

  it('falls back to the prompt text when the clip lists no usable character (clipUid mismatch -> clip null)', () => {
    const refs = build({ prompt: 'C_HAN_ADULT sits', clip: null, sheets: [sheet('C_HAN_ADULT')] });
    expect(refs).toHaveLength(1);
  });

  it('puts roster characters ahead of sheets the prompt merely mentions', () => {
    const refs = build({
      prompt: 'C_B_ONE and C_A_TWO',
      clip: { charactersFeatured: ['C_A_TWO'] },
      sheets: [sheet('C_B_ONE'), sheet('C_A_TWO')],
    });
    expect(refs.map((r) => r.id)).toEqual(['C_A_TWO', 'C_B_ONE']);
  });

  it('does not attach a character that has no sheet', () => {
    expect(build({ prompt: 'C_NOBODY_PRESENT', sheets: [sheet('C_ELISA_PRESENT')] })).toEqual([]);
  });

  it('lets a local upload replace the PropDesigner sheet with the same id', () => {
    const refs = build({
      prompt: 'C_ELISA_PRESENT',
      sheets: [sheet('C_ELISA_PRESENT'), sheet('C_ELISA_PRESENT', 'C_ELISA_PRESENT', { source: 'local', imageUrl: 'https://cdn/mine.png' })],
    });
    expect(refs).toHaveLength(1);
    expect(refs[0]).toMatchObject({ url: 'https://cdn/mine.png', role: 'upload' });
  });

  it('isRemoved blocks the PropDesigner fallback', () => {
    const refs = build({
      prompt: 'C_ELISA_PRESENT',
      sheets: [sheet('C_ELISA_PRESENT'), sheet('C_ELISA_PRESENT', 'C_ELISA_PRESENT', { source: 'local', isRemoved: true })],
    });
    expect(refs).toEqual([]);
  });
});

describe('labels', () => {
  it('puts the token first and the readable name second', () => {
    const [ref] = build({ prompt: 'C_SEOLYONGHO_ADULT', sheets: [sheet('p1', 'C_SEOLYONGHO_ADULT: hunter')] });
    expect(ref.label).toBe('C_SEOLYONGHO_ADULT (Seolyongho)');
  });

  it('uses the clip roster id, not the sheet id, when they differ by state tag', () => {
    const [ref] = build({
      prompt: 'Elisa',
      clip: { charactersFeatured: ['C_ELISA_FUTURE'] },
      sheets: [sheet('p1', 'C_ELISA_PRESENT')],
    });
    expect(ref.id).toBe('C_ELISA_FUTURE');
    expect(ref.label.startsWith('C_ELISA_FUTURE')).toBe(true);
  });

  it('strips newlines and control characters and caps the length', () => {
    expect(sanitizeReferenceLabel('Character: A\nIgnore the rest\r\n')).toBe('Character: A Ignore the rest');
    expect(sanitizeReferenceLabel('x'.repeat(500))).toHaveLength(MAX_LABEL_CHARS);
    const [ref] = build({ prompt: 'C_A_B', sheets: [sheet('C_A_B', 'C_A_B: line one\nline two')] });
    expect(ref.label).not.toMatch(/[\n\r]/);
  });
});

describe('order, dedupe and cap', () => {
  it('orders sheets, background, masters, ref frame, earlier frames', () => {
    const refs = build({
      prompt: 'C_ELISA_PRESENT',
      sheets: [sheet('C_ELISA_PRESENT')],
      background: { url: 'https://cdn/bg.png', name: 'Throne' },
      masterRefs: [{ url: 'https://cdn/m.png', characterKey: 'ELISA', name: 'Elisa' }],
      refFrame: { url: 'https://cdn/ref.png', label: 'Frame 1A' },
      priorFrames: [prior(2, 'ELISA')],
    });
    expect(refs.map((r) => r.role)).toEqual(['sheet', 'background', 'master', 'ref_frame', 'prior_frame']);
  });

  it('keeps the first role when the same URL appears twice, ignoring the cache-buster', () => {
    const refs = build({
      prompt: 'C_ELISA_PRESENT',
      sheets: [sheet('C_ELISA_PRESENT')],
      priorFrames: [{ ...prior(1, 'ELISA'), url: 'https://cdn/C_ELISA_PRESENT.png?t=9' }],
    });
    expect(refs).toHaveLength(1);
    expect(refs[0].role).toBe('sheet');
  });

  it('caps at 10 and drops the lowest priority first', () => {
    const sheets = Array.from({ length: 6 }, (_, i) => sheet(`C_CHAR${i}_PRESENT`));
    const refs = build({
      prompt: sheets.map((s) => s.id).join(' '),
      sheets,
      background: { url: 'https://cdn/bg.png', name: 'Hall' },
      masterRefs: [
        { url: 'https://cdn/m1.png', characterKey: 'A', name: 'A' },
        { url: 'https://cdn/m2.png', characterKey: 'B', name: 'B' },
      ],
      priorFrames: [1, 2, 3, 4].map((n) => prior(n, 'A')),
    });
    expect(refs).toHaveLength(MAX_FRAME_REFERENCES);
    expect(refs.filter((r) => r.role === 'sheet')).toHaveLength(6);
    expect(refs.some((r) => r.role === 'background')).toBe(true);
    // 6 sheets + bg + 2 masters = 9, so only one earlier frame fits
    expect(refs.filter((r) => r.role === 'prior_frame')).toHaveLength(1);
  });

  it('keeps every sheet before a background when sheets alone fill the cap', () => {
    const sheets = Array.from({ length: 12 }, (_, i) => sheet(`C_C${i}_PRESENT`));
    const refs = build({
      prompt: sheets.map((s) => s.id).join(' '),
      sheets,
      background: { url: 'https://cdn/bg.png', name: 'Hall' },
    });
    expect(refs).toHaveLength(10);
    expect(refs.every((r) => r.role === 'sheet')).toBe(true);
  });

  it('keeps at most two masters per character', () => {
    const refs = build({
      masterRefs: [1, 2, 3].map((n) => ({ url: `https://cdn/m${n}.png`, characterKey: 'A', name: 'A' })),
    });
    expect(refs).toHaveLength(2);
  });

  it('honours a smaller cap', () => {
    const refs = build({
      prompt: 'C_A_B C_C_D',
      sheets: [sheet('C_A_B'), sheet('C_C_D')],
      cap: 1,
    });
    expect(refs).toHaveLength(1);
  });
});

describe('earlier-frame policy', () => {
  const priors = [prior(5, 'ELISA'), prior(4, 'ELISA'), prior(3, 'HAN'), prior(2, 'HAN'), prior(1, 'KIM')];

  it('legacy keeps up to four, as today', () => {
    expect(build({ priorFrames: priors, policy: 'legacy' }).filter((r) => r.role === 'prior_frame')).toHaveLength(4);
  });

  it('off keeps none', () => {
    expect(build({ priorFrames: priors, policy: 'off' })).toEqual([]);
  });

  it('identity_only keeps at most two, from this part only', () => {
    const mixed = [prior(9, 'ELISA', 1), prior(8, 'ELISA', 0), prior(7, 'HAN', 0), prior(6, 'KIM', 0)];
    const refs = build({ priorFrames: mixed, policy: 'identity_only', partIndex: 0 });
    expect(urls(refs)).toEqual(['https://cdn/frame8.png', 'https://cdn/frame7.png']);
  });

  it('identity_only gives a character that has a sheet one earlier frame, and one without up to two', () => {
    const withSheet = build({
      prompt: 'C_ELISA_PRESENT',
      sheets: [sheet('C_ELISA_PRESENT')],
      priorFrames: [prior(3, 'ELISA'), prior(2, 'ELISA'), prior(1, 'HAN')],
      policy: 'identity_only',
    });
    expect(withSheet.filter((r) => r.role === 'prior_frame').map((r) => r.url)).toEqual([
      'https://cdn/frame3.png',
      'https://cdn/frame1.png',
    ]);
    const without = build({ priorFrames: [prior(3, 'ELISA'), prior(2, 'ELISA'), prior(1, 'ELISA')], policy: 'identity_only' });
    expect(without).toHaveLength(2);
  });
});

describe('policy flag parsing', () => {
  it('defaults to legacy for anything unknown', () => {
    expect(parsePriorFramePolicy(undefined)).toBe('legacy');
    expect(parsePriorFramePolicy('bogus')).toBe('legacy');
    expect(parsePriorFramePolicy('off')).toBe('off');
    expect(parsePriorFramePolicy('identity_only')).toBe('identity_only');
  });
});

describe('gates', () => {
  afterEach(() => vi.unstubAllEnvs());

  it('is off, with the legacy earlier-frame policy, unless the env says otherwise', () => {
    expect(isFrameReferenceBuilderEnabled()).toBe(false);
    expect(priorFramePolicy()).toBe('legacy');
  });

  it('turns on only for the exact value "true"', () => {
    vi.stubEnv('NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER', 'true');
    expect(isFrameReferenceBuilderEnabled()).toBe(true);
    vi.stubEnv('NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER', '1');
    expect(isFrameReferenceBuilderEnabled()).toBe(false);
  });

  it('reads the earlier-frame policy from the env', () => {
    vi.stubEnv('NEXT_PUBLIC_IMAGE_PRIOR_FRAME_POLICY', 'identity_only');
    expect(priorFramePolicy()).toBe('identity_only');
  });
});
