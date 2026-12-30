// @vitest-environment jsdom
/** #1209: hand edits of the panels of a comic, whose order and words become the story. Nothing reaches Firestore or S3. */
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const mithril = vi.hoisted(() => ({ projectType: 'manga-to-video-rc3' }));
const context = vi.hoisted(() => ({
  setStageResult: vi.fn(), currentProjectId: 'p', customApiKey: '', notifySplitterCropSaved: vi.fn(), uiMode: 'expert', uiModeHydrated: true,
}));
vi.mock('../../../MithrilContext', () => ({ useMithril: () => ({ ...context, ...mithril }) }));
const toast = vi.hoisted(() => ({ toast: vi.fn() }));
vi.mock('@/hooks/use-toast', () => ({ useToast: () => toast }));
vi.mock('pdfjs-dist', () => ({ GlobalWorkerOptions: {}, version: '0' }));
const orchestrator = vi.hoisted(() => ({ submitBatch: vi.fn(), cancelAllJobs: vi.fn(), pendingUpdates: [], clearPendingUpdates: vi.fn() }));
vi.mock('../usePanelSplitterOrchestrator', () => ({ usePanelSplitterOrchestrator: () => orchestrator }));
vi.mock('../../../services/firestore/jobQueue', () => ({ PanelSplitterJobStatus: {}, getAllProjectPanelSplitterJobs: async () => [], mapPanelSplitterJobToUpdate: vi.fn() }));
vi.mock('../../../services/s3/images', () => ({
  deleteI2VPageImage: vi.fn(), deleteI2VPanelImage: vi.fn(), clearAllI2VImages: vi.fn(), uploadI2VPageImage: vi.fn(),
  uploadI2VPanelImage: async () => 'https://cdn/new.webp',
}));
const db = vi.hoisted(() => ({ replaceMangaPanels: vi.fn(async () => {}), saveMangaPanel: vi.fn(async () => {}) }));
vi.mock('../../../services/firestore', () => ({
  ...db,
  getImageSplitterMeta: async () => ({ readingDirection: 'ltr' }),
  getMangaPages: async () => [{ id: 'page_0', originalPageId: 'a', pageIndex: 0, imageRef: 'https://x/a.png', fileName: 'a', status: 'completed', readingDirection: 'ltr', width: 10, height: 10 }],
  getMangaPanels: async () => [
    { id: 'panel_0', box_2d: [0, 0, 200, 1000], label: '1', imageRef: 'u0', storyboard: { text: 'one' } },
    { id: 'panel_1', box_2d: [600, 0, 900, 1000], label: '2', imageRef: 'u1', storyboard: { text: 'two' } },
  ],
  clearImageSplitter: vi.fn(), resetImageSplitterAnalysis: vi.fn(), resetMangaPageAnalysis: vi.fn(), deleteMangaPage: vi.fn(),
  saveMangaPage: vi.fn(), saveImageSplitterMeta: vi.fn(), updateMangaPagePanelCount: vi.fn(), recordPromptProvenance: vi.fn(),
}));

import { useImageSplitter } from '../useImageSplitter';

const open = async () => {
  const view = renderHook(() => useImageSplitter());
  await waitFor(() => expect(view.result.current.state.pages).toHaveLength(1));
  return view.result;
};
const drawn = { id: 'drawn', box_2d: [300, 0, 500, 1000] };

beforeEach(() => {
  mithril.projectType = 'manga-to-video-rc3';
  vi.clearAllMocks();
  vi.stubGlobal('fetch', vi.fn(async () => new Response('x')));
  vi.stubGlobal('Image', class {
    naturalWidth = 10; naturalHeight = 10; onload = () => {};
    set src(_: string) { queueMicrotask(() => this.onload()); }
  });
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage: vi.fn() } as never);
  vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/jpeg;base64,crop');
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('a drawn panel takes its reading place in a comic, on screen and stored', async () => {
  const splitter = await open();
  await act(() => splitter.current.addPanel(drawn));
  expect(splitter.current.state.pages[0].panels.map((p) => p.id)).toEqual(['panel_0', 'drawn', 'panel_1']);
  expect(db.replaceMangaPanels).toHaveBeenCalledWith('p', 0, [
    expect.objectContaining({ imageRef: 'u0' }), expect.objectContaining({ box_2d: drawn.box_2d }), expect.objectContaining({ imageRef: 'u1' }),
  ]);
});

it('a resized comic panel loses its old words, on screen and stored', async () => {
  const splitter = await open();
  act(() => splitter.current.updatePanel('panel_0', { box_2d: [0, 0, 300, 1000] }));
  expect(splitter.current.state.pages[0].panels.map((p) => p.storyboard?.text)).toEqual([undefined, 'two']);
  await act(() => splitter.current.cropAndUpdatePanelImage('panel_0'));
  expect(db.saveMangaPanel).not.toHaveBeenCalled();
  expect(db.replaceMangaPanels).toHaveBeenCalledWith('p', 0, [
    expect.objectContaining({ box_2d: [0, 0, 300, 1000], imageRef: 'https://cdn/new.webp', storyboard: undefined }),
    expect.objectContaining({ imageRef: 'u1', storyboard: { text: 'two' } }),
  ]);
});

it("today's manga projects keep both as they were", async () => {
  mithril.projectType = 'manga-to-video';
  const splitter = await open();
  await act(() => splitter.current.addPanel(drawn));
  expect(splitter.current.state.pages[0].panels.map((p) => p.id)).toEqual(['panel_0', 'panel_1', 'drawn']);
  act(() => splitter.current.updatePanel('panel_0', { box_2d: [0, 0, 300, 1000] }));
  expect(splitter.current.state.pages[0].panels[0].storyboard?.text).toBe('one');
  await act(() => splitter.current.cropAndUpdatePanelImage('panel_0'));
  expect(db.saveMangaPanel).toHaveBeenCalledWith('p', 0, 0, expect.objectContaining({ storyboard: { text: 'one' } }));
});
