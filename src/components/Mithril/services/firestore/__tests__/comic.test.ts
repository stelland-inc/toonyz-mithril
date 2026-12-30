import { expect, it, vi } from 'vitest';

const store = vi.hoisted(() => ({ getDocs: vi.fn() }));
vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('firebase/firestore', () => ({
  arrayUnion: vi.fn(), collection: vi.fn(), doc: vi.fn(), getDoc: vi.fn(), getDocs: store.getDocs,
  onSnapshot: vi.fn(), setDoc: vi.fn(), updateDoc: vi.fn(),
}));

import { panelsOfRun } from '../../../Comic/comicText';
import { getComicSources } from '../comic';

it('finds the current panel list when an earlier one has the same text (#1209)', async () => {
  const source = (pageId: string) => ({ partDigests: ['d'], roster: [], panels: [{ pageId }] });
  const docs = Object.entries({
    comic: { episodes: [{ id: 'e', chapterId: 'new' }] },
    data: {},
    source_a_old: source('old'),
    source_new: source('new'),
  }).map(([id, data]) => ({ id, data: () => data }));
  store.getDocs.mockResolvedValue({ docs });

  const sources = await getComicSources('p');

  expect(sources).toHaveLength(2);
  expect(panelsOfRun(sources, 'd', 1, new Set(['old', 'new']))).toEqual([{ pageId: 'new' }]);
});
