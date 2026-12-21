import { beforeEach, describe, expect, it, vi } from 'vitest';

/** In-memory docs keyed by path; `set(..., {merge: true})` is a shallow merge, as Firestore does for top-level fields. */
const store = new Map<string, Record<string, unknown>>();
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

function write(ref: { path: string }, data: Record<string, unknown>, opts?: { merge?: boolean }) {
  const before = opts?.merge ? (store.get(ref.path) ?? {}) : {};
  store.set(ref.path, clone({ ...before, ...data }));
}

const mockSetDoc = vi.fn(async (ref: { path: string }, data: Record<string, unknown>, opts?: { merge?: boolean }) =>
  write(ref, data, opts)
);
const mockTxSet = vi.fn(write);
/** `updateDoc` fails on a missing doc, as Firestore does (not-found). */
const mockUpdateDoc = vi.fn(async (ref: { path: string }, data: Record<string, unknown>) => {
  if (!store.has(ref.path)) throw new Error('not-found');
  write(ref, data, { merge: true });
});

// C-12 review C12-R-M2: `deleteField()` as a marker the tests can see in a write.
const DELETE = vi.hoisted(() => ({ __deleteField: true }));

vi.mock('firebase/firestore', () => ({
  deleteField: () => DELETE,
  doc: vi.fn((_db: unknown, ...segments: string[]) => ({ path: segments.join('/') })),
  setDoc: (ref: { path: string }, data: Record<string, unknown>, opts?: { merge?: boolean }) =>
    mockSetDoc(ref, data, opts),
  updateDoc: (ref: { path: string }, data: Record<string, unknown>) => mockUpdateDoc(ref, data),
  runTransaction: vi.fn(async (_db: unknown, fn: (tx: unknown) => Promise<unknown>) =>
    fn({
      get: async (ref: { path: string }) => ({
        exists: () => store.has(ref.path),
        data: () => clone(store.get(ref.path)),
      }),
      set: (ref: { path: string }, data: Record<string, unknown>, opts?: { merge?: boolean }) =>
        mockTxSet(ref, data, opts),
    })
  ),
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

import type { JobQueueDocument } from '../jobQueue';
import {
  applyBackgroundSheetDraw,
  applyPropSheetDraw,
  markBackgroundSheetDrawPending,
  markPropSheetDrawPending,
  Rc3SheetRestoreError,
  restoreBackgroundSheet,
  restorePropSheet,
} from '../rc3Sheets';
import type { BackgroundDocument, PropDocument, Rc3SheetDraw } from '../types';

const PROP_PATH = 'projects/proj/propDesigner/settings/props/p1';
const BG_PATH = 'projects/proj/bgSheet/settings/backgrounds/b1';

const job = (id: string, url: string, completedAt: string, extra: Partial<JobQueueDocument> = {}) =>
  ({
    id,
    prop_id: 'p1',
    status: 'completed',
    image_url: url,
    prompt: `prompt ${id}`,
    completed_at: completedAt,
    created_at: completedAt,
    ...extra,
  }) as JobQueueDocument;

/** The old direct arguments of a place draw, as the job #1161 makes of them. */
const drawBg = (a: {
  imageRef: string;
  prompt: string;
  description: string | null;
  descriptionEn?: string | null;
  drawnAt: number;
  bgName?: string;
  keepEdit?: boolean;
  jobId?: string;
}) =>
  applyBackgroundSheetDraw(
    'proj',
    'b1',
    {
      id: a.jobId ?? `j${a.drawnAt}`,
      bg_id: 'b1',
      type: 'background',
      source: 'rc3',
      status: 'completed',
      image_url: a.imageRef,
      prompt: a.prompt,
      completed_at: new Date(a.drawnAt).toISOString(),
      created_at: new Date(a.drawnAt).toISOString(),
    } as JobQueueDocument,
    { description: a.description, descriptionEn: a.descriptionEn, bgName: a.bgName }
  );

const propDoc = (extra: Partial<PropDocument> = {}) => ({
  id: 'p1',
  name: 'C_HERO',
  category: 'character',
  description: 'hero desc',
  designSheetPrompt: 'old prompt',
  designSheetImageRef: 'https://cdn/old.png',
  ...extra,
});

const prop = () => store.get(PROP_PATH) as unknown as PropDocument;
const bg = () => store.get(BG_PATH) as unknown as BackgroundDocument;
const fallback = { description: 'row desc', references: ['https://cdn/row-ref.png'] };

beforeEach(() => {
  store.clear();
  vi.clearAllMocks();
});

describe('markPropSheetDrawPending (S3)', () => {
  it('updates the pending record, leaving the rest of the prop', async () => {
    store.set(PROP_PATH, propDoc());
    await markPropSheetDrawPending('proj', 'p1', { jobId: 'j1', description: 'd', references: ['r'] });
    expect(prop()).toMatchObject({ designSheetImageRef: 'https://cdn/old.png', sheetDrawPending: { jobId: 'j1' } });
    expect(mockUpdateDoc).toHaveBeenCalledWith(
      { path: PROP_PATH },
      { sheetDrawPending: { jobId: 'j1', description: 'd', references: ['r'] } }
    );
    expect(mockSetDoc).not.toHaveBeenCalled();
  });

  it('C-12: a draw made with sheets from records on records what it drew from; the record is written as given', async () => {
    store.set(PROP_PATH, propDoc());
    const fromRecord = {
      schema: 'rc4.sheet_from_record.v1',
      source: { recordKey: 'rec_1', stateKey: 'st_age', version: 2, digest: 'd', faceHiddenBy: [] },
      fallback: null,
    };
    await markPropSheetDrawPending('proj', 'p1', { jobId: 'j1', description: 'd', references: [], fromRecord });
    expect(mockUpdateDoc).toHaveBeenCalledWith(
      { path: PROP_PATH },
      { sheetDrawPending: { jobId: 'j1', description: 'd', references: [], fromRecord } }
    );
  });

  it('fails on a deleted prop instead of creating a ghost doc', async () => {
    await expect(
      markPropSheetDrawPending('proj', 'p1', { jobId: 'j1', description: 'd', references: [] })
    ).rejects.toThrow();
    expect(store.has(PROP_PATH)).toBe(false);
  });
});

describe('applyPropSheetDraw (S4, R6, R8)', () => {
  const t1 = '2026-11-13T10:00:00.000Z';
  const t2 = '2026-11-13T11:00:00.000Z';

  it('keeps a pre-history image as one D6 entry and records the new draw from the pending record', async () => {
    store.set(
      PROP_PATH,
      propDoc({ sheetDrawPending: { jobId: 'j1', description: 'at submit', references: ['https://cdn/s.png'] } })
    );
    const res = await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1), fallback);

    const doc = prop();
    expect(doc).toMatchObject({
      designSheetImageRef: 'https://cdn/new1.png',
      designSheetPrompt: 'prompt j1',
      pushedToAssets: true,
      identitySheetSource: 'local',
      sheetDrawnAt: Date.parse(t1),
      sheetDrawPending: null,
      description: 'hero desc',
    });
    expect(doc.sheetDraw).toEqual({
      imageRef: 'https://cdn/new1.png',
      prompt: 'prompt j1',
      promptSourceKo: null,
      promptBasis: null,
      drawnAt: Date.parse(t1),
      references: ['https://cdn/s.png'],
      description: 'at submit',
    });
    expect(doc.sheetHistory).toEqual([
      {
        imageRef: 'https://cdn/old.png',
        prompt: 'old prompt',
        promptSourceKo: null,
        promptBasis: null,
        drawnAt: null,
        references: [],
        description: 'hero desc',
      },
    ]);
    expect(res?.history).toHaveLength(1);
    expect(res?.currentDraw.imageRef).toBe('https://cdn/new1.png');
  });

  it('C-12: the landed draw keeps what its pending record says it was drawn from, and nothing for another job', async () => {
    const fromRecord = { schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'not_approved' };
    store.set(PROP_PATH, propDoc({ sheetDrawPending: { jobId: 'j1', description: 'at submit', references: [], fromRecord } }));
    await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1), fallback);
    expect(prop().sheetDraw).toEqual({
      imageRef: 'https://cdn/new1.png', prompt: 'prompt j1', promptSourceKo: null, promptBasis: null,
      drawnAt: Date.parse(t1), references: [], description: 'at submit', fromRecord,
    });
    store.set(PROP_PATH, propDoc({ sheetDrawPending: { jobId: 'other', description: 'x', references: [], fromRecord } }));
    await applyPropSheetDraw('proj', 'p1', job('j2', 'https://cdn/new2.png', t2), fallback);
    expect(prop().sheetDraw).not.toHaveProperty('fromRecord');
  });

  it("falls back to the row's values when the pending record is for another job", async () => {
    store.set(PROP_PATH, propDoc({ sheetDrawPending: { jobId: 'other', description: 'x', references: [] } }));
    await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1), fallback);
    expect(prop().sheetDraw).toMatchObject({ description: 'row desc', references: ['https://cdn/row-ref.png'] });
  });

  it('appends exactly one entry per draw, and a replay appends nothing', async () => {
    store.set(PROP_PATH, propDoc());
    await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1), fallback);
    await applyPropSheetDraw('proj', 'p1', job('j2', 'https://cdn/new2.png', t2), fallback);
    expect(prop().sheetHistory?.map((e) => e.imageRef)).toEqual(['https://cdn/old.png', 'https://cdn/new1.png']);
    // The recorded draw leaves with its own drawnAt, not as a D6 snapshot.
    expect(prop().sheetHistory?.[1]).toMatchObject({ drawnAt: Date.parse(t1), description: 'row desc' });

    mockTxSet.mockClear();
    const replay = await applyPropSheetDraw('proj', 'p1', job('j2', 'https://cdn/new2.png', t2), fallback);
    const older = await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1), fallback);
    expect(replay).toBeNull();
    expect(older).toBeNull();
    expect(mockTxSet).not.toHaveBeenCalled();
    expect(prop().sheetHistory).toHaveLength(2);
  });

  it('is a no-op for a job with no image or a missing prop', async () => {
    store.set(PROP_PATH, propDoc());
    expect(await applyPropSheetDraw('proj', 'p1', job('j1', '', t1), fallback)).toBeNull();
    store.clear();
    expect(await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/x.png', t1), fallback)).toBeNull();
    expect(mockTxSet).not.toHaveBeenCalled();
  });

  it('keeps the doc prompt fields on the record', async () => {
    // The words drawn are the doc's edit, as a draw of an edited row sends them.
    store.set(PROP_PATH, propDoc({ designSheetPrompt: 'prompt j1', designSheetPromptSourceKo: 'ko', designSheetPromptBasis: 'basis' }));
    await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1), fallback);
    expect(prop().sheetDraw).toMatchObject({ promptSourceKo: 'ko', promptBasis: 'basis' });
  });

  // S3-005 review R-6: the job's prompt is what was sent; for a linked character it ends with the same-person sentence.
  describe('R-6: a prompt the PD edited stays as they wrote it', () => {
    const SENTENCE =
      "This is the same person as Mina, age 8. Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes.";
    const edited = (extra: Partial<PropDocument> = {}) =>
      propDoc({ designSheetPrompt: 'My own words.', designSheetPromptSourceKo: '내 말', designSheetPromptBasis: 'hero desc', ...extra });

    it('the sentence a linked draw added does not become part of the edit, its history or what the page shows', async () => {
      store.set(PROP_PATH, edited());
      const res = await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1, { prompt: `My own words. ${SENTENCE}` }), fallback);
      expect(prop()).toMatchObject({ designSheetPrompt: 'My own words.', designSheetPromptSourceKo: '내 말', designSheetPromptBasis: 'hero desc' });
      expect(prop().sheetDraw).toMatchObject({ prompt: 'My own words.', promptSourceKo: '내 말', promptBasis: 'hero desc' });
      expect(res).toMatchObject({ imageRef: 'https://cdn/new1.png', prompt: 'My own words.', promptSourceKo: '내 말' });
    });

    it('an edit saved while the drawing ran is kept; the drawing is recorded with the words it was drawn from', async () => {
      store.set(PROP_PATH, edited({ designSheetPrompt: 'Newer words.', designSheetPromptSourceKo: '새 말' }));
      const res = await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1, { prompt: `My own words. ${SENTENCE}` }), fallback);
      expect(prop().designSheetPrompt).toBe('Newer words.');
      // The record's Korean is never the newer edit's: a restore shows what it sends.
      expect(prop().sheetDraw).toMatchObject({ prompt: 'My own words.', promptSourceKo: null, promptBasis: 'hero desc' });
      expect(prop().designSheetPromptSourceKo).toBe('새 말');
      expect(res).toMatchObject({ prompt: 'Newer words.', promptSourceKo: '새 말' });
    });

    it('drawn, then restored: the edit comes back without the sentence', async () => {
      store.set(PROP_PATH, edited({ designSheetImageRef: '' }));
      await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1, { prompt: `My own words. ${SENTENCE}` }), fallback);
      await applyPropSheetDraw('proj', 'p1', job('j2', 'https://cdn/new2.png', t2, { prompt: `My own words. ${SENTENCE}` }), fallback);
      const res = await restorePropSheet('proj', 'p1', { entryImageRef: 'https://cdn/new1.png', baseImageRef: 'https://cdn/new2.png', stamp: Date.parse(t2) + 1 });
      expect(prop().designSheetPrompt).toBe('My own words.');
      expect(res.prompt).toBe('My own words.');
    });

    it('a record made before R-6 that holds the sentence is restored to the page without it', async () => {
      store.set(PROP_PATH, edited({
        designSheetImageRef: 'https://cdn/now.png',
        sheetHistory: [{ imageRef: 'https://cdn/then.png', prompt: `Then. ${SENTENCE}`, promptSourceKo: null, promptBasis: 'hero desc', drawnAt: 5, references: [], description: null }],
      } as Partial<PropDocument>));
      const res = await restorePropSheet('proj', 'p1', { entryImageRef: 'https://cdn/then.png', baseImageRef: 'https://cdn/now.png', stamp: 9 });
      expect(res.prompt).toBe('Then.');
    });

    it('an unedited prompt is recorded exactly as sent, as before', async () => {
      store.set(PROP_PATH, propDoc());
      const sent = `Built from the description. ${SENTENCE}`;
      const res = await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1, { prompt: sent }), fallback);
      expect(prop().designSheetPrompt).toBe(sent);
      expect(prop().sheetDraw).toMatchObject({ prompt: sent });
      expect(res!.prompt).toBe(sent);
    });

    it('words that only mention the sentence are left whole', async () => {
      const own = 'A boy. This is the same person as Mina, but younger. Red coat.';
      store.set(PROP_PATH, edited({ designSheetPrompt: own, designSheetPromptSourceKo: '' }));
      await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1, { prompt: own }), fallback);
      expect(prop().sheetDraw).toMatchObject({ prompt: own });
      expect(prop().designSheetPrompt).toBe(own);
    });

    it('only the sentence a draw adds at the end is taken off; other words, and the PD\'s own, stay', async () => {
      const own = `She is calm. ${SENTENCE} And she wears a red coat.`;
      store.set(PROP_PATH, edited({ designSheetPrompt: own, designSheetPromptSourceKo: '' }));
      await applyPropSheetDraw('proj', 'p1', job('j1', 'https://cdn/new1.png', t1, { prompt: `${own} ${SENTENCE}` }), fallback);
      expect(prop().designSheetPrompt).toBe(own);
      expect(prop().sheetDraw).toMatchObject({ prompt: own });
    });
  });
});

