import { describe, expect, it } from 'vitest';

import type { BackgroundDocument, PropDocument, Rc3SheetDraw } from '../../services/firestore/types';
import {
  currentDrawOf,
  drawFromPending,
  historyList,
  normalizeDraw,
  outgoingDraw,
  replacingDraw,
  restorePatch,
  restoreStamp,
  withOutgoing,
} from './sheetHistory';

const draw = (extra: Partial<Rc3SheetDraw> = {}): Rc3SheetDraw => ({
  imageRef: 'https://cdn/a.png',
  prompt: 'prompt a',
  promptSourceKo: null,
  promptBasis: null,
  drawnAt: 1000,
  references: [],
  description: 'desc a',
  ...extra,
});

const prop = (extra: Partial<PropDocument> = {}): PropDocument =>
  ({
    id: 'p1',
    name: 'C_HERO',
    category: 'character',
    description: 'current desc',
    descriptionKo: '',
    appearingClips: [],
    contextPrompts: [],
    designSheetPrompt: 'doc prompt',
    designSheetImageRef: 'https://cdn/current.png',
    ...extra,
  }) as PropDocument;

const background = (extra: Partial<BackgroundDocument> = {}): BackgroundDocument => ({
  id: 'b1',
  name: 'Hall',
  description: 'bg desc',
  angles: [
    { angle: 'wide', imageRef: 'https://cdn/wide.webp', prompt: 'wide prompt' },
    {
      angle: 'medium',
      imageRef: 'https://cdn/medium.webp',
      prompt: 'medium prompt',
      promptSourceKo: 'ko text',
      promptBasis: 'basis',
      sheetDrawnAt: 500,
    },
  ],
  referenceImageRef: 'https://cdn/medium.webp',
  ...extra,
});

describe('outgoingDraw (S2)', () => {
  it('is sheetDraw when it still describes the current image', () => {
    const recorded = draw({ imageRef: 'https://cdn/current.png', references: ['https://cdn/r.png'] });
    expect(outgoingDraw('prop', prop({ sheetDraw: recorded }))).toEqual(recorded);
  });

  it('takes a D6 snapshot when sheetDraw is for another image (an A redraw replaced it)', () => {
    const doc = prop({
      sheetDraw: draw({ imageRef: 'https://cdn/old.png' }),
      designSheetPromptSourceKo: 'ko',
      designSheetPromptBasis: 'basis',
    });
    expect(outgoingDraw('prop', doc)).toEqual({
      imageRef: 'https://cdn/current.png',
      prompt: 'doc prompt',
      promptSourceKo: 'ko',
      promptBasis: 'basis',
      drawnAt: null,
      references: [],
      description: 'current desc',
    });
  });

  it('takes a D6 snapshot of an image drawn before history was kept', () => {
    const out = outgoingDraw('prop', prop({ designSheetPromptBasis: '' }));
    expect(out).toMatchObject({ imageRef: 'https://cdn/current.png', drawnAt: null, references: [] });
    // '' is how a prop clears the basis, so it reads as a default prompt.
    expect(out?.promptBasis).toBeNull();
  });

  it('keeps nothing when there is no current image', () => {
    expect(outgoingDraw('prop', prop({ designSheetImageRef: '' }))).toBeNull();
    expect(outgoingDraw('prop', prop({ designSheetImageRef: '', sheetDraw: draw() }))).toBeNull();
  });

  it('reads the medium angle of a background, never another angle', () => {
    expect(outgoingDraw('background', background())).toEqual({
      imageRef: 'https://cdn/medium.webp',
      prompt: 'medium prompt',
      promptSourceKo: 'ko text',
      promptBasis: 'basis',
      drawnAt: null,
      references: [],
      description: 'bg desc',
    });
    const wideOnly = background({ angles: [{ angle: 'wide', imageRef: 'https://cdn/wide.webp', prompt: 'w' }] });
    expect(outgoingDraw('background', wideOnly)).toBeNull();
  });

  it('is the background sheetDraw when it matches the medium image', () => {
    const recorded = draw({ imageRef: 'https://cdn/medium.webp' });
    expect(outgoingDraw('background', background({ sheetDraw: recorded }))).toEqual(recorded);
  });
});

describe('currentDrawOf', () => {
  it('is null on an old doc and on a mismatch', () => {
    expect(currentDrawOf('prop', prop())).toBeNull();
    expect(currentDrawOf('prop', prop({ sheetDraw: draw() }))).toBeNull();
    const recorded = draw({ imageRef: 'https://cdn/current.png' });
    expect(currentDrawOf('prop', prop({ sheetDraw: recorded }))).toEqual(recorded);
  });
});

