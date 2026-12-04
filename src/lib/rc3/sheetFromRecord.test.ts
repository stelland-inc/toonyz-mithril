import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  buildCharacterIdentitySheetPrompt,
  getCharacterDesignSheetPrompt,
  getCharacterSheetFromRecordPrompt,
} from '@/components/Mithril/PropDesigner/types';
import { rc3PropSheetPrompt, rc3RecordRow, rc3RecordSheetPrompt } from '@/components/Mithril/Rc3Script/utils/sheetPrompt';
import type { Rc3SheetRow } from '@/components/Mithril/Rc3Script/utils/sheets';
import {
  fetchRc3SheetLooks,
  fromRecordOf,
  NO_RUN,
  parseSheetLooks,
  READ_FAILED,
  SHEET_FROM_RECORD_SCHEMA,
  sheetLookFor,
  sheetLooksBackendQuery,
} from './sheetFromRecord';

/** C-12 (S3-202): the server's answer as the page reads it, the new template function, and what a draw records. */

const SOURCE = { id: 'C_MINA', recordKey: 'rec_1', stateKey: 'st_age', version: 3, digest: 'abc', faceHiddenBy: ['rule'] };
const answer = (extra: Record<string, unknown> = {}) => ({
  schema: SHEET_FROM_RECORD_SCHEMA,
  language: 'en',
  refused: null,
  looks: { C_MINA: { text: 'hair silver; eyes grey.', source: SOURCE } },
  fallback: [{ id: 'C_JUN', reason: 'not_approved' }],
  ...extra,
});

const row = (extra: Partial<Rc3SheetRow> = {}): Rc3SheetRow => ({
  kind: 'character', id: 'C_MINA', label: 'Mina', description: 'Mina. Long black hair. Cheerful.', glossaryDescription: null,
  prompt: 'my edit', promptSourceKo: 'ko', promptBasis: 'basis', referenceImageRefs: [], sheetDrawnAt: null, docId: 'p1',
  imageRef: 'https://cdn/a.png', inGlossary: true,
  currentDraw: { imageRef: 'https://cdn/a.png', prompt: 'p', promptSourceKo: null, promptBasis: null, drawnAt: 1, references: [], description: 'old' },
  history: [],
  ...extra,
});

afterEach(() => vi.unstubAllGlobals());

describe('parseSheetLooks', () => {
  it('reads the answer as the server writes it', () => {
    expect(parseSheetLooks(answer())).toEqual({
      refused: null,
      looks: {
        C_MINA: {
          text: 'hair silver; eyes grey.',
          source: { recordKey: 'rec_1', stateKey: 'st_age', version: 3, digest: 'abc', faceHiddenBy: ['rule'] },
        },
      },
      fallback: { C_JUN: 'not_approved' },
    });
    expect(parseSheetLooks(answer({ refused: 'NOT_OPTED_IN', looks: {}, fallback: [] }))).toEqual({
      refused: 'NOT_OPTED_IN', looks: {}, fallback: {},
    });
  });

  it('an answer that is not exactly one is no answer: every sheet is drawn as today', () => {
    for (const body of [
      null, 'x', [], {}, answer({ schema: 'rc4.sheet_from_record.v2' }), answer({ looks: [] }), answer({ fallback: {} }),
      answer({ looks: { C_MINA: { text: '  ', source: SOURCE } } }),
      answer({ looks: { C_MINA: { text: 3, source: SOURCE } } }),
      answer({ looks: { C_MINA: { text: 'x' } } }),
      answer({ looks: { C_MINA: { text: 'x', source: { ...SOURCE, recordKey: '' } } } }),
      answer({ looks: { C_MINA: { text: 'x', source: { ...SOURCE, faceHiddenBy: 'rule' } } } }),
      answer({ looks: { C_MINA: { text: 'x', source: { ...SOURCE, faceHiddenBy: [1] } } } }),
      answer({ looks: { C_MINA: 'x' } }),
    ]) {
      expect(parseSheetLooks(body)).toBeNull();
    }
  });

  it('keeps only what a source may hold, and drops a fallback entry it cannot read', () => {
    const odd = parseSheetLooks(
      answer({
        looks: { C_MINA: { text: 'x', source: { ...SOURCE, stateKey: 7, version: 1.5, digest: null, extra: 'no' } } },
        fallback: [{ id: 'A', reason: 'r' }, { id: '', reason: 'r' }, { id: 'B' }, 'C'],
      })
    )!;
    expect(odd.looks.C_MINA.source).toEqual({ recordKey: 'rec_1', stateKey: null, version: null, digest: null, faceHiddenBy: ['rule'] });
    expect(odd.fallback).toEqual({ A: 'r' });
    expect(parseSheetLooks(answer({ refused: 5 }))!.refused).toBeNull();
  });
});

