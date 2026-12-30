import { beforeEach, expect, it, vi } from 'vitest';

const store = vi.hoisted(() => ({ doc: {} as Record<string, unknown> }));
vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('firebase/firestore', () => ({
  doc: vi.fn(), Timestamp: { now: () => 0 },
  runTransaction: async (_db: unknown, work: (t: unknown) => unknown) =>
    work({
      get: async () => ({ data: () => store.doc }),
      set: (_ref: unknown, patch: object) => Object.assign(store.doc, patch),
    }),
}));
vi.mock('../../s3', () => ({ deletePropImages: vi.fn() }));

import { saveComicStyle } from '../propDesigner';

const anchors = () => (store.doc.styleProfile as { anchors: string[] } | undefined)?.anchors;
beforeEach(() => {
  store.doc = {};
});

it('saves the style images once, so the second of two tabs changes nothing', async () => {
  expect(await saveComicStyle('p', ['a'], 'style', false)).toBe(true);
  expect(await saveComicStyle('p', ['b'], 'style', false)).toBe(false);
  expect(anchors()).toEqual(['a']);
});

it('does not give removed images back, but does when a person asks', async () => {
  store.doc = { comicStyleSet: true, styleProfile: { anchors: [], version: 3 } };
  expect(await saveComicStyle('p', ['a'], 'style', false)).toBe(false);
  expect(anchors()).toEqual([]);
  expect(await saveComicStyle('p', ['a'], 'style', true)).toBe(true);
  expect(anchors()).toEqual(['a']);
});

it('never replaces images the project has, and remembers the visit', async () => {
  store.doc = { styleProfile: { anchors: ['own'] } };
  expect(await saveComicStyle('p', ['a'], 'style', false)).toBe(false);
  expect(anchors()).toEqual(['own']);
  expect(store.doc.comicStyleSet).toBe(true);
});