describe('historyList (S9)', () => {
  it('is [] on a doc without the field', () => {
    expect(historyList(prop())).toEqual([]);
  });

  it('orders newest first by drawnAt, D6 entries last, and leaves out entries with no image', () => {
    const doc = prop({
      sheetHistory: [
        draw({ imageRef: 'https://cdn/d6.png', drawnAt: null }),
        draw({ imageRef: 'https://cdn/1.png', drawnAt: 1 }),
        { imageRef: '', drawnAt: 99 } as Rc3SheetDraw,
        draw({ imageRef: 'https://cdn/3.png', drawnAt: 3 }),
        draw({ imageRef: 'https://cdn/2.png', drawnAt: 2 }),
      ],
    });
    expect(historyList(doc).map((e) => e.imageRef)).toEqual([
      'https://cdn/3.png',
      'https://cdn/2.png',
      'https://cdn/1.png',
      'https://cdn/d6.png',
    ]);
  });

  it('lists an image stored twice once, keeping the first stored entry', () => {
    const doc = background({
      sheetHistory: [
        draw({ imageRef: 'https://cdn/medium.webp', drawnAt: null, prompt: 'first' }),
        draw({ imageRef: 'https://cdn/m1.webp', drawnAt: 5 }),
        draw({ imageRef: 'https://cdn/medium.webp', drawnAt: null, prompt: 'second' }),
      ],
    });
    const list = historyList(doc);
    expect(list.map((e) => e.imageRef)).toEqual(['https://cdn/m1.webp', 'https://cdn/medium.webp']);
    expect(list[1].prompt).toBe('first');
    expect(new Set(list.map((e) => e.imageRef)).size).toBe(list.length);
  });

  it('fills missing fields of a partial stored entry', () => {
    const doc = prop({ sheetHistory: [{ imageRef: 'https://cdn/x.png' } as Rc3SheetDraw] });
    expect(historyList(doc)).toEqual([
      {
        imageRef: 'https://cdn/x.png',
        prompt: null,
        promptSourceKo: null,
        promptBasis: null,
        drawnAt: null,
        references: [],
        description: null,
      },
    ]);
  });
});

describe('withOutgoing (S2 dedupe)', () => {
  const d6 = draw({ imageRef: 'https://cdn/medium.webp', drawnAt: null });

  it('appends the outgoing record', () => {
    expect(withOutgoing([], d6, 'https://cdn/new.webp')).toEqual([d6]);
  });

  it('appends nothing when the outgoing image is the one landing, or there is none', () => {
    expect(withOutgoing([], d6, 'https://cdn/medium.webp')).toEqual([]);
    expect(withOutgoing([d6], null, 'https://cdn/new.webp')).toEqual([d6]);
  });

  it('keeps the existing entry when history already holds the outgoing image (fixed BG key)', () => {
    const existing = { ...d6, prompt: 'first snapshot' };
    const history = [existing, draw({ imageRef: 'https://cdn/m1.webp' })];
    const next = withOutgoing(history, { ...d6, prompt: 'second snapshot' }, 'https://cdn/m2.webp');
    expect(next).toEqual(history);
    expect(next).not.toBe(history);
  });
});

describe('restoreStamp (S6)', () => {
  const completed = '2026-11-13T10:00:00.000Z';
  const completedMs = Date.parse(completed);

  it('is now when now is newest', () => {
    expect(restoreStamp({ now: completedMs + 50, sheetDrawnAt: completedMs, latestJobCompletedAt: completed })).toBe(
      completedMs + 50
    );
  });

  it('is the current stamp + 1 when the stamp is ahead of now', () => {
    expect(restoreStamp({ now: 100, sheetDrawnAt: 200 })).toBe(201);
  });

  it("beats the newest job's completed_at when the client clock is behind it", () => {
    expect(restoreStamp({ now: completedMs - 5000, sheetDrawnAt: null, latestJobCompletedAt: completed })).toBe(
      completedMs + 1
    );
  });

  it('ignores a missing stamp and an unparseable completed_at', () => {
    expect(restoreStamp({ now: 10, sheetDrawnAt: undefined, latestJobCompletedAt: 'nope' })).toBe(10);
  });
});