describe('restorePropSheet (S5, S7, R5)', () => {
  const older: Rc3SheetDraw = {
    imageRef: 'https://cdn/older.png',
    prompt: 'older prompt',
    promptSourceKo: null,
    promptBasis: null,
    drawnAt: 100,
    references: [],
    description: 'older desc',
  };
  const current: Rc3SheetDraw = { ...older, imageRef: 'https://cdn/old.png', prompt: 'old prompt', drawnAt: 200 };

  it('swaps, keeps the array length and leaves the description', async () => {
    store.set(PROP_PATH, propDoc({ sheetDraw: current, sheetHistory: [older], sheetDrawnAt: 200 }));
    const res = await restorePropSheet('proj', 'p1', {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/old.png',
      stamp: 5000,
    });
    expect(prop()).toMatchObject({
      designSheetImageRef: 'https://cdn/older.png',
      designSheetPrompt: 'older prompt',
      sheetDrawnAt: 5000,
      description: 'hero desc',
      sheetDraw: older,
      sheetHistory: [current],
    });
    expect(res.sheetDrawnAt).toBe(5000);
    expect(res.history).toEqual([current]);
  });

  it('a draw after a restore puts the restored image back into history with its own drawnAt', async () => {
    store.set(PROP_PATH, propDoc({ sheetDraw: current, sheetHistory: [older], sheetDrawnAt: 200 }));
    await restorePropSheet('proj', 'p1', { entryImageRef: older.imageRef, baseImageRef: 'https://cdn/old.png', stamp: 5000 });
    await applyPropSheetDraw('proj', 'p1', job('j3', 'https://cdn/new3.png', '2026-11-13T12:00:00.000Z'), fallback);
    expect(prop().sheetHistory).toEqual([current, older]);
  });

  it('refuses with sheet_changed and entry_not_found, writing nothing', async () => {
    store.set(PROP_PATH, propDoc({ sheetDraw: current, sheetHistory: [older] }));
    await expect(
      restorePropSheet('proj', 'p1', { entryImageRef: older.imageRef, baseImageRef: 'https://cdn/x.png', stamp: 1 })
    ).rejects.toMatchObject({ code: 'sheet_changed' });
    const missing = restorePropSheet('proj', 'p1', {
      entryImageRef: 'https://cdn/gone.png',
      baseImageRef: 'https://cdn/old.png',
      stamp: 1,
    });
    await expect(missing).rejects.toBeInstanceOf(Rc3SheetRestoreError);
    await expect(missing).rejects.toMatchObject({ code: 'entry_not_found' });
    expect(mockTxSet).not.toHaveBeenCalled();
  });

  it("writes and returns a stamp past the fresh doc's sheetDrawnAt when the passed one is behind", async () => {
    store.set(PROP_PATH, propDoc({ sheetDraw: current, sheetHistory: [older], sheetDrawnAt: 9000 }));
    const res = await restorePropSheet('proj', 'p1', {
      entryImageRef: older.imageRef,
      baseImageRef: 'https://cdn/old.png',
      stamp: 5000,
    });
    expect(prop().sheetDrawnAt).toBe(9001);
    expect(res.sheetDrawnAt).toBe(9001);
  });

  it('refuses with sheet_changed when the prop is gone', async () => {
    await expect(
      restorePropSheet('proj', 'p1', { entryImageRef: older.imageRef, baseImageRef: null, stamp: 1 })
    ).rejects.toMatchObject({ code: 'sheet_changed' });
  });
});

