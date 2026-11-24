import { describe, expect, it } from 'vitest';

import { buildCharacterIdentitySheetPrompt } from '@/components/Mithril/PropDesigner/types';
import { isFaceHidden, variantAnchor, type Rc3IdentityList } from './rc3Identity';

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
