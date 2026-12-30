// @vitest-environment jsdom
/** The Comic step's page (#1209 steps 7-9). The splitter, Firestore and S3 are in memory; the reading has its own tests. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { ComicPanel } from '../comicText';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const store = vi.hoisted(() => ({
  comic: { episodes: [] as Array<Record<string, unknown>>, roster: [] as unknown[] },
  pages: {} as Record<string, unknown[]>,
  setup: null as null | { chapters: Array<{ id: string }> },
  sources: {} as Record<string, { panels: unknown[] }>,
  scripts: false,
  failing: '',
}));
const failIf = vi.hoisted(() => (what: string) => {
  if (store.failing === what) throw new Error(`${what} failed`);
});
vi.mock('../../services/firestore/comic', () => ({
  getComic: async () => structuredClone(store.comic),
  getComicPages: async () => structuredClone(store.pages),
  saveComic: async (_: string, fields: object) => void Object.assign(store.comic, structuredClone(fields)),
  saveComicPage: async (_: string, id: string, panels: unknown[]) => {
    failIf('page');
    store.pages[id] = structuredClone(panels);
  },
  saveComicSource: async (_: string, id: string, source: { panels: unknown[] }) => {
    failIf('source');
    store.sources[id] = source;
  },
}));
vi.mock('../../services/firestore/idConverter', () => ({
  getIdConverter: async () => structuredClone(store.setup),
  updateIdConverter: async (_: string, input: object) => {
    failIf('list');
    store.setup = { ...store.setup, ...input } as typeof store.setup;
  },
}));
vi.mock('../../services/firestore/downstream', () => ({ hasDownstreamOutput: async () => store.scripts }));
vi.mock('@/lib/digest', () => ({ sha256Hex: async (text: string) => `d:${text}` }));
const context = vi.hoisted(() => ({ currentProjectId: 'p', projectType: 'manga-to-video-rc3', customApiKey: '' }));
vi.mock('../../MithrilContext', () => ({ useMithril: () => context }));
vi.mock('../readEpisode', () => ({ readEpisode: vi.fn() }));

const box = [0, 0, 1000, 1000];
const page = (id: string) => ({
  id, fileName: `${id}.png`, previewUrl: `https://x/${id}.png?t=1`, status: 'completed', readingDirection: 'rtl', width: 10, height: 10,
  panels: [{ id: 'panel_0', box_2d: box, storyboard: { text: 'NARRATION: x' } }],
});
const splitter = vi.hoisted(() => ({ pages: [] as Array<{ id: string }>, removed: [] as string[] }));
vi.mock('../../ImageToVideo/ImageSplitter/useImageSplitter', async () => {
  const { useState } = await import('react');
  return {
    useImageSplitter: () => {
      const [pages, setPages] = useState(splitter.pages);
      const [activePageId, setActivePage] = useState<string | null>(null);
      return {
        state: { pages, activePageId }, setActivePage, setReadingDirection: vi.fn(), isAnalyzingScript: false,
        upload: async (files: Array<{ id: string }>, onAdded: (ids: string[]) => void) => {
          setPages((all) => [...all, ...files]);
          onAdded(files.map((f) => f.id));
        },
        remove: async (id: string) => {
          splitter.removed.push(id);
          setPages((all) => all.filter((p) => p.id !== id));
        },
      };
    },
  };
});
vi.mock('../../ImageToVideo/ImageSplitter', () => ({
  ImageSplitterView: ({ splitter: s }: { splitter: { state: { pages: Array<{ id: string }> }; upload: (files: unknown) => void } }) => (
    <div>
      <output>{s.state.pages.map((p) => p.id).join(',')}</output>
      <button onClick={() => s.upload([page('new')])}>upload</button>
    </div>
  ),
}));

import ComicStep from '..';

const checked = (text: string, fields: Partial<ComicPanel> = {}): ComicPanel => ({
  box, characterIds: [], action: '', lines: [{ kind: 'narration', text, check: false }], edited: false, leftOut: false, ...fields,
});
const chapter = (id: string) => ({ id, fileName: `${id}.txt`, key: id, url: id, charCount: 1 });
const story = (text: string) => `Narration: "${text}"`;
const listed = () => store.setup?.chapters.map((c) => c.id);
const episode = (id: string) => store.comic.episodes.find((e) => e.id === id)!;

const open = async () => {
  const view = render(<LanguageProvider><ComicStep /></LanguageProvider>);
  await screen.findByRole('button', { name: t('rc3_comic_use') });
  return view;
};
const press = async (name: string | RegExp) => {
  await act(async () => void fireEvent.click(screen.getByRole('button', { name })));
};
const type = async (element: HTMLElement, value: string) => {
  await act(async () => void fireEvent.change(element, { target: { value } }));
};

beforeEach(() => {
  store.comic = {
    episodes: ['1', '2', '3'].map((n) => ({ id: `e${n}`, name: `ep${n}`, pageIds: [`p${n}`] })),
    roster: [{ id: 'C1', name: 'Min', description: 'tall', referencePageId: 'p1', referenceBox: box }],
  };
  store.pages = { p1: [checked('one')], p2: [checked('two')], p3: [checked('three')] };
  store.setup = null;
  store.sources = {};
  store.scripts = false;
  store.failing = '';
  splitter.pages = ['p1', 'p2', 'p3'].map(page);
  splitter.removed = [];
  let n = 0;
  vi.stubGlobal('fetch', vi.fn(async () => {
    if (store.failing === 'text') return Response.json({ error: 'text failed' }, { status: 500 });
    return Response.json({ success: true, url: `u${++n}` });
  }));
  vi.spyOn(window, 'confirm').mockReturnValue(true);
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** Every episode used as a story, in the given order of files. */
const useAll = (order = ['c1', 'c2', 'c3']) => {
  store.comic.episodes.forEach((e, i) => Object.assign(e, { chapterId: `c${i + 1}`, textDigest: `d:${story(['one', 'two', 'three'][i])}`, stale: false }));
  store.setup = { chapters: order.map(chapter) };
};