describe('applyBackgroundSheetDraw / restoreBackgroundSheet', () => {
  const wide = { angle: 'wide', imageRef: 'https://cdn/wide.webp', prompt: 'wide prompt' };
  const bgDoc = () => ({
    id: 'b1',
    name: 'Hall',
    description: 'bg desc',
    matchedLocationId: 'L_HALL',
    angles: [
      wide,
      { angle: 'medium', imageRef: 'https://cdn/m0.webp', prompt: 'p0', promptSourceKo: 'ko0', promptBasis: 'basis' },
    ],
    referenceImageRef: 'https://cdn/m0.webp',
  });

  it('rebuilds only the medium angle with the A merge rules and leaves other angles and fields', async () => {
    store.set(BG_PATH, bgDoc());
    await drawBg({
      imageRef: 'https://cdn/m1.webp',
      prompt: 'p1',
      description: 'bg desc',
      drawnAt: 1000,
      bgName: 'Hall',
    });
    const doc = bg();
    expect(doc.angles[0]).toEqual(wide);
    // #1161: the PD's edit (a basis is on the angle) stays as they wrote it, with its Korean.
    expect(doc.angles[1]).toEqual({
      angle: 'medium',
      imageRef: 'https://cdn/m1.webp',
      prompt: 'p0',
      promptBasis: 'basis',
      promptSourceKo: 'ko0',
      sheetDrawnAt: 1000,
    });
    expect(doc).toMatchObject({
      matchedLocationId: 'L_HALL',
      description: 'bg desc',
      referenceImageRef: 'https://cdn/m1.webp',
    });
    expect(doc.sheetDraw).toMatchObject({ imageRef: 'https://cdn/m1.webp', drawnAt: 1000, references: [], promptBasis: 'basis' });
    expect(doc.sheetHistory).toEqual([
      {
        imageRef: 'https://cdn/m0.webp',
        prompt: 'p0',
        promptSourceKo: 'ko0',
        promptBasis: 'basis',
        drawnAt: null,
        references: [],
        description: 'bg desc',
      },
    ]);
  });

  it('takes the drawn prompt and drops the Korean source when the PD never edited the angle', async () => {
    store.set(BG_PATH, {
      ...bgDoc(),
      angles: [wide, { angle: 'medium', imageRef: 'https://cdn/m0.webp', prompt: 'p0', promptSourceKo: 'ko0' }],
    });
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1000 });
    expect(bg().angles[1]).toEqual({ angle: 'medium', imageRef: 'https://cdn/m1.webp', prompt: 'p1', sheetDrawnAt: 1000 });
  });

  it('keeps the Korean source when the prompt is unchanged', async () => {
    store.set(BG_PATH, bgDoc());
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p0', description: null, drawnAt: 1 });
    expect(bg().angles[1].promptSourceKo).toBe('ko0');
  });

  it('R-6 (keepEdit): an edit saved while it drew stays, with its Korean; the record says what was drawn', async () => {
    store.set(BG_PATH, bgDoc());
    const res = await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1, keepEdit: true });
    expect(bg().angles[1]).toMatchObject({ imageRef: 'https://cdn/m1.webp', prompt: 'p0', promptSourceKo: 'ko0', promptBasis: 'basis' });
    expect(bg().sheetDraw).toMatchObject({ prompt: 'p1', promptSourceKo: null });
    expect(res).toMatchObject({ prompt: 'p0', promptSourceKo: 'ko0' });
  });

  it('R-6 (keepEdit): an angle the PD never edited takes the drawn prompt, as before', async () => {
    const doc = bgDoc();
    store.set(BG_PATH, { ...doc, angles: [wide, { angle: 'medium', imageRef: 'https://cdn/m0.webp', prompt: 'p0' }] });
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1, keepEdit: true });
    expect(bg().angles[1]).toMatchObject({ prompt: 'p1' });
  });

  it('creates the doc when missing, with no history', async () => {
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1 });
    expect(bg()).toMatchObject({ name: 'Background b1', description: '', sheetHistory: [] });
    expect(bg().angles).toHaveLength(1);
  });

  it('one entry per draw; a restore swaps, keeps the length, resets referenceImageRef and other angles stay', async () => {
    store.set(BG_PATH, bgDoc());
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1000 });
    await drawBg({ imageRef: 'https://cdn/m2.webp', prompt: 'p2', description: 'd', drawnAt: 2000 });
    expect(bg().sheetHistory?.map((e) => e.imageRef)).toEqual(['https://cdn/m0.webp', 'https://cdn/m1.webp']);

    const res = await restoreBackgroundSheet('proj', 'b1', {
      entryImageRef: 'https://cdn/m1.webp',
      baseImageRef: 'https://cdn/m2.webp',
      stamp: 3000,
    });
    const doc = bg();
    expect(doc.sheetHistory?.map((e) => e.imageRef)).toEqual(['https://cdn/m0.webp', 'https://cdn/m2.webp']);
    expect(doc.angles[0]).toEqual(wide);
    expect(doc.angles[1]).toMatchObject({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', sheetDrawnAt: 3000 });
    expect(doc.referenceImageRef).toBe('https://cdn/m1.webp');
    expect(doc.sheetDraw).toMatchObject({ imageRef: 'https://cdn/m1.webp', drawnAt: 1000 });
    expect(res.sheetDrawnAt).toBe(3000);
  });

  it('does not store the fixed medium.webp URL twice after a pipeline A redraw rewrites that key', async () => {
    const fixed = 'https://cdn/backgrounds/b1/medium.webp';
    const doc = bgDoc();
    doc.angles[1] = { ...doc.angles[1], imageRef: fixed };
    store.set(BG_PATH, { ...doc, referenceImageRef: fixed });
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1000 });
    expect(bg().sheetHistory?.map((e) => e.imageRef)).toEqual([fixed]);

    // Pipeline A redraws: the same fixed key, no ?t=, sheetDraw untouched.
    const afterA = bg();
    afterA.angles = afterA.angles.map((a) => (a.angle === 'medium' ? { ...a, imageRef: fixed, prompt: 'A prompt' } : a));
    store.set(BG_PATH, afterA as unknown as Record<string, unknown>);

    const res = await drawBg({
      imageRef: 'https://cdn/m2.webp',
      prompt: 'p2',
      description: 'd',
      drawnAt: 2000,
    });
    expect(bg().sheetHistory?.map((e) => e.imageRef)).toEqual([fixed]);
    // The existing entry is kept, not replaced by the second snapshot.
    expect(bg().sheetHistory?.[0]).toMatchObject({ prompt: 'p0' });
    expect(res!.history.map((e) => e.imageRef)).toEqual([fixed]);
  });

  it("writes a stamp past the medium angle's sheetDrawnAt when the passed one is behind", async () => {
    store.set(BG_PATH, bgDoc());
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 2000 });
    const res = await restoreBackgroundSheet('proj', 'b1', {
      entryImageRef: 'https://cdn/m0.webp',
      baseImageRef: 'https://cdn/m1.webp',
      stamp: 1500,
    });
    expect(bg().angles[1].sheetDrawnAt).toBe(2001);
    expect(res.sheetDrawnAt).toBe(2001);
  });

  it('refuses a background restore with both codes', async () => {
    store.set(BG_PATH, bgDoc());
    await expect(
      restoreBackgroundSheet('proj', 'b1', { entryImageRef: 'https://cdn/x.webp', baseImageRef: 'https://cdn/m0.webp', stamp: 1 })
    ).rejects.toMatchObject({ code: 'entry_not_found' });
    await expect(
      restoreBackgroundSheet('proj', 'b1', { entryImageRef: 'https://cdn/x.webp', baseImageRef: 'https://cdn/wide.webp', stamp: 1 })
    ).rejects.toBeInstanceOf(Rc3SheetRestoreError);
  });
});


