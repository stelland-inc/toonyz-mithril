import { describe, expect, it } from 'vitest';

import { buildCharacterIdentitySheetPrompt } from '@/components/Mithril/PropDesigner/types';
import {
  fetchRc3Identity, isFaceHidden, variantAnchor, variantAnchorDetails, withoutVariantSentence,
  type Rc3IdentityList,
} from './rc3Identity';

const list = (usable: boolean, ageNote = ''): Rc3IdentityList => ({
  rows: [
    {
      entityId: 'C_NARIN',
      name: 'C_NARIN',
      sheetImageRef: 'https://cdn/narin-sheet.png',
      crops: { key: 'k', status: 'auto', crops: { face: 'https://cdn/narin-face.png', body: 'https://cdn/narin-body.png' } },
      usable,
      record: null,
    },
  ],
  records: { C_NARIN_CHILD: { inheritsFrom: 'C_NARIN', ageNote, constraints: [] } },
  findings: [],
});

describe('variantAnchor (audit P1.3, VIS-08)', () => {
  it("anchors a variant on its base character's face crop and keeps the colours", () => {
    const anchor = variantAnchor('C_NARIN_CHILD', list(true, 'aged about 8'), { C_NARIN: 'Narin' });
    expect(anchor?.imageUrl).toBe('https://cdn/narin-face.png');
    expect(anchor?.sentence).toBe(
      "This is the same person as Narin, aged about 8. Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes."
    );
  });

  it('falls back to the base sheet when its crops are not usable', () => {
    const anchor = variantAnchor('C_NARIN_CHILD', list(false), {});
    expect(anchor?.imageUrl).toBe('https://cdn/narin-sheet.png');
    expect(anchor?.sentence).toContain('the same person as C_NARIN at another age.');
  });

  it('is null for a character that is not a variant or whose base has no sheet', () => {
    expect(variantAnchor('C_NARIN', list(true), {})).toBeNull();
    expect(variantAnchor('C_NARIN_CHILD', { ...list(true), rows: [] }, {})).toBeNull();
    expect(variantAnchor('C_NARIN_CHILD', null, {})).toBeNull();
  });
});

describe('isFaceHidden', () => {
  it('reads the source constraint', () => {
    expect(isFaceHidden({ inheritsFrom: null, ageNote: '', constraints: [{ kind: 'face_hidden' }] })).toBe(true);
    expect(isFaceHidden({ inheritsFrom: null, ageNote: '', constraints: [] })).toBe(false);
    expect(isFaceHidden(null)).toBe(false);
  });
});

describe('text-free sheet prompt (audit P1.3, VIS-04)', () => {
  const args = { name: 'Narin', description: 'A girl.', genre: 'drama' };

  it('drops the printed labels and the DO NOT CHANGE list', () => {
    const prompt = buildCharacterIdentitySheetPrompt({ ...args, textFree: true });
    expect(prompt).not.toMatch(/DO NOT CHANGE|Label every panel/);
    expect(prompt).toContain('The page holds only the drawn panels.');
  });

  it('is unchanged without the switch', () => {
    const prompt = buildCharacterIdentitySheetPrompt(args);
    expect(prompt).toContain('Label every panel in English only. In the top-right corner, print the words DO NOT CHANGE');
  });
});

describe('CC-12: a variant anchored on its approved record (the server age switch)', () => {
  const base = (sharedAnchors: string[], faceUrl: string | null = 'https://cdn/eunho-adult-face.png') => ({
    baseId: 'C_EUNHO', recordKey: 'chr_eunho', stateKey: 'st_child', baseState: 'st_adult', sharedAnchors, faceUrl,
  });
  const withBases = (variantBases: Rc3IdentityList['variantBases'], records: Rc3IdentityList['records'] = {}) =>
    ({ ...list(true), records, variantBases }) as Rc3IdentityList;

  it("anchors on the base state's approved face crop, never inheritsFrom", () => {
    const records = { C_EUNHO_CHILD: { inheritsFrom: 'C_NARIN', ageNote: 'aged about 8', constraints: [] } };
    const anchor = variantAnchorDetails('C_EUNHO_CHILD',
      withBases({ C_EUNHO_CHILD: base(['eyes', 'skin', 'face', 'hairColour']) }, records), { C_EUNHO: 'Baek Eunho' });
    expect(anchor).toEqual({
      baseId: 'C_EUNHO', baseName: 'Baek Eunho', imageUrl: 'https://cdn/eunho-adult-face.png', source: 'face',
      sentence: "This is the same person as Baek Eunho, aged about 8. Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes.",
    });
  });

  it('keeps no hair colour when the record says the age changes it', () => {
    const anchor = variantAnchor('C_EUNHO_CHILD', withBases({ C_EUNHO_CHILD: base(['eyes', 'skin', 'face']) }), {});
    expect(anchor?.sentence).toBe(
      "This is the same person as Eunho at another age. Keep the identity anchor's eye colour and face shape; change only what the age changes."
    );
    expect(withoutVariantSentence(`A PROMPT. ${anchor?.sentence}`)).toBe('A PROMPT.');
  });

  it('has no anchor for an ID that is not a variant, or a base with no approved face, even when inheritsFrom says so', () => {
    const linked = { C_NARIN_CHILD: { inheritsFrom: 'C_NARIN', ageNote: '', constraints: [] } };
    expect(variantAnchor('C_NARIN_CHILD', withBases({}, linked), {})).toBeNull();
    expect(variantAnchor('C_EUNHO_CHILD', withBases({ C_EUNHO_CHILD: base(['eyes'], null) }), {})).toBeNull();
  });

  it('asks for the run only when one is given', async () => {
    const seen: string[] = [];
    const real = globalThis.fetch;
    globalThis.fetch = (async (url: string) => {
      seen.push(url);
      return new Response(JSON.stringify({ rows: [], records: {}, findings: [] }), { status: 200 });
    }) as typeof fetch;
    try {
      await fetchRc3Identity('p 1');
      await fetchRc3Identity('p 1', 'run 7');
    } finally {
      globalThis.fetch = real;
    }
    expect(seen.map((u) => u.slice(u.indexOf('?')))).toEqual(['?projectId=p%201', '?projectId=p%201&runId=run%207']);
  });
});
