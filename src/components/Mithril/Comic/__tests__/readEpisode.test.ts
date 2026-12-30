import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const store = vi.hoisted(() => ({ comic: { episodes: [], roster: [] as unknown[] }, pages: {} as Record<string, unknown[]> }));
vi.mock('../../services/firestore/comic', () => ({
  getComic: async () => structuredClone(store.comic),
  getComicPages: async () => structuredClone(store.pages),
  saveComic: async (_: string, fields: object) => void Object.assign(store.comic, fields),
  saveComicPage: async (_: string, id: string, panels: unknown[]) => void (store.pages[id] = panels),
}));
vi.mock('../../services/firestore/promptProvenance', () => ({ recordPromptProvenance: vi.fn() }));

import { readEpisode, type ReadEpisodeInput } from '../readEpisode';

const page = (id: string) => ({
  id, previewUrl: id, fileName: id, width: 10, height: 10, status: 'completed' as const, readingDirection: 'rtl' as const,
  panels: [{ id: 'panel_0', box_2d: [0, 0, 500, 500], storyboard: { text: 'DIALOGUE: x: hi' } }],
});
const input = (ids: string[]): ReadEpisodeInput => ({
  projectId: 'p', pages: ids.map(page), episodeTexts: [],
  transcribe: vi.fn(async (pageIds: string[]) => Object.fromEntries(pageIds.map((id) => [id, page(id).panels]))),
  annotate: async (p) => `data:image/jpeg;base64,${p.id}`,
  crop: async () => 'data:image/jpeg;base64,crop',
});

let failing = '';
let failingPanel = '';
let skipped = false;
let name = 'Minjun';
const calls: string[] = [];
let language = '';

beforeEach(() => {
  store.comic = { episodes: [], roster: [] };
  store.pages = {};
  failing = '';
  failingPanel = '';
  skipped = false;
  name = 'Minjun';
  calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: { body: string }) => {
    const body = JSON.parse(init.body);
    calls.push(url.split('/').pop()!);
    if (url.endsWith('extract-characters')) {
      if (body.panels[0].panel_id === failingPanel) return Response.json({ error: 'x' }, { status: 500 });
      return Response.json({
        success: true,
        roster: [{ id: 'C1', name, description: 'd', reference_panel_id: body.panels[0].panel_id }],
        panel_assignments: body.panels.map((p: { panel_id: string }) => ({ panel_id: p.panel_id, character_ids: ['C1'] })),
      });
    }
    language = body.language;
    if (body.image === failing) return Response.json({ error: 'x' }, { status: 500 });
    return Response.json({
      success: true,
      characterNames: { C1: '민준' },
      panels: body.panels.map(() => skipped ? { action: '', lines: [], missing: true } : ({ action: 'a', lines: [{ kind: 'speech', speakerId: 'C1', text: 'hi' }] })),
    });
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe('readEpisode (R4, R5)', () => {
  it('keeps the other pages when one of three fails, and runs that page again', async () => {
    failing = 'b';
    expect(await readEpisode(input(['a', 'b', 'c']))).toMatchObject({ failed: ['b'], pages: { a: store.pages.a, c: store.pages.c } });
    expect(Object.keys(store.pages)).toEqual(['a', 'c']);
    failing = '';
    calls.length = 0;
    expect(await readEpisode(input(['a', 'b', 'c']))).toMatchObject({ failed: [] });
    expect(calls).toEqual(['extract-characters', 'name-speakers']);
  });

  it('keeps the other pages when one cannot be cropped', async () => {
    const crop = async (url: string) => {
      if (url === 'b') throw new Error('gone');
      return 'data:image/jpeg;base64,crop';
    };
    expect(await readEpisode({ ...input(['a', 'b', 'c']), crop })).toMatchObject({ failed: ['b'] });
    expect(Object.keys(store.pages)).toEqual(['a', 'c']);
  });

  it('keeps the other pages when one character request fails', async () => {
    failingPanel = 'p12:0'; // the second request of 12 panels
    const ids = Array.from({ length: 14 }, (_, i) => `p${i}`);
    expect(await readEpisode(input(ids))).toMatchObject({ failed: ['p12', 'p13'] });
    expect(Object.keys(store.pages)).toEqual(ids.slice(0, 12));
  });

  it("reads a page without the comic's words in the episode's language", async () => {
    await readEpisode(input(['a']));
    expect(language).toBe('English');
    await readEpisode({ ...input(['a']), redo: ['a:0'], episodeTexts: ['DIALOGUE: x: 어디 가?'] });
    expect(language).toBe('Korean');
  });

  it('never overwrites an edited panel unless asked', async () => {
    await readEpisode(input(['a']));
    Object.assign(store.pages.a[0] as object, { action: 'mine', edited: true });
    await readEpisode(input(['a']));
    expect(store.pages.a[0]).toMatchObject({ action: 'mine' });
    await readEpisode({ ...input(['a']), redo: ['a:0'] });
    expect(store.pages.a[0]).toMatchObject({ action: 'a', edited: false });
  });

  it('reads the words again for a panel asked for again, and for one whose box changed', async () => {
    const first = input(['a']);
    await readEpisode(first);
    expect(first.transcribe).not.toHaveBeenCalled();

    const again = { ...input(['a']), redo: ['a:0'] };
    await readEpisode(again);
    expect(again.transcribe).toHaveBeenCalledWith(['a']);

    const failed = { ...input(['a']), redo: ['a:0'], transcribe: async () => ({}) };
    expect(await readEpisode(failed)).toMatchObject({ failed: ['a'] });

    const changed = input(['a']);
    changed.pages[0].panels[0] = { id: 'panel_0', box_2d: [0, 0, 900, 900] } as never; // a resize drops the old words
    await readEpisode(changed);
    expect(changed.transcribe).toHaveBeenCalledWith(['a']);
  });

  it('marks a panel the model skipped', async () => {
    skipped = true;
    const silent = input(['a']);
    silent.pages[0].panels[0].storyboard!.text = 'VISUAL: a door';
    await readEpisode(silent);
    expect(store.pages.a[0]).toMatchObject({ action: '', lines: [], missedWords: true });
  });

  it("names new people in the comic's language and keeps them in the next episode", async () => {
    await readEpisode(input(['a']));
    expect(store.comic.roster).toMatchObject([{ id: 'C1', name: '민준' }]);
    name = 'Other';
    await readEpisode(input(['z']));
    expect(store.comic.roster).toMatchObject([{ id: 'C1', name: '민준' }]);
  });
});
