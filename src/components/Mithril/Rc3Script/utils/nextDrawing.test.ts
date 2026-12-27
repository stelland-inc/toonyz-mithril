import { describe, expect, it } from 'vitest';

import { seriesSheetAnchor, variantAnchor, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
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

describe('#1071: the next drawing edits the current picture, and carries the style', () => {
  const BASE = 'https://cdn/current.webp';
  const STYLE = 'western cartoon';
  const OLD = 'a black coat';
  const NEW = 'a white hanbok';
  const drawn = (extra: Record<string, unknown> = {}) => ({
    imageRef: BASE, prompt: PLAIN, promptSourceKo: null, promptBasis: null, drawnAt: 1, references: [], description: OLD,
    ...extra,
  });
  const row = (extra: Record<string, unknown> = {}) =>
    child({ description: NEW, referenceImageRefs: [], currentDraw: drawn(), ...extra } as unknown as Partial<Rc3SheetRow>);
  const on = (extra: Partial<Rc3NextDrawingContext> = {}): Rc3NextDrawingContext => ({
    ...ctx(null), editRedraw: true, style: STYLE, ...extra,
  });
  const typed = (prompt: string, before: string | null, extra: Record<string, unknown> = {}) =>
    row({ prompt, promptBasis: 'basis', currentDraw: drawn({ prompt: before }), ...extra });

  it('a changed description: an edit of the current picture, from the old text to the new', () => {
    expect(rc3NextDrawing(row(), on()).edit).toEqual({ baseUrl: BASE, before: OLD, after: NEW });
    expect(rc3NextDrawing(row({ kind: 'item' }), on()).edit).toEqual({ baseUrl: BASE, before: OLD, after: NEW });
  });

  it('#1097 D12: both sides of the edit are the English copies, and an old record falls back to its description', () => {
    const current = row({
      description: NEW, descriptionEn: 'a white hanbok (en)', descriptionEnBasis: NEW,
      currentDraw: drawn({ descriptionEn: 'a black coat (en)' }),
    });
    expect(rc3NextDrawing(current, on()).edit).toEqual({ baseUrl: BASE, before: 'a black coat (en)', after: 'a white hanbok (en)' });
    // The picture was drawn before copies existed: its description stands in.
    const old = row({ description: NEW, descriptionEn: 'a white hanbok (en)', descriptionEnBasis: NEW });
    expect(rc3NextDrawing(old, on()).edit).toEqual({ baseUrl: BASE, before: OLD, after: 'a white hanbok (en)' });
    // An outdated copy is never the "after".
    const stale = row({ description: NEW, descriptionEn: 'x', descriptionEnBasis: 'something else' });
    expect(rc3NextDrawing(stale, on()).edit).toEqual({ baseUrl: BASE, before: OLD, after: NEW });
  });

  it('#1097 D12: the same description is no change, even when only one side has an English copy', () => {
    const same = row({
      description: OLD, descriptionEn: 'a black coat (en)', descriptionEnBasis: OLD, currentDraw: drawn(),
    });
    expect(rc3NextDrawing(same, on()).edit).toBeNull();
  });

  it('changed instructions: an edit from the drawn prompt to the one sent now, whatever the description', () => {
    expect(rc3NextDrawing(typed('NEW PROMPT.', 'OLD PROMPT.'), on()).edit).toEqual({
      baseUrl: BASE, before: 'OLD PROMPT.', after: `NEW PROMPT. Style: ${STYLE}`,
    });
    expect(rc3NextDrawing(typed('NEW PROMPT.', 'OLD PROMPT.'), on({ style: '' })).edit).toEqual({
      baseUrl: BASE, before: 'OLD PROMPT.', after: 'NEW PROMPT.',
    });
  });

  it('changed instructions after a styled draw: both sides carry the added sentences, so only the typed text differs', () => {
    const edit = rc3NextDrawing(typed('NEW PROMPT.', `OLD PROMPT. Style: ${STYLE}`), on()).edit;
    expect(edit).toEqual({ baseUrl: BASE, before: `OLD PROMPT. Style: ${STYLE}`, after: `NEW PROMPT. Style: ${STYLE}` });
    // A variant: the same-person sentence is on both sides too.
    const sentence = variantAnchor('C_MINA_CHILD', valid, { C_MINA: 'Mina' })!.sentence;
    const linked = rc3NextDrawing(
      typed('NEW PROMPT.', `OLD PROMPT. ${sentence} Style: ${STYLE}`),
      on({ identityList: valid })
    ).edit;
    expect(linked?.after).toBe(`NEW PROMPT. ${sentence} Style: ${STYLE}`);
    expect(linked?.before).toBe(`OLD PROMPT. ${sentence} Style: ${STYLE}`);
  });

  it('nothing changed: a fresh draw', () => {
    expect(rc3NextDrawing(row({ description: ` ${OLD} ` }), on()).edit).toBeNull();
    // The stored prompt holds what the draw added to the instructions: the style, or a style-retry correction.
    const same = 'MY PROMPT.';
    for (const stored of [same, `${same} Style: ${STYLE}`, `${same} Style: ${STYLE}\n\nSTYLE CORRECTION: drifted.`]) {
      expect(rc3NextDrawing(typed(same, stored), on()).edit).toBeNull();
    }
  });

  it('nothing changed on a linked character: the same-person sentence is not a change', () => {
    const sentence = variantAnchor('C_MINA_CHILD', valid, { C_MINA: 'Mina' })!.sentence;
    const linkedOn = on({ identityList: valid });
    for (const stored of [`MY PROMPT. ${sentence}`, `MY PROMPT. ${sentence} Style: ${STYLE}`]) {
      expect(rc3NextDrawing(typed('MY PROMPT.', stored), linkedOn).edit).toBeNull();
    }
  });

  it('no current picture, nothing known to compare with, or a background: a fresh draw', () => {
    expect(rc3NextDrawing(row({ currentDraw: null }), on()).edit).toBeNull();
    expect(rc3NextDrawing(row({ currentDraw: drawn({ description: null }) }), on()).edit).toBeNull();
    expect(rc3NextDrawing(typed('NEW PROMPT.', null), on()).edit).toBeNull();
    expect(rc3NextDrawing(row({ description: '' }), on()).edit).toBeNull();
    const background = rc3NextDrawing(row({ kind: 'background' }), on());
    expect(background.edit).toBeNull();
    expect(background.styleSentence).toBeNull();
  });

  it('the style is added after the prompt when the box does not name it, after the same-person sentence', () => {
    const plain = rc3NextDrawing(row(), on());
    expect(plain.styleSentence).toBe(`Style: ${STYLE}`);
    expect(plain.promptText).toBe(PLAIN);
    expect(plain.prompt).toBe(`${PLAIN} Style: ${STYLE}`);

    const anchored = rc3NextDrawing(row(), on({ identityList: valid }));
    expect(anchored.prompt).toBe(`${WITH_CLAUSE} ${anchored.anchor!.sentence} Style: ${STYLE}`);

    const own = rc3NextDrawing(typed('MY PROMPT.', 'OLD.'), on());
    expect(own.prompt).toBe(`MY PROMPT. Style: ${STYLE}`);
  });

  it('no style, or a box that already names it: nothing added', () => {
    for (const next of [
      rc3NextDrawing(row(), on({ style: '  ' })),
      rc3NextDrawing(typed(`MY PROMPT in ${STYLE}.`, 'OLD.'), on()),
    ]) {
      expect(next.styleSentence).toBeNull();
      expect(next.prompt).toBe(next.promptText);
    }
  });

  it('switch off: no edit and no style, as before', () => {
    for (const editRedraw of [false, undefined]) {
      const next = rc3NextDrawing(row(), on({ editRedraw }));
      expect(next).toMatchObject({ edit: null, styleSentence: null, prompt: PLAIN, promptText: PLAIN });
    }
  });
});

describe('CC-12: with the server age switch the base is the record, never inheritsFrom', () => {
  const bases = (faceUrl: string | null) => ({
    C_MINA_CHILD: { baseId: 'C_MINA', recordKey: 'chr_m', stateKey: 'kid', baseState: 'adult',
                    sharedAnchors: ['eyes', 'skin', 'face', 'hairColour'], faceUrl },
  });

  it("anchors on the record's base face", () => {
    const next = rc3NextDrawing(child(), ctx({ ...valid, records: {}, variantBases: bases(FACE) }));
    expect(next.anchor?.imageUrl).toBe(FACE);
    expect(next.identity).toEqual({ status: 'used' });
  });

  it("is 'unavailable' when the record's base has no approved face, and 'none' when the ID is no variant", () => {
    const noFace = rc3NextDrawing(child(), ctx({ ...valid, variantBases: bases(null) }));
    expect(noFace.anchor).toBeNull();
    expect(noFace.identity).toEqual({ status: 'unavailable', baseId: 'C_MINA', baseName: 'Mina' });
    // inheritsFrom links C_MINA_CHILD, but the record does not: no anchor and no link
    expect(rc3NextDrawing(child(), ctx({ ...valid, variantBases: {} })).identity).toEqual({ status: 'none' });
  });
});

describe('rc3NextDrawing: a series sheet as the anchor (draw all, spec D9)', () => {
  const SERIES = 'https://cdn/series/mina-adult.webp';
  const series = seriesSheetAnchor('C_MINA_CHILD', 'Mina', SERIES);

  it('anchors a character the project links to nothing, with the same-person sentence', () => {
    const next = rc3NextDrawing(child(), { ...ctx({ rows: [], records: {}, findings: [] }), seriesAnchor: series });
    expect(next.anchor).toMatchObject({ source: 'sheet', imageUrl: SERIES });
    expect(next.references).toEqual([SERIES, UPLOAD]);
    expect(next.prompt).toBe(`${WITH_CLAUSE} ${series.sentence}`);
    expect(series.sentence).toContain('This is the same person as Mina at another age.');
  });

  it('lets a link inside the project win', () => {
    const next = rc3NextDrawing(child(), { ...ctx(valid), seriesAnchor: series });
    expect(next.anchor).toMatchObject({ source: 'face', imageUrl: FACE });
  });

  it('sends exactly what it sent before when there is none (R14)', () => {
    const plain = rc3NextDrawing(child(), ctx(valid));
    expect(rc3NextDrawing(child(), { ...ctx(valid), seriesAnchor: null })).toEqual(plain);
  });
});
