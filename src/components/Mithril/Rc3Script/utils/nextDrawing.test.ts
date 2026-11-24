import { describe, expect, it } from 'vitest';

import { variantAnchor, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { rc3NextDrawing, type Rc3NextDrawingContext } from './nextDrawing';
import type { Rc3SheetRow } from './sheets';

/**
 * M0 CP1.2 review L-1 (narrowed): a list no anchor can be read from counts as no list, but only the anchor lookup is
 * forgiven; an error in the rest of the builder (the identity clause, the ordinary prompt) is thrown, never turned into a
 * drawing without an anchor.
 */
const FACE = 'https://cdn/crops/mina-face.webp';
const SHEET = 'https://cdn/mina-sheet.webp';
const UPLOAD = 'https://cdn/uploads/child-pose.webp';
const PLAIN = 'PLAIN PROMPT.';
const WITH_CLAUSE = 'PROMPT WITH THE IDENTITY CLAUSE.';

const child = (extra: Partial<Rc3SheetRow> = {}) =>
  ({
    kind: 'character',
    id: 'C_MINA_CHILD',
    label: 'Mina (child)',
    description: 'a small girl',
    prompt: null,
    promptBasis: null,
    promptSourceKo: null,
    referenceImageRefs: [UPLOAD],
    ...extra,
  }) as unknown as Rc3SheetRow;

const linked = { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } };
const base = {
  entityId: 'C_MINA', name: 'Mina', sheetImageRef: SHEET, usable: true, record: null,
  crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp' } },
};
const valid = { rows: [base], records: linked, findings: [] } as unknown as Rc3IdentityList;

const ctx = (identityList: unknown, defaultPrompt: Rc3NextDrawingContext['defaultPrompt'] = (anchor) => (anchor ? WITH_CLAUSE : PLAIN)) =>
  ({
    defaultPrompt,
    identityAssets: true,
    identityList: identityList as Rc3IdentityList | null,
    baseNames: { C_MINA: 'Mina' },
    maxReferences: 4,
  }) satisfies Rc3NextDrawingContext;

describe('rc3NextDrawing: a malformed identity list counts as no list', () => {
  it('a valid list: the face first, the upload after it, the clause and the same-person sentence', () => {
    const next = rc3NextDrawing(child(), ctx(valid));
    const sentence = variantAnchor('C_MINA_CHILD', valid, { C_MINA: 'Mina' })!.sentence;
    expect(next.anchor).toMatchObject({ baseId: 'C_MINA', source: 'face', imageUrl: FACE });
    expect(next.references).toEqual([FACE, UPLOAD]);
    expect(next.prompt).toBe(`${WITH_CLAUSE} ${sentence}`);
  });

  it('a base with no usable face: the whole sheet first', () => {
    const sheetOnly = { ...valid, rows: [{ ...base, usable: false, crops: null }] } as unknown as Rc3IdentityList;
    const next = rc3NextDrawing(child(), ctx(sheetOnly));
    expect(next.anchor).toMatchObject({ source: 'sheet', imageUrl: SHEET });
    expect(next.references).toEqual([SHEET, UPLOAD]);
  });

  const malformed: Array<[string, unknown]> = [
    ['no list (the read failed)', null],
    ['no rows', { records: linked, findings: [] }],
    ['rows that are an object', { rows: {}, records: linked, findings: [] }],
    ['rows that are a string', { rows: 'abc', records: linked, findings: [] }],
    ['rows that are a number', { rows: 42, records: linked, findings: [] }],
    ['rows that are null', { rows: null, records: linked, findings: [] }],
    ['an empty row entry', { rows: [null], records: linked, findings: [] }],
    ['records that are a string', { rows: [base], records: 'x', findings: [] }],
    ['an age note that is not text', { rows: [base], records: { C_MINA_CHILD: { ...linked.C_MINA_CHILD, ageNote: 5 } }, findings: [] }],
    ['crops without their pictures', { rows: [{ ...base, crops: {} }], records: linked, findings: [] }],
  ];
  for (const [name, list] of malformed) {
    it(`${name}: no anchor; the ordinary prompt and the uploads, unchanged`, () => {
      const next = rc3NextDrawing(child(), ctx(list));
      expect(next.anchor).toBeNull();
      expect(next.prompt).toBe(PLAIN);
      expect(next.promptText).toBe(PLAIN);
      expect(next.references).toEqual([UPLOAD]);
      // CP1.3: never silent. No list is "not known yet"; a list no link can be read from is "unreadable".
      expect(next.identity).toEqual({ status: list === null ? 'unknown' : 'unreadable' });
      expect(next.notSent).toEqual([]);
    });
  }

  it('an edited prompt with a malformed list: sent as written, no same-person sentence', () => {
    const typed = 'A small girl, typed by the PD.';
    const next = rc3NextDrawing(child({ prompt: typed, promptBasis: 'basis' }), ctx({ records: linked }));
    expect(next.anchor).toBeNull();
    expect(next.prompt).toBe(typed);
  });
});