describe('episodes (R20, R23, D15)', () => {
  it('uploads into the open episode only', async () => {
    await open();
    await press('ep2');
    expect(screen.getByText('p2')).toBeTruthy();
    await press('upload');
    expect(store.comic.episodes.map((e) => e.pageIds)).toEqual([['p1'], ['p2', 'new'], ['p3']]);
    expect(Object.keys(store.pages)).toEqual(['p1', 'p2', 'p3']);
  });

  it("removes one episode with its pages and file, and nothing of another's", async () => {
    useAll();
    await open();
    await press(/^ep2/);
    await press(t('rc3_comic_remove_episode'));
    await waitFor(() => expect(store.comic.episodes.map((e) => e.id)).toEqual(['e1', 'e3']));
    expect(splitter.removed).toEqual(['p2']);
    expect(listed()).toEqual(['c1', 'c3']);
  });

  it("offers a page that is in no episode, and shows Story setup's order", async () => {
    useAll(['c3', 'c1', 'c2']);
    splitter.pages.push(page('lost'));
    await open();
    expect(screen.getAllByRole('button', { name: /^ep\d ✓/ }).map((b) => b.textContent?.slice(0, 3))).toEqual(['ep3', 'ep1', 'ep2']);
    await press(t('rc3_comic_add_to').replace('{name}', 'ep3'));
    expect(episode('e3').pageIds).toEqual(['p3', 'lost']);
  });
});