describe('sheetLookFor and fromRecordOf', () => {
  const looks = parseSheetLooks(answer())!;

  it('finds a look by script ID only', () => {
    expect(sheetLookFor(looks, 'C_MINA')!.text).toBe('hair silver; eyes grey.');
    expect(sheetLookFor(looks, 'C_JUN')).toBeNull();
    expect(sheetLookFor(looks, 'toString')).toBeNull();
    expect(sheetLookFor(null, 'C_MINA')).toBeNull();
  });

  it('records the version a draw used, or why it was drawn as today', () => {
    expect(fromRecordOf(looks, 'C_MINA')).toEqual({
      schema: SHEET_FROM_RECORD_SCHEMA,
      source: { recordKey: 'rec_1', stateKey: 'st_age', version: 3, digest: 'abc', faceHiddenBy: ['rule'] },
      fallback: null,
    });
    expect(fromRecordOf(looks, 'C_JUN')).toEqual({ schema: SHEET_FROM_RECORD_SCHEMA, source: null, fallback: 'not_approved' });
    expect(fromRecordOf(looks, 'C_NEW').fallback).toBe('no_record');
    expect(fromRecordOf(parseSheetLooks(answer({ refused: 'OFF', looks: {}, fallback: [] }))!, 'C_MINA').fallback).toBe('OFF');
    // A refusal of the whole read wins over an ID's own reason.
    expect(fromRecordOf(parseSheetLooks(answer({ refused: 'NOT_OPTED_IN', looks: {} }))!, 'C_JUN').fallback).toBe('NOT_OPTED_IN');
    expect(fromRecordOf(READ_FAILED, 'C_MINA')).toEqual({ schema: SHEET_FROM_RECORD_SCHEMA, source: null, fallback: 'page_read_failed' });
    expect(fromRecordOf(NO_RUN, 'C_MINA').fallback).toBe('page_no_run');
    // The record is its own copy.
    const recorded = fromRecordOf(looks, 'C_MINA');
    recorded.source!.faceHiddenBy.push('x');
    expect(looks.looks.C_MINA.source.faceHiddenBy).toEqual(['rule']);
  });
});

describe('fetchRc3SheetLooks', () => {
  it('reads the run of the project through the proxy', async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, status: 200, json: async () => answer() }));
    vi.stubGlobal('fetch', fetchMock);
    expect((await fetchRc3SheetLooks('proj 1', 'run&1')).looks.C_MINA.text).toBe('hair silver; eyes grey.');
    expect(fetchMock).toHaveBeenCalledWith('/api/rc4-sheet-looks?projectId=proj+1&runId=run%261');
  });

  it('throws on a refusal, an unreadable body or an answer that is not one', async () => {
    for (const reply of [
      { ok: false, status: 404, json: async () => ({ error: 'Sheets from records are off' }) },
      { ok: false, status: 500, json: async () => { throw new Error('no json'); } },
      { ok: true, status: 200, json: async () => ({ looks: {} }) },
    ]) {
      vi.stubGlobal('fetch', vi.fn(async () => reply));
      await expect(fetchRc3SheetLooks('p', 'r')).rejects.toThrow();
    }
  });

  it('a refusal is never read as an answer, even with an answer in its body', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 409, json: async () => answer() })));
    await expect(fetchRc3SheetLooks('p', 'r')).rejects.toThrow('The approved looks could not be read.');
  });

  it('the proxy passes the project and the run only', () => {
    const query = sheetLooksBackendQuery(new URLSearchParams('projectId=p1&runId=r1&by=u9&record_key=x'));
    expect(query.toString()).toBe('project_id=p1&run_id=r1');
    expect(sheetLooksBackendQuery(new URLSearchParams('')).toString()).toBe('project_id=&run_id=');
  });
});

describe('the new template function (C-12) beside the old ones', () => {
  it('is the identity sheet with the look as its whole description', () => {
    for (const anchor of [false, true]) {
      for (const textFree of [false, true]) {
        expect(getCharacterSheetFromRecordPrompt('Mina', 'hair silver.', 'Drama', anchor, textFree)).toBe(
          buildCharacterIdentitySheetPrompt({ name: 'Mina', description: 'hair silver.', genre: 'Drama', identityAnchor: anchor, textFree })
        );
      }
    }
  });

  it('adds no gender word, no card line and no glossary text, which the old function does', () => {
    const old = getCharacterDesignSheetPrompt(
      { name: 'Mina', description: 'Long black hair', csvDescription: 'From the CSV', gender: 'Female', genderSource: 'source' },
      'Drama', 'webtoon'
    );
    expect(old).toContain('Female. From the CSV. Long black hair.');
    const made = getCharacterSheetFromRecordPrompt('Mina', 'hair silver.', 'Drama');
    for (const word of ['Female', 'CSV', 'Long black hair']) expect(made).not.toContain(word);
    expect(made).toContain('identical across every panel. hair silver. Drama.');
  });

  it('the record prompt of a row is the record template plus what the row prompt adds (anchor, text-free, style)', () => {
    const ctx = { style: 'webtoon style', genre: 'Drama', identityAssets: true };
    const sent = rc3RecordSheetPrompt(row({ referenceImageRefs: ['https://cdn/r.png'] }), false, ctx, 'hair silver.');
    expect(sent).toBe(`${getCharacterSheetFromRecordPrompt('Mina', 'hair silver.', 'Drama', true, true)} Style: webtoon style`);
    expect(rc3RecordSheetPrompt(row(), true, { ...ctx, style: '' }, 'hair silver.')).toBe(
      getCharacterSheetFromRecordPrompt('Mina', 'hair silver.', 'Drama', true, true)
    );
    expect(rc3RecordSheetPrompt(row(), false, { ...ctx, identityAssets: false }, 'x.')).toContain('DO NOT CHANGE');
    // The same row's old prompt carries its card line; the record's never does.
    expect(rc3PropSheetPrompt(row(), false, ctx)).toContain('Cheerful');
    expect(sent).not.toContain('Cheerful');
  });

  it('the record row drops the PD edit and the current picture record, and keeps everything else', () => {
    const before = row({ referenceImageRefs: ['https://cdn/r.png'] });
    const after = rc3RecordRow(before);
    expect(after).toEqual({ ...before, prompt: null, promptSourceKo: null, promptBasis: null, currentDraw: null });
    expect(before.prompt).toBe('my edit');
  });
});
