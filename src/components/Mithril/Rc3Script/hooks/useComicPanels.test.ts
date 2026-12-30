// @vitest-environment jsdom
import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const store = vi.hoisted(() => ({ sources: vi.fn(), pages: vi.fn(), prop: vi.fn(), background: vi.fn() }));
vi.mock('../../services/firestore/comic', () => ({ getComicSources: store.sources }));
vi.mock('../../services/firestore/imageSplitter', () => ({ getMangaPages: store.pages }));
vi.mock('../../services/s3', () => ({ uploadPropReferenceImage: store.prop, uploadBackgroundImage: store.background }));

import type { Rc3Run } from '../../services/firestore/types';
import { storeComicCrop, useComicPanels } from './useComicPanels';

const run = { id: 'r', source: { textDigest: 'd', paragraphCount: 2 } } as unknown as Rc3Run;
const panel = (pageId: string) => ({ pageId, pageImageUrl: '', box: [0, 0, 1, 1], characterIds: [], sfx: [] });
const source = { partDigests: ['d'], roster: [{ id: 'R' }], panels: [panel('a'), panel('gone')] };
const WEBTOON = 'webtoon-to-video-rc3';
const read = () => renderHook(() => useComicPanels('p', run, WEBTOON));

beforeEach(() => {
  vi.clearAllMocks();
  store.sources.mockResolvedValue([source]);
  store.pages.mockResolvedValue([{ id: 'page_0', originalPageId: 'a' }]);
});
afterEach(cleanup);

describe('useComicPanels (P3)', () => {
  it('reads once per run, and empties the panel of a deleted page', async () => {
    const view = read();
    await waitFor(() => expect(view.result.current.status).toBe('ready'));
    view.rerender();
    expect(view.result.current).toEqual({ status: 'ready', panels: [source.panels[0], null], roster: source.roster });
    expect(store.sources).toHaveBeenCalledTimes(1);
  });

  it('says when the counts differ', async () => {
    store.sources.mockResolvedValue([{ ...source, panels: [] }]);
    const view = read();
    await waitFor(() => expect(view.result.current.status).toBe('unmatched'));
  });

  it('never turns a failed read into no panels', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    store.sources.mockRejectedValue(new Error('offline'));
    const view = read();
    await waitFor(() => expect(view.result.current.status).toBe('failed'));
  });

  it.each(['manga-to-video-rc3', 'text-to-video-rc3', undefined])('reads nothing for %s', (type) => {
    const view = renderHook(() => useComicPanels('p', run, type));
    expect(view.result.current).toEqual({ status: 'off' });
    expect(store.sources).not.toHaveBeenCalled();
    expect(store.pages).not.toHaveBeenCalled();
  });
});

describe('storeComicCrop (E9)', () => {
  it('gives two panels of one place two files, never the reference file', async () => {
    await storeComicCrop('p', 'background', 'bg', 'data:image/jpeg;base64,AA');
    await storeComicCrop('p', 'background', 'bg', 'data:image/jpeg;base64,BB');
    const [first, second] = store.background.mock.calls;
    expect(first).toEqual(['p', 'bg', expect.stringMatching(/^panel-/), 'AA', 'image/jpeg']);
    expect(second[2]).not.toBe(first[2]);
  });

  it("stores a character's crop as a reference file of its own", async () => {
    await storeComicCrop('p', 'character', 'doc', 'data:image/jpeg;base64,AA');
    expect(store.prop).toHaveBeenCalledWith('p', 'doc', 'AA', 'image/jpeg', expect.stringMatching(/^panel-/));
  });
});