describe('Check (R7-R9)', () => {
  const check = async () => {
    const view = await open();
    await press(t('rc3_comic_view_check'));
    return view;
  };
  const saved = () => store.pages.p1[0] as ComicPanel;

  it('saves every kind of edit, and shows them after a reload', async () => {
    store.pages.p1 = [checked('one', { missedWords: true })];
    const view = await check();
    expect((screen.getByRole('button', { name: t('rc3_comic_use') }) as HTMLButtonElement).disabled).toBe(true);
    await press(t('rc3_comic_looks_right'));
    await type(screen.getByRole('textbox', { name: t('rc3_comic_action') }), 'He runs.');
    await press(t('rc3_comic_add_line'));
    await type(screen.getAllByRole('textbox', { name: t('rc3_comic_words') })[1], 'hey');
    // A spoken line without a speaker still has to be checked.
    expect(view.container.querySelector('[data-needs-check="true"]')).toBeTruthy();
    await type(screen.getByRole('combobox', { name: t('rc3_comic_speaker') }), 'Min');
    await type(screen.getAllByRole('combobox', { name: t('rc3_comic_kind') })[1], 'thought');
    await press(t('rc3_comic_add_line'));
    fireEvent.click(screen.getAllByRole('button', { name: t('rc3_comic_remove_line') })[2]);
    fireEvent.click(screen.getAllByRole('button', { name: t('rc3_comic_move_up') })[1]);
    view.unmount(); // leaving writes what is pending
    await waitFor(() => expect(saved()).toMatchObject({
      action: 'He runs.', edited: true, missedWords: false,
      lines: [{ kind: 'thought', speakerId: 'C1', text: 'hey', check: false }, { kind: 'narration', text: 'one' }],
    }));

    await check();
    expect(screen.getAllByRole('textbox', { name: t('rc3_comic_words') }).map((e) => (e as HTMLTextAreaElement).value)).toEqual(['hey', 'one']);
    fireEvent.click(screen.getByRole('checkbox', { name: t('rc3_comic_leave_out') }));
    expect(screen.getByText(t('rc3_comic_block_empty'))).toBeTruthy();
  });

  it('keeps an edit on screen when its save fails, and saves it on a second try', async () => {
    await check();
    store.failing = 'page';
    await type(screen.getByRole('textbox', { name: t('rc3_comic_words') }), 'mine');
    const alert = await screen.findByRole('alert', {}, { timeout: 3000 });
    expect((screen.getByRole('textbox', { name: t('rc3_comic_words') }) as HTMLTextAreaElement).value).toBe('mine');
    expect(saved().lines[0].text).toBe('one');
    store.failing = '';
    fireEvent.click(within(alert).getByRole('button', { name: t('rc3_comic_retry') }));
    await waitFor(() => expect(saved().lines[0].text).toBe('mine'));
  });

  it('renames a character in every episode; the used ones then say they changed', async () => {
    const line = { kind: 'speech' as const, speakerId: 'C1', text: 'hi', check: false };
    store.pages = { p1: [checked('', { lines: [line] })], p2: [checked('', { lines: [line] })], p3: [checked('three')] };
    useAll();
    episode('e1').textDigest = episode('e2').textDigest = 'd:Min: "hi"';
    await check();
    expect(store.comic.episodes.map((e) => !!e.stale)).toEqual([false, false, false]);
    const name = screen.getByRole('textbox', { name: 'tall' });
    fireEvent.change(name, { target: { value: 'Jun' } });
    await act(async () => void fireEvent.blur(name));
    await waitFor(() => expect(store.comic.episodes.map((e) => !!e.stale)).toEqual([true, true, false]));
    expect(store.comic.roster).toMatchObject([{ id: 'C1', name: 'Jun' }]);
  });
});

describe('Use as story (R12, R13)', () => {
  it('stores the text, its panel list and the file, then remembers them on the episode', async () => {
    await open();
    await press(t('rc3_comic_use'));
    await waitFor(() => expect(episode('e1').chapterId).toBeTruthy());
    const id = episode('e1').chapterId as string;
    expect(listed()).toEqual([id]);
    expect(episode('e1').textDigest).toBe(`d:${story('one')}`);
    expect(store.sources[id].panels).toEqual([expect.objectContaining({ pageId: 'p1', pageImageUrl: 'https://x/p1.png', box })]);
  });

  it('replaces the file in the middle in its place, and asks first when scripts exist', async () => {
    useAll();
    store.pages.p2 = [checked('changed')];
    store.scripts = true;
    await open();
    await press(/^ep2/);
    await waitFor(() => expect(episode('e2').stale).toBe(true));
    vi.mocked(window.confirm).mockReturnValueOnce(false);
    await press(t('rc3_comic_use'));
    expect(listed()).toEqual(['c1', 'c2', 'c3']);
    await press(t('rc3_comic_use'));
    await waitFor(() => expect(episode('e2').stale).toBe(false));
    expect(listed()).toEqual(['c1', episode('e2').chapterId, 'c3']);
    expect(episode('e2').chapterId).not.toBe('c2');
    expect(window.confirm).toHaveBeenCalledWith(t('rc3_comic_scripts_confirm'));
  });

  it.each(['text', 'source', 'list'])('changes no file and no episode when saving the %s fails', async (stage) => {
    useAll();
    await open();
    store.failing = stage;
    await press(t('rc3_comic_use'));
    expect((await screen.findByRole('alert')).textContent).toContain(`${stage} failed`);
    expect(listed()).toEqual(['c1', 'c2', 'c3']);
    expect(episode('e1').chapterId).toBe('c1');
  });
});