// --- C-12 review C12-R-M2: a merge write never leaves another picture's `fromRecord` ----------------------------------

/** Firestore's `set(..., {merge: true})`: maps merged key by key, `deleteField()` removes the key, the rest replaced. */
function firestoreMerge(stored: unknown, patch: unknown): unknown {
  const isMap = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
  if (!isMap(stored) || !isMap(patch)) return patch;
  const out: Record<string, unknown> = { ...stored };
  for (const [k, v] of Object.entries(patch)) {
    if (isMap(v) && (v as Record<string, unknown>).__deleteField === true) delete out[k];
    else out[k] = firestoreMerge(stored[k], v);
  }
  return out;
}

describe('C-12: fromRecord follows its own picture through merge writes', () => {
  const FROM = {
    schema: 'rc4.sheet_from_record.v1',
    source: { recordKey: 'rec_1', stateKey: 'st_age', version: 3, digest: 'd', faceHiddenBy: [] as string[] },
    fallback: null,
  };
  const B = 'https://cdn/b.png';
  const A = 'https://cdn/a.png';
  const drawB = { imageRef: B, prompt: 'p', promptSourceKo: null, promptBasis: null, drawnAt: 20, references: [], description: 'card' };
  const drawA = { imageRef: A, prompt: 'old', promptSourceKo: null, promptBasis: null, drawnAt: 10, references: [], description: 'card' };
  const t3 = '2026-11-13T12:00:00.000Z';
  const lastSet = () => mockTxSet.mock.calls[mockTxSet.mock.calls.length - 1][1] as Record<string, any>;

  it('a restore of a picture with none removes the record-drawn picture\'s; its history entry keeps it (P2 case 1, 3)', async () => {
    const stored = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: { ...drawB, fromRecord: FROM }, sheetHistory: [drawA] });
    store.set(PROP_PATH, stored);
    const res = await restorePropSheet('proj', 'p1', { entryImageRef: A, baseImageRef: B, stamp: 30 });
    const patch = lastSet();
    expect(patch.sheetDraw.fromRecord).toBe(DELETE);
    const after = firestoreMerge(stored, patch) as Record<string, any>;
    expect(after.sheetDraw.imageRef).toBe(A);
    expect('fromRecord' in after.sheetDraw).toBe(false);
    expect(after.sheetHistory.find((e: { imageRef: string }) => e.imageRef === B).fromRecord).toEqual(FROM);
    expect(res.currentDraw).not.toHaveProperty('fromRecord');
  });

  it('a restore of a picture that was drawn from the record brings back its own', async () => {
    const own = { ...FROM, source: { ...FROM.source, version: 2 } };
    const stored = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: { ...drawB, fromRecord: FROM }, sheetHistory: [{ ...drawA, fromRecord: own }] });
    store.set(PROP_PATH, stored);
    const res = await restorePropSheet('proj', 'p1', { entryImageRef: A, baseImageRef: B, stamp: 30 });
    expect(lastSet().sheetDraw.fromRecord).toEqual(own);
    expect((firestoreMerge(stored, lastSet()) as Record<string, any>).sheetDraw.fromRecord).toEqual(own);
    expect(res.currentDraw.fromRecord).toEqual(own);
  });

  it('a draw without one (the switch off, the rollback) after one with it removes the stored one (P2 case 2, on the writer)', async () => {
    const stored = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: { ...drawB, fromRecord: FROM },
      sheetDrawPending: { jobId: 'j3', description: 'card', references: [] } });
    store.set(PROP_PATH, stored);
    const res = await applyPropSheetDraw('proj', 'p1', job('j3', 'https://cdn/c.png', t3), fallback);
    const patch = lastSet();
    expect(patch.sheetDraw.fromRecord).toBe(DELETE);
    const after = firestoreMerge(stored, patch) as Record<string, any>;
    expect('fromRecord' in after.sheetDraw).toBe(false);
    expect(after.sheetHistory.find((e: { imageRef: string }) => e.imageRef === B).fromRecord).toEqual(FROM);
    expect(res?.currentDraw).not.toHaveProperty('fromRecord');
  });

  it('a draw with one replaces the stored one whole: every key is written', async () => {
    const next = { schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'not_approved' };
    const stored = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: { ...drawB, fromRecord: FROM },
      sheetDrawPending: { jobId: 'j3', description: 'card', references: [], fromRecord: next } });
    store.set(PROP_PATH, stored);
    await applyPropSheetDraw('proj', 'p1', job('j3', 'https://cdn/c.png', t3), fallback);
    expect((firestoreMerge(stored, lastSet()) as Record<string, any>).sheetDraw.fromRecord).toEqual(next);
  });

  it('a document that never had one is written exactly as before (the switch-off path)', async () => {
    store.set(PROP_PATH, propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: drawB, sheetHistory: [drawA],
      sheetDrawPending: { jobId: 'j3', description: 'card', references: [] } }));
    await applyPropSheetDraw('proj', 'p1', job('j3', 'https://cdn/c.png', t3), fallback);
    expect(lastSet().sheetDraw).not.toHaveProperty('fromRecord');
    store.set(PROP_PATH, propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: drawB, sheetHistory: [drawA] }));
    await restorePropSheet('proj', 'p1', { entryImageRef: A, baseImageRef: B, stamp: 30 });
    expect(lastSet().sheetDraw).not.toHaveProperty('fromRecord');
    expect(JSON.stringify(mockTxSet.mock.calls)).not.toContain('fromRecord');
  });
});