describe('rc3NextDrawing: errors outside the anchor lookup are thrown, not hidden', () => {
  it('an error building the identity clause is thrown (never a drawing without the anchor)', () => {
    const clauseBug = (anchor: boolean) => {
      if (anchor) throw new Error('identity clause bug');
      return PLAIN;
    };
    expect(() => rc3NextDrawing(child(), ctx(valid, clauseBug))).toThrow('identity clause bug');
  });

  it('an error building the ordinary prompt is thrown, with or without a list', () => {
    const promptBug = () => {
      throw new Error('prompt bug');
    };
    for (const list of [valid, null, { records: linked }]) {
      expect(() => rc3NextDrawing(child(), ctx(list, promptBug))).toThrow('prompt bug');
    }
  });
});

describe('M0 CP1.3: the identity link status, and the uploads a drawing does not send', () => {
  const U = [1, 2, 3, 4].map((n) => `https://cdn/uploads/child-${n}.webp`);

  it("'used' with the anchor; 'none' when not linked, when identity assets are off, and for an item", () => {
    expect(rc3NextDrawing(child(), ctx(valid)).identity).toEqual({ status: 'used' });
    expect(rc3NextDrawing(child(), ctx({ ...valid, records: {} })).identity).toEqual({ status: 'none' });
    expect(rc3NextDrawing(child(), { ...ctx(valid), identityAssets: false }).identity).toEqual({ status: 'none' });
    expect(rc3NextDrawing(child({ kind: 'item' } as Partial<Rc3SheetRow>), ctx(valid)).identity).toEqual({ status: 'none' });
    // Identity assets off or an item: no list is needed, so never "not known yet".
    expect(rc3NextDrawing(child(), { ...ctx(null), identityAssets: false }).identity).toEqual({ status: 'none' });
  });

  it("'unavailable' when the base has no picture to send: not in the list, or no sheet and no usable face", () => {
    for (const rows of [[], [{ ...base, sheetImageRef: '', usable: false, crops: null }]]) {
      const next = rc3NextDrawing(child(), ctx({ ...valid, rows }));
      expect(next.anchor).toBeNull();
      expect(next.identity).toEqual({ status: 'unavailable', baseId: 'C_MINA', baseName: 'Mina' });
      // Fail-open: the ordinary prompt and the uploads, as with no link.
      expect(next.prompt).toBe(PLAIN);
      expect(next.references).toEqual([UPLOAD]);
    }
    // The base's name from the list when the page has none for it, else its ID.
    const noName = { ...ctx({ ...valid, rows: [] }), baseNames: {} };
    // S3-005 final pass: a base the page does not name is spelled out from its ID, never shown raw.
    expect(rc3NextDrawing(child(), noName).identity).toMatchObject({ baseName: 'Mina' });
  });

  it("'unreadable' for a link that is not an ID", () => {
    const odd = { ...valid, records: { C_MINA_CHILD: { ...linked.C_MINA_CHILD, inheritsFrom: 7 } } };
    expect(rc3NextDrawing(child(), ctx(odd)).identity).toEqual({ status: 'unreadable' });
  });

  it("the anchor picture already one of the uploads: nothing added, 'none', every upload sent", () => {
    const next = rc3NextDrawing(child({ referenceImageRefs: [FACE, UPLOAD] }), ctx(valid));
    expect(next.anchor).toBeNull();
    expect(next.identity).toEqual({ status: 'none' });
    expect(next.references).toEqual([FACE, UPLOAD]);
    expect(next.notSent).toEqual([]);
  });

  it('four uploads and the anchor: the face first, the first three uploads, the fourth named as not sent', () => {
    const next = rc3NextDrawing(child({ referenceImageRefs: U }), ctx(valid));
    expect(next.references).toEqual([FACE, U[0], U[1], U[2]]);
    expect(next.notSent).toEqual([U[3]]);
    // The whole-sheet anchor takes the same place.
    const sheetOnly = { ...valid, rows: [{ ...base, usable: false, crops: null }] } as unknown as Rc3IdentityList;
    const bySheet = rc3NextDrawing(child({ referenceImageRefs: U }), ctx(sheetOnly));
    expect(bySheet.references).toEqual([SHEET, U[0], U[1], U[2]]);
    expect(bySheet.notSent).toEqual([U[3]]);
  });

  it('three uploads and the anchor, or four uploads and no anchor: every upload sent', () => {
    expect(rc3NextDrawing(child({ referenceImageRefs: U.slice(0, 3) }), ctx(valid)).notSent).toEqual([]);
    const unlinked = rc3NextDrawing(child({ referenceImageRefs: U }), ctx({ ...valid, records: {} }));
    expect(unlinked.references).toEqual(U);
    expect(unlinked.notSent).toEqual([]);
  });
});