describe('restorePatch, prop (S5 / S7)', () => {
  const older = draw({
    imageRef: 'https://cdn/older.png',
    prompt: 'older prompt',
    promptSourceKo: 'older ko',
    promptBasis: 'older basis',
    drawnAt: 10,
    references: ['https://cdn/ref.png'],
    description: 'older desc',
  });
  const recorded = draw({ imageRef: 'https://cdn/current.png', drawnAt: 20 });
  const doc = prop({ sheetDraw: recorded, sheetHistory: [older], description: 'current desc' });

  it('swaps the entry in and the current image out, keeping the array length', () => {
    const result = restorePatch('prop', doc, {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/current.png',
      stamp: 999,
    });
    expect(result).toEqual({
      ok: true,
      patch: {
        designSheetImageRef: 'https://cdn/older.png',
        designSheetPrompt: 'older prompt',
        designSheetPromptSourceKo: 'older ko',
        designSheetPromptBasis: 'older basis',
        sheetDrawnAt: 999,
        pushedToAssets: true,
        identitySheetSource: 'local',
        sheetDraw: older,
        sheetHistory: [recorded],
      },
      stamp: 999,
    });
    // D5: description and references are never in the patch.
    if (result.ok) {
      expect(result.patch).not.toHaveProperty('description');
      expect(result.patch).not.toHaveProperty('referenceImageRefs');
    }
  });

  it("keeps the entry's own drawnAt on sheetDraw and clears empty prompt fields with ''", () => {
    const bare = draw({ imageRef: 'https://cdn/bare.png', prompt: null, promptSourceKo: null, promptBasis: null });
    const result = restorePatch('prop', prop({ sheetHistory: [bare] }), {
      entryImageRef: bare.imageRef,
      baseImageRef: 'https://cdn/current.png',
      stamp: 5,
    });
    expect(result.ok && result.patch).toMatchObject({
      designSheetPrompt: '',
      designSheetPromptSourceKo: '',
      designSheetPromptBasis: '',
      sheetDraw: { drawnAt: 1000 },
    });
    // No sheetDraw for the current image: it leaves as a D6 snapshot.
    expect(result.ok && result.patch.sheetHistory).toEqual([
      expect.objectContaining({ imageRef: 'https://cdn/current.png', drawnAt: null }),
    ]);
  });

  it("raises the stamp past the fresh doc's sheetDrawnAt when the passed one is behind", () => {
    const ahead = prop({ sheetDraw: recorded, sheetHistory: [older], sheetDrawnAt: 5000 });
    const result = restorePatch('prop', ahead, {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/current.png',
      stamp: 1200,
    });
    expect(result.ok && result.stamp).toBe(5001);
    expect(result.ok && result.patch.sheetDrawnAt).toBe(5001);
    // A passed stamp already ahead of the doc is kept as is.
    const behind = restorePatch('prop', ahead, {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/current.png',
      stamp: 9000,
    });
    expect(behind.ok && behind.stamp).toBe(9000);
  });

  it('takes every copy of the restored image out and never stores the outgoing image twice', () => {
    const dup = prop({
      sheetDraw: recorded,
      sheetHistory: [older, recorded, { ...older, prompt: 'second copy' }],
    });
    const result = restorePatch('prop', dup, {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/current.png',
      stamp: 1,
    });
    expect(result.ok && result.patch.sheetHistory).toEqual([recorded]);
    expect(result.ok && result.patch.sheetDraw).toEqual(older);
  });

  it('refuses with sheet_changed when the current image is not the one the PD saw', () => {
    expect(
      restorePatch('prop', doc, { entryImageRef: older.imageRef, baseImageRef: 'https://cdn/other.png', stamp: 1 })
    ).toEqual({ ok: false, code: 'sheet_changed' });
  });

  it('refuses with entry_not_found when no entry has the image', () => {
    expect(
      restorePatch('prop', doc, {
        entryImageRef: 'https://cdn/gone.png',
        baseImageRef: 'https://cdn/current.png',
        stamp: 1,
      })
    ).toEqual({ ok: false, code: 'entry_not_found' });
    expect(
      restorePatch('prop', prop(), { entryImageRef: older.imageRef, baseImageRef: 'https://cdn/current.png', stamp: 1 })
    ).toEqual({ ok: false, code: 'entry_not_found' });
  });
});