// --- #1097 D12: a merge write never leaves another picture's `descriptionEn` ------------------------------------------

describe('#1097 D12: descriptionEn follows its own picture through merge writes', () => {
  const B = 'https://cdn/b.png';
  const A = 'https://cdn/a.png';
  const C = 'https://cdn/c.png';
  const drawB = { imageRef: B, prompt: 'p', promptSourceKo: null, promptBasis: null, drawnAt: 20, references: [], description: '붉은 머리', descriptionEn: 'Red hair' };
  const drawA = { imageRef: A, prompt: 'old', promptSourceKo: null, promptBasis: null, drawnAt: 10, references: [], description: 'English desc' };
  const t3 = '2026-11-13T12:00:00.000Z';
  const lastSet = () => mockTxSet.mock.calls[mockTxSet.mock.calls.length - 1][1] as Record<string, any>;

  it('a prop draw with no copy after one with a copy removes the stored copy', async () => {
    const stored = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: drawB,
      sheetDrawPending: { jobId: 'j3', description: 'English desc', references: [] } });
    store.set(PROP_PATH, stored);
    const res = await applyPropSheetDraw('proj', 'p1', job('j3', C, t3), fallback);
    expect(lastSet().sheetDraw.descriptionEn).toBe(DELETE);
    const after = firestoreMerge(stored, lastSet()) as Record<string, any>;
    expect('descriptionEn' in after.sheetDraw).toBe(false);
    expect(after.sheetHistory.find((e: { imageRef: string }) => e.imageRef === B).descriptionEn).toBe('Red hair');
    expect(res?.currentDraw).not.toHaveProperty('descriptionEn');
  });

  it('a prop draw with its own copy writes it; a prop restore brings back the entry\'s own, or removes the outgoing one', async () => {
    const stored = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: drawB,
      sheetDrawPending: { jobId: 'j3', description: '푸른 머리', descriptionEn: 'Blue hair', references: [] } });
    store.set(PROP_PATH, stored);
    await applyPropSheetDraw('proj', 'p1', job('j3', C, t3), fallback);
    expect((firestoreMerge(stored, lastSet()) as Record<string, any>).sheetDraw.descriptionEn).toBe('Blue hair');

    const before = propDoc({ designSheetImageRef: B, sheetDrawnAt: 20, sheetDraw: drawB, sheetHistory: [drawA] });
    store.set(PROP_PATH, before);
    const res = await restorePropSheet('proj', 'p1', { entryImageRef: A, baseImageRef: B, stamp: 30 });
    expect(lastSet().sheetDraw.descriptionEn).toBe(DELETE);
    const after = firestoreMerge(before, lastSet()) as Record<string, any>;
    expect('descriptionEn' in after.sheetDraw).toBe(false);
    expect(after.sheetHistory.find((e: { imageRef: string }) => e.imageRef === B).descriptionEn).toBe('Red hair');
    expect(res.currentDraw).not.toHaveProperty('descriptionEn');
  });

  it('a background draw and restore do the same', async () => {
    const medium = (imageRef: string) => ({ angle: 'medium', imageRef, prompt: 'p' });
    const stored = { id: 'b1', name: 'Hall', description: '복도', angles: [medium(B)], referenceImageRef: B, sheetDraw: drawB };
    store.set(BG_PATH, stored);
    const res = await drawBg({ imageRef: C, prompt: 'p2', description: 'Hall', drawnAt: 30 });
    expect(lastSet().sheetDraw.descriptionEn).toBe(DELETE);
    const after = firestoreMerge(stored, lastSet()) as Record<string, any>;
    expect('descriptionEn' in after.sheetDraw).toBe(false);
    expect(res!.currentDraw).not.toHaveProperty('descriptionEn');

    const before = { ...stored, sheetHistory: [drawA] };
    store.set(BG_PATH, before);
    await restoreBackgroundSheet('proj', 'b1', { entryImageRef: A, baseImageRef: B, stamp: 40 });
    expect('descriptionEn' in (firestoreMerge(before, lastSet()) as Record<string, any>).sheetDraw).toBe(false);
  });

  it('a document that never had one is written exactly as before', async () => {
    store.set(PROP_PATH, propDoc({ designSheetImageRef: A, sheetDrawnAt: 10, sheetDraw: drawA,
      sheetDrawPending: { jobId: 'j3', description: 'card', references: [] } }));
    await applyPropSheetDraw('proj', 'p1', job('j3', C, t3), fallback);
    expect(JSON.stringify(mockTxSet.mock.calls)).not.toContain('descriptionEn');
  });
});

