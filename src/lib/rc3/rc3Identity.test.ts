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

describe('#1097 D14: a variant whose face is hidden', () => {
  const hidden = (usable: boolean, torso = true): Rc3IdentityList => {
    const l = list(usable, 'aged about 8');
    const crops = { face: 'https://cdn/narin-face.png', body: 'https://cdn/narin-body.png', ...(torso ? { torso: 'https://cdn/narin-torso.png' } : {}) };
    return {
      ...l,
      rows: [{ ...l.rows[0], crops: { key: 'k', status: 'auto', crops } }],
      records: { C_NARIN_CHILD: { inheritsFrom: 'C_NARIN', ageNote: 'aged about 8', constraints: [{ kind: 'face_hidden' }] } },
    };
  };
  const SENTENCE =
    "This is the same person as Narin, aged about 8. Keep the identity anchor's hair colour and build; take nothing of its face; change only what the age changes.";

  it("is anchored on the base's neck-down crop, never its face, and keeps hair colour and build only", () => {
    const anchor = variantAnchorDetails('C_NARIN_CHILD', hidden(true), { C_NARIN: 'Narin' });
    expect(anchor?.imageUrl).toBe('https://cdn/narin-torso.png');
    expect(anchor?.source).toBe('torso');
    expect(anchor?.sentence).toBe(SENTENCE);
  });

  it('falls back to the sheet, with the same sentence, when there is no usable neck-down crop', () => {
    for (const l of [hidden(false), hidden(true, false)]) {
      const anchor = variantAnchorDetails('C_NARIN_CHILD', l, { C_NARIN: 'Narin' });
      expect(anchor?.imageUrl).toBe('https://cdn/narin-sheet.png');
      expect(anchor?.source).toBe('sheet');
      expect(anchor?.sentence).toBe(SENTENCE);
    }
  });

  it('a variant that is not face-hidden is unchanged', () => {
    const anchor = variantAnchorDetails('C_NARIN_CHILD', list(true, 'aged about 8'), { C_NARIN: 'Narin' });
    expect(anchor?.source).toBe('face');
    expect(anchor?.imageUrl).toBe('https://cdn/narin-face.png');
  });

  it('withoutVariantSentence removes either sentence, however many times it was stored', () => {
    const shown = variantAnchor('C_NARIN_CHILD', list(true, 'aged about 8'), { C_NARIN: 'Narin' })!.sentence;
    expect(withoutVariantSentence(`Own words. ${SENTENCE}`)).toBe('Own words.');
    expect(withoutVariantSentence(`Own words. ${shown} ${SENTENCE}`)).toBe('Own words.');
    expect(withoutVariantSentence(`Own words. ${SENTENCE} ${SENTENCE}`)).toBe('Own words.');
    expect(withoutVariantSentence('Own words.')).toBe('Own words.');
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

  describe('D-1 (#1097 D14 under the switch): a variant whose face is hidden', () => {
    const HIDDEN = [{ kind: 'face_hidden' as const }];
    const eunho = (usable = true, torso: string | null = 'https://cdn/eunho-adult-torso.png') => ({
      entityId: 'C_EUNHO',
      name: 'C_EUNHO',
      sheetImageRef: 'https://cdn/eunho-adult-sheet.png',
      crops: {
        key: 'k', status: 'approved' as const,
        crops: { face: 'https://cdn/eunho-adult-face-row.png', body: 'https://cdn/eunho-adult-body.png', ...(torso ? { torso } : {}) },
      },
      usable,
      record: null,
    });
    const hiddenList = (row = eunho(), shared = ['eyes', 'skin', 'face', 'hairColour'], faceUrl: string | null = 'https://cdn/eunho-adult-face.png') =>
      ({
        ...list(true),
        rows: [...list(true).rows, ...(row ? [row] : [])],
        records: { C_EUNHO_CHILD: { inheritsFrom: null, ageNote: 'aged about 8', constraints: HIDDEN } },
        variantBases: { C_EUNHO_CHILD: base(shared, faceUrl) },
      }) as Rc3IdentityList;
    const SENTENCE =
      "This is the same person as Baek Eunho, aged about 8. Keep the identity anchor's hair colour and build; take nothing of its face; change only what the age changes.";

    it("is anchored on the record base's neck-down crop with the face-hidden sentence, never its face", () => {
      const anchor = variantAnchorDetails('C_EUNHO_CHILD', hiddenList(), { C_EUNHO: 'Baek Eunho' });
      expect(anchor).toEqual({
        baseId: 'C_EUNHO', baseName: 'Baek Eunho', imageUrl: 'https://cdn/eunho-adult-torso.png', source: 'torso',
        sentence: SENTENCE,
      });
    });

    it('needs no approved face: the anchor never uses it', () => {
      const anchor = variantAnchorDetails('C_EUNHO_CHILD', hiddenList(eunho(), undefined, null), { C_EUNHO: 'Baek Eunho' });
      expect(anchor?.imageUrl).toBe('https://cdn/eunho-adult-torso.png');
      expect(anchor?.source).toBe('torso');
    });

    it("falls back to the base's sheet, with the same sentence, when there is no usable neck-down crop", () => {
      for (const row of [eunho(false), eunho(true, null)]) {
        const anchor = variantAnchorDetails('C_EUNHO_CHILD', hiddenList(row), { C_EUNHO: 'Baek Eunho' });
        expect(anchor?.imageUrl).toBe('https://cdn/eunho-adult-sheet.png');
        expect(anchor?.source).toBe('sheet');
        expect(anchor?.sentence).toBe(SENTENCE);
      }
    });

    it('has no anchor when the base has no drawn row, never the face', () => {
      expect(variantAnchorDetails('C_EUNHO_CHILD', hiddenList(null as never), {})).toBeNull();
      expect(variantAnchorDetails('C_EUNHO_CHILD', hiddenList({ ...eunho(false), sheetImageRef: '' }), {})).toBeNull();
    });

    it('keeps build only when the record says the age changes the hair colour', () => {
      const anchor = variantAnchorDetails('C_EUNHO_CHILD', hiddenList(eunho(), ['eyes', 'skin', 'face']), { C_EUNHO: 'Baek Eunho' });
      expect(anchor?.sentence).toBe(
        "This is the same person as Baek Eunho, aged about 8. Keep the identity anchor's build; take nothing of its face; change only what the age changes."
      );
      expect(withoutVariantSentence(`A PROMPT. ${anchor?.sentence}`)).toBe('A PROMPT.');
    });

    it('a variant whose face is not hidden keeps the face anchor', () => {
      const l = hiddenList();
      const shown = { ...l, records: { C_EUNHO_CHILD: { ...l.records.C_EUNHO_CHILD, constraints: [] } } };
      const anchor = variantAnchorDetails('C_EUNHO_CHILD', shown, { C_EUNHO: 'Baek Eunho' });
      expect(anchor?.source).toBe('face');
      expect(anchor?.imageUrl).toBe('https://cdn/eunho-adult-face.png');
      expect(anchor?.sentence).toContain("Keep the identity anchor's hair colour, eye colour and face shape");
    });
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
