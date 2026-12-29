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
  projectId: 'p', pages: ids.map(page),
  transcribe: vi.fn(async () => ({})),
  annotate: async (p) => `data:image/jpeg;base64,${p.id}`,
  crop: async () => 'data:image/jpeg;base64,crop',
});

let failing = '';
let name = 'Minjun';
const calls: string[] = [];

beforeEach(() => {
  store.comic = { episodes: [], roster: [] };
  store.pages = {};
  failing = '';
  name = 'Minjun';
  calls.length = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: { body: string }) => {
    const body = JSON.parse(init.body);
    calls.push(url.split('/').pop()!);
    if (url.endsWith('extract-characters')) {
      return Response.json({
        success: true,
        roster: [{ id: 'C1', name, description: 'd', reference_panel_id: body.panels[0].panel_id }],
        panel_assignments: body.panels.map((p: { panel_id: string }) => ({ panel_id: p.panel_id, character_ids: ['C1'] })),
      });
    }
    if (body.image === failing) return Response.json({ error: 'x' }, { status: 500 });
    return Response.json({
      success: true,
      characterNames: { C1: '민준' },
      panels: body.panels.map(() => ({ action: 'a', lines: [{ kind: 'speech', speakerId: 'C1', text: 'hi' }] })),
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

  it('never overwrites an edited panel unless asked', async () => {
    await readEpisode(input(['a']));
    Object.assign(store.pages.a[0] as object, { action: 'mine', edited: true });
    await readEpisode(input(['a']));
    expect(store.pages.a[0]).toMatchObject({ action: 'mine' });
    await readEpisode({ ...input(['a']), redo: ['a:0'] });
    expect(store.pages.a[0]).toMatchObject({ action: 'a', edited: false });
  });

  it("names new people in the comic's language and keeps them in the next episode", async () => {
    await readEpisode(input(['a']));
    expect(store.comic.roster).toMatchObject([{ id: 'C1', name: '민준' }]);
    name = 'Other';
    await readEpisode(input(['z']));
    expect(store.comic.roster).toMatchObject([{ id: 'C1', name: '민준' }]);
  });
});