describe('restorePatch, background (S5 / S7)', () => {
  const older = draw({
    imageRef: 'https://cdn/medium_old.webp',
    prompt: 'old medium',
    promptSourceKo: null,
    promptBasis: null,
    drawnAt: 1,
  });

  it('rebuilds only the medium angle and resets referenceImageRef', () => {
    const doc = background({ sheetHistory: [older] });
    const result = restorePatch('background', doc, {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/medium.webp',
      stamp: 777,
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.patch.angles).toEqual([
      { angle: 'wide', imageRef: 'https://cdn/wide.webp', prompt: 'wide prompt' },
      { angle: 'medium', imageRef: 'https://cdn/medium_old.webp', prompt: 'old medium', sheetDrawnAt: 777 },
    ]);
    expect(result.patch.referenceImageRef).toBe('https://cdn/medium_old.webp');
    expect(result.patch.sheetDraw).toEqual(older);
    expect(result.patch.sheetHistory).toEqual([
      expect.objectContaining({ imageRef: 'https://cdn/medium.webp', prompt: 'medium prompt', drawnAt: null }),
    ]);
    expect(result.patch).not.toHaveProperty('description');
  });

  it("raises the stamp past the medium angle's sheetDrawnAt when the passed one is behind", () => {
    // background() has medium sheetDrawnAt 500.
    const result = restorePatch('background', background({ sheetHistory: [older] }), {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/medium.webp',
      stamp: 100,
    });
    expect(result.ok && result.stamp).toBe(501);
    expect(result.ok && result.patch.angles[1].sheetDrawnAt).toBe(501);
  });

  it('carries the entry prompt fields onto the medium angle', () => {
    const edited = draw({ imageRef: 'https://cdn/m2.webp', promptSourceKo: 'ko', promptBasis: 'b' });
    const result = restorePatch('background', background({ sheetHistory: [edited] }), {
      entryImageRef: edited.imageRef,
      baseImageRef: 'https://cdn/medium.webp',
      stamp: 1,
    });
    expect(result.ok && result.patch.angles[1]).toMatchObject({ promptSourceKo: 'ko', promptBasis: 'b' });
  });

  it('refuses with sheet_changed and entry_not_found', () => {
    const doc = background({ sheetHistory: [older] });
    expect(
      restorePatch('background', doc, { entryImageRef: older.imageRef, baseImageRef: 'https://cdn/wide.webp', stamp: 1 })
    ).toEqual({ ok: false, code: 'sheet_changed' });
    expect(
      restorePatch('background', doc, {
        entryImageRef: 'https://cdn/x.webp',
        baseImageRef: 'https://cdn/medium.webp',
        stamp: 1,
      })
    ).toEqual({ ok: false, code: 'entry_not_found' });
  });
});

describe('#1097 D12: descriptionEn on a draw record', () => {
  it('is read when present and absent otherwise', () => {
    const base = { imageRef: 'https://cdn/a.webp', description: '붉은 머리' };
    expect(normalizeDraw({ ...base, descriptionEn: ' Red hair ' })).toMatchObject({ descriptionEn: 'Red hair' });
    expect(normalizeDraw(base)).not.toHaveProperty('descriptionEn');
    expect(normalizeDraw({ ...base, descriptionEn: 7 })).not.toHaveProperty('descriptionEn');
  });

  it('drawFromPending carries the pending copy, else the fallback only when the pending record is not this job\'s', () => {
    const fallback = { description: 'row', descriptionEn: 'row en', references: [] };
    expect(drawFromPending({ jobId: 'j', description: 'd', descriptionEn: 'd en', references: [] }, 'j', fallback)).toMatchObject({
      description: 'd', descriptionEn: 'd en',
    });
    expect(drawFromPending({ jobId: 'j', description: 'd', references: [] }, 'j', fallback)).not.toHaveProperty('descriptionEn');
    expect(drawFromPending(null, 'j', fallback)).toMatchObject({ descriptionEn: 'row en' });
  });
});

describe('drawFromPending (S3)', () => {
  const fallback = { description: 'row desc', references: ['https://cdn/row.png'] };

  it('uses the pending record when it is for this job', () => {
    expect(
      drawFromPending({ jobId: 'j1', description: 'at submit', references: ['https://cdn/s.png'] }, 'j1', fallback)
    ).toEqual({ description: 'at submit', references: ['https://cdn/s.png'] });
  });

  it('C-12: carries what the draw was drawn from only for this job, and only when the record has it', () => {
    const fromRecord = { schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'page_read_failed' };
    expect(drawFromPending({ jobId: 'j1', description: 'd', references: [], fromRecord }, 'j1', fallback)).toEqual({
      description: 'd', references: [], fromRecord,
    });
    expect(drawFromPending({ jobId: 'j1', description: 'd', references: [] }, 'j1', fallback)).not.toHaveProperty('fromRecord');
    expect(drawFromPending({ jobId: 'x', description: 'd', references: [], fromRecord }, 'j1', fallback)).toEqual(fallback);
    for (const odd of [null, 'text', ['a']]) {
      const pending = { jobId: 'j1', description: 'd', references: [], fromRecord: odd } as unknown as Parameters<typeof drawFromPending>[0];
      expect(drawFromPending(pending, 'j1', fallback)).not.toHaveProperty('fromRecord');
    }
  });

  it("falls back to the row's values when the pending record is for another job or absent", () => {
    expect(drawFromPending({ jobId: 'other', description: 'x', references: [] }, 'j1', fallback)).toEqual(fallback);
    expect(drawFromPending(null, 'j1', fallback)).toEqual(fallback);
    expect(drawFromPending(undefined, 'j1', fallback)).toEqual(fallback);
  });
});


describe('C-12 review C12-R-M2: fromRecord stays with its own picture', () => {
  const FROM = { schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'not_approved' };

  it('a stored record and a history entry keep it; anything but a map is none', () => {
    expect(normalizeDraw({ ...draw(), fromRecord: FROM })?.fromRecord).toEqual(FROM);
    for (const odd of [null, 'x', ['a'], 3]) expect(normalizeDraw({ ...draw(), fromRecord: odd })).not.toHaveProperty('fromRecord');
    const doc = { designSheetImageRef: 'https://cdn/a.png', sheetDraw: { ...draw(), fromRecord: FROM } } as unknown as PropDocument;
    expect(outgoingDraw('prop', doc)?.fromRecord).toEqual(FROM);
  });

  it('a picture replacing one that had it names it as null; else the record is unchanged', () => {
    const plain = draw();
    expect(replacingDraw(plain, { ...draw(), fromRecord: FROM })).toEqual({ ...plain, fromRecord: null });
    expect(replacingDraw(plain, draw())).toBe(plain);
    expect(replacingDraw(plain, null)).toBe(plain);
    const own = { ...plain, fromRecord: FROM };
    expect(replacingDraw(own, { ...draw(), fromRecord: { ...FROM, fallback: 'x' } })).toBe(own);
  });

  it('a restore over a record-drawn picture: the restored entry names it as null, the outgoing entry keeps it', () => {
    const doc = {
      designSheetImageRef: 'https://cdn/b.png', sheetDrawnAt: 20,
      sheetDraw: { ...draw({ imageRef: 'https://cdn/b.png' }), fromRecord: FROM },
      sheetHistory: [draw({ imageRef: 'https://cdn/a.png' })],
    } as unknown as PropDocument;
    const out = restorePatch('prop', doc, { entryImageRef: 'https://cdn/a.png', baseImageRef: 'https://cdn/b.png', stamp: 30 });
    expect(out.ok).toBe(true);
    if (!out.ok) return;
    expect(out.patch.sheetDraw.fromRecord).toBeNull();
    expect((out.patch.sheetHistory as Rc3SheetDraw[]).find((e) => e.imageRef === 'https://cdn/b.png')?.fromRecord).toEqual(FROM);
  });
});

describe('#1097 D12: descriptionEn stays with its own picture', () => {
  it('a picture with no copy replacing one that had it names it as null; one with its own keeps it', () => {
    const plain = draw();
    expect(replacingDraw(plain, { ...draw(), descriptionEn: 'Red hair' })).toEqual({ ...plain, descriptionEn: null });
    const own = { ...plain, descriptionEn: 'Blue hair' };
    expect(replacingDraw(own, { ...draw(), descriptionEn: 'Red hair' })).toBe(own);
    expect(replacingDraw(plain, draw())).toBe(plain);
  });
});

describe('#1200: imageModel stays with its own picture', () => {
  it('is read back, and a picture with none replacing one that had it names it as null', () => {
    expect(normalizeDraw({ ...draw(), imageModel: 'seedream-4-5-251128' })?.imageModel).toBe('seedream-4-5-251128');
    const plain = draw();
    expect(replacingDraw(plain, { ...draw(), imageModel: 'seedream-4-5-251128' })).toEqual({ ...plain, imageModel: null });
    const own = { ...plain, imageModel: 'gemini-3-pro-image' };
    expect(replacingDraw(own, { ...draw(), imageModel: 'seedream-4-5-251128' })).toBe(own);
  });
});

describe('#1209: panels stay with their own picture', () => {
  it('a picture drawn from the text names the replaced one\'s panels as null', () => {
    const plain = draw();
    expect(replacingDraw(plain, { ...draw(), panels: ['old'] })).toEqual({ ...plain, panels: null });
    const own = { ...plain, panels: ['new'] };
    expect(replacingDraw(own, { ...draw(), panels: ['old'] })).toBe(own);
  });
});