describe('place draws as jobs (#1161)', () => {
  const bgBefore = () => ({
    id: 'b1',
    name: 'Hall',
    description: 'row text',
    angles: [{ angle: 'medium', imageRef: 'https://cdn/m0.webp', prompt: 'p0', sheetDrawnAt: 500 }],
    referenceImageRef: 'https://cdn/m0.webp',
  });

  it('records what the draw started from, and fails on a place that is gone', async () => {
    await expect(
      markBackgroundSheetDrawPending('proj', 'b1', { jobId: 'j1', description: 'd', prompt: 'p' })
    ).rejects.toThrow('not-found');
    store.set(BG_PATH, bgBefore());
    await markBackgroundSheetDrawPending('proj', 'b1', { jobId: 'j1', description: 'd', descriptionEn: 'den', prompt: 'p' });
    expect(store.get(BG_PATH)?.sheetDrawPending).toEqual({
      jobId: 'j1',
      description: 'd',
      descriptionEn: 'den',
      references: [],
      prompt: 'p',
    });
  });

  it('applies a job once: picture, history of the replaced one, stamp of completed_at, pending cleared', async () => {
    store.set(BG_PATH, {
      ...bgBefore(),
      sheetDrawPending: { jobId: 'j1', description: 'started from', references: [] },
    });
    const res = await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'row text', drawnAt: 1000, jobId: 'j1' });
    expect(res).toMatchObject({ imageRef: 'https://cdn/m1.webp', sheetDrawnAt: 1000 });
    const doc = bg();
    expect(doc.angles[0]).toMatchObject({ imageRef: 'https://cdn/m1.webp', sheetDrawnAt: 1000 });
    expect(doc.sheetDraw).toMatchObject({ imageRef: 'https://cdn/m1.webp', description: 'started from', drawnAt: 1000 });
    expect(doc.sheetHistory?.map((e) => e.imageRef)).toEqual(['https://cdn/m0.webp']);
    expect(store.get(BG_PATH)?.sheetDrawPending).toBeNull();
  });

  it('a replay writes nothing and returns null (reload, second tab)', async () => {
    store.set(BG_PATH, bgBefore());
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1000, jobId: 'j1' });
    mockTxSet.mockClear();
    const again = await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'd', drawnAt: 1000, jobId: 'j1' });
    expect(again).toBeNull();
    expect(mockTxSet).not.toHaveBeenCalled();
    expect(bg().sheetHistory).toHaveLength(1);
  });

  it('a job older than the picture on the place is not applied', async () => {
    store.set(BG_PATH, bgBefore());
    expect(await drawBg({ imageRef: 'https://cdn/old.webp', prompt: 'p', description: 'd', drawnAt: 400, jobId: 'old' })).toBeNull();
  });

  it("uses the row's text when the pending record is for another job", async () => {
    store.set(BG_PATH, { ...bgBefore(), sheetDrawPending: { jobId: 'other', description: 'not mine', references: [] } });
    await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'p1', description: 'row text', drawnAt: 1000, jobId: 'j1' });
    expect(bg().sheetDraw).toMatchObject({ description: 'row text' });
  });

  it('keeps a prompt edited while the place drew', async () => {
    store.set(BG_PATH, {
      ...bgBefore(),
      angles: [{ angle: 'medium', imageRef: 'https://cdn/m0.webp', prompt: 'my words', promptBasis: 'basis', sheetDrawnAt: 500 }],
    });
    const res = await drawBg({ imageRef: 'https://cdn/m1.webp', prompt: 'sent', description: 'd', drawnAt: 1000, jobId: 'j1' });
    expect(bg().angles[0]).toMatchObject({ prompt: 'my words', promptBasis: 'basis' });
    expect(bg().sheetDraw).toMatchObject({ prompt: 'sent' });
    expect(res).toMatchObject({ prompt: 'my words' });
  });
});
