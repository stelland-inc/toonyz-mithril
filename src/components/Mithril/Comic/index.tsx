'use client';

/**
 * The Comic step (#1209): a project's episodes, each with its pages and a check of what happens and who speaks.
 * "Use as story" turns an episode into a chapter file that Story setup prepares like any other.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { nanoid } from 'nanoid';
import { Plus, Trash2 } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { sha256Hex } from '@/lib/digest';
import { Button } from '@/components/shadcnUI/Button';
import { useMithril } from '../MithrilContext';
import { useImageSplitter } from '../ImageToVideo/ImageSplitter/useImageSplitter';
import { ImageSplitterView } from '../ImageToVideo/ImageSplitter';
import type { MangaPage } from '../ImageToVideo/ImageSplitter/types';
import { useAutosave } from '../IdConverter/useAutosave';
import { putChapterText, setChapterInList } from '../IdConverter/chapterStore';
import { getComic, getComicPages, saveComic, saveComicPage, saveComicSource, type ComicDocument, type ComicEpisode } from '../services/firestore/comic';
import { hasDownstreamOutput } from '../services/firestore/downstream';
import { getIdConverter } from '../services/firestore/idConverter';
import { CheckPanels } from './CheckPanels';
import { comicLanguage, episodeText, inStoryOrder, matchPanels, needsCheck, panelMeasures, type ComicPanel } from './comicText';
import { readEpisode } from './readEpisode';

type CheckedPages = Record<string, ComicPanel[]>;

const newEpisode = (name = '1'): ComicEpisode => ({ id: nanoid(), name, pageIds: [] });
const serializePages = (pages: CheckedPages) => Object.fromEntries(Object.entries(pages).map(([id, panels]) => [id, JSON.stringify(panels)]));

export default function ComicStep() {
  const { t } = useLanguage();
  const { currentProjectId: projectId, projectType, customApiKey } = useMithril();
  const splitter = useImageSplitter();
  const { pages, activePageId } = splitter.state;

  const [comic, setComic] = useState<ComicDocument | null>(null);
  const comicRef = useRef<ComicDocument>({ episodes: [], roster: [] });
  const [checked, setChecked] = useState<CheckedPages>({});
  const savedRef = useRef<Record<string, string>>({});
  const [openId, setOpenId] = useState('');
  const [view, setView] = useState<'pages' | 'check'>('pages');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const fail = (e: unknown) => {
    console.error('[comic]', e);
    setError(e instanceof Error ? e.message : String(e));
  };

  const show = (next: ComicDocument) => {
    comicRef.current = next;
    setComic(next);
  };

  const load = async (id: string) => {
    const [doc, saved, setup] = await Promise.all([getComic(id), getComicPages(id), getIdConverter(id)]);
    savedRef.current = serializePages(saved);
    // The first episode is written with the first change.
    const episodes = inStoryOrder(doc.episodes, (setup?.chapters ?? []).map((c) => c.id));
    show({ ...doc, episodes: episodes.length ? episodes : [newEpisode()] });
    setChecked(saved);
  };

  useEffect(() => {
    if (projectId) load(projectId).catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // R6: a webtoon is read top to bottom. Saved pages bring their own direction when they load.
  useEffect(() => {
    if (projectType === 'webtoon-to-video-rc3' && pages.length === 0) splitter.setReadingDirection('ltr');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectType]);

  // D8: every edit is saved as it is made; a failed page stays on screen and is retried.
  const autosave = useAutosave(
    checked,
    async (all) => {
      for (const [pageId, panels] of Object.entries(all)) {
        const json = JSON.stringify(panels);
        if (savedRef.current[pageId] === json) continue;
        await saveComicPage(projectId!, pageId, panels);
        savedRef.current[pageId] = json;
      }
    },
    { enabled: comic !== null },
  );

  const saveEpisodes = async (episodes: ComicEpisode[]) => {
    show({ ...comicRef.current, episodes });
    await saveComic(projectId!, { episodes });
  };
  const patchEpisode = (id: string, fields: Partial<ComicEpisode>) =>
    saveEpisodes(comicRef.current.episodes.map((e) => (e.id === id ? { ...e, ...fields } : e)));

  const episodes = comic?.episodes ?? [];
  const roster = comic?.roster ?? [];
  const episode = episodes.find((e) => e.id === openId) ?? episodes[0];
  const byId = new Map(pages.map((p) => [p.id, p]));
  const pagesOf = (e?: ComicEpisode) => (e?.pageIds ?? []).flatMap((id) => byId.get(id) ?? []);
  const episodePages = pagesOf(episode);
  const unassigned = pages.filter((p) => !episodes.some((e) => e.pageIds.includes(p.id)));
  const matched = useMemo(
    () => new Map(pages.map((page) => [page.id, matchPanels(checked[page.id] ?? [], page.panels.map((p) => p.box_2d))])),
    [pages, checked],
  );
  const panelsOf = (page: MangaPage) => matched.get(page.id) ?? [];
  const textOf = (e: ComicEpisode) => {
    const all = pagesOf(e).flatMap((page) =>
      panelsOf(page).flatMap((panel, i) =>
        panel
          ? [{ ...panel, pageId: page.id, pageImageUrl: page.previewUrl.split('?')[0], camera: page.panels[i].storyboard?.cameraComposition }]
          : [],
      ),
    );
    const language = comicLanguage(all.flatMap((p) => p.lines.map((l) => l.text)));
    return episodeText(all, roster, language);
  };

  // The splitter edits the open page by its ID, so that page must be one of the open episode's.
  const activeInEpisode = episodePages.some((p) => p.id === activePageId);
  useEffect(() => {
    if (!activeInEpisode) splitter.setActivePage(episodePages[0]?.id ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeInEpisode, episode?.id, episodePages.length]);

  // R13, R17: each episode used as a story says whether its panels changed since.
  // shortcut: judged only while this step is open, which is the only place panels and names change.
  const texts = comic && pages.length ? episodes.map((e) => (e.chapterId ? textOf(e).text : '')) : [];
  const textsKey = JSON.stringify(texts);
  useEffect(() => {
    if (!texts.length) return;
    let cancelled = false;
    void Promise.all(texts.map((text) => sha256Hex(text))).then((digests) => {
      if (cancelled) return;
      const next = comicRef.current.episodes.map((e, i) =>
        e.chapterId && !!e.stale !== (digests[i] !== e.textDigest) ? { ...e, stale: digests[i] !== e.textDigest } : e,
      );
      if (next.some((e, i) => e !== comicRef.current.episodes[i])) saveEpisodes(next).catch(fail);
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [textsKey]);

  if (!projectId || !comic || !episode) return <p className="p-6 text-sm">{error || t('rc3_comic_loading')}</p>;

  const panels = episodePages.flatMap(panelsOf);
  const unread = episodePages.some((p) => p.status !== 'completed') || panels.some((p) => !p);
  const story = textOf(episode);
  const blocked = unread
    ? t('rc3_comic_block_unread')
    : panels.some((p) => p && needsCheck(p))
      ? t('rc3_comic_block_check')
      : !story.used.length
        ? t('rc3_comic_block_empty')
        : '';

  const run = async (label: string, work: () => Promise<void>) => {
    setBusy(label);
    setError('');
    try {
      // Edits are stored first: a reading keeps only what it finds stored.
      if (!(await autosave.flush())) throw new Error(t('rc3_comic_save_failed'));
      await work();
    } catch (e) {
      fail(e);
    } finally {
      setBusy('');
    }
  };

  const read = (only: MangaPage[], redo?: string[]) =>
    run(t('rc3_comic_reading'), async () => {
      const result = await readEpisode({
        projectId,
        pages: only.filter((p) => p.status === 'completed' && p.panels.length),
        episodeTexts: episodePages.flatMap((p) => p.panels.map((panel) => panel.storyboard?.text ?? '')),
        apiKey: customApiKey,
        redo,
        transcribe: (pageIds) => splitter.analyzeScriptAll({ pageIds }),
        annotate: splitter.createAnnotatedImage,
        crop: splitter.cropPanelFromSource,
        onProgress: (done, total) => setBusy(`${t('rc3_comic_reading')} ${done + 1}/${total}`),
      });
      // Only what the reading stored is new; the episodes on screen stay.
      Object.assign(savedRef.current, serializePages(result.pages));
      show({ ...comicRef.current, roster: result.roster });
      setChecked((all) => ({ ...all, ...result.pages }));
      if (result.failed.length) {
        setError(interpolate(t('rc3_comic_failed_pages'), { pages: result.failed.map((id) => byId.get(id)?.fileName ?? id).join(', ') }));
      }
    });

  /** R13, R23: a change of files puts every episode's scripts out of date, so ask when there are any. */
  const scriptsMayBeLost = async () => !(await hasDownstreamOutput(projectId)) || window.confirm(t('rc3_comic_scripts_confirm'));

  const applyAsStory = () =>
    run(t('rc3_comic_applying'), async () => {
      if (!(await scriptsMayBeLost())) return;
      const chapter = await putChapterText(projectId, `${episode.name}.txt`, story.text);
      // The panel list first (R12): if it cannot be saved, the list of files does not change.
      await saveComicSource(projectId, chapter.id, {
        roster,
        partDigests: [],
        panels: story.used.map((p) => ({
          pageId: p.pageId,
          pageImageUrl: p.pageImageUrl,
          box: p.box,
          characterIds: p.characterIds,
          camera: p.camera,
          sfx: p.lines.filter((l) => l.kind === 'sfx').map((l) => l.text),
          ...panelMeasures(p, byId.get(p.pageId)?.width, byId.get(p.pageId)?.height),
        })),
      });
      const chapters = await setChapterInList(projectId, episode.chapterId, chapter);
      const used = { chapterId: chapter.id, textDigest: await sha256Hex(story.text), stale: false };
      // The order below can change, and no choice yet means the first episode.
      setOpenId(episode.id);
      await saveEpisodes(inStoryOrder(
        comicRef.current.episodes.map((e) => (e.id === episode.id ? { ...e, ...used } : e)),
        chapters.map((c) => c.id),
      ));
    });

  const removeEpisode = () => {
    if (!window.confirm(interpolate(t('rc3_comic_remove_confirm'), { name: episode.name }))) return;
    void run(t('rc3_comic_removing'), async () => {
      if (episode.chapterId) {
        if (!(await scriptsMayBeLost())) return;
        await setChapterInList(projectId, episode.chapterId, null);
      }
      // One by one: Clear all would delete the other episodes' pages.
      for (const page of episodePages) await splitter.remove(page.id);
      const rest = comicRef.current.episodes.filter((e) => e.id !== episode.id);
      await saveEpisodes(rest.length ? rest : [newEpisode()]);
    });
  };

  const addEpisode = () => {
    const added = newEpisode(String(episodes.length + 1));
    setOpenId(added.id);
    setView('pages');
    saveEpisodes([...episodes, added]).catch(fail);
  };

  const addPages = (id: string, pageIds: string[]) => {
    const current = comicRef.current.episodes.find((e) => e.id === id);
    if (current) patchEpisode(id, { pageIds: [...current.pageIds, ...pageIds] }).catch(fail);
  };

  const narrowed = {
    ...splitter,
    state: { ...splitter.state, pages: episodePages },
    hasResults: episodePages.some((p) => p.panels.length > 0),
    pendingCount: episodePages.filter((p) => p.status === 'pending').length,
    activePage: episodePages.find((p) => p.id === activePageId),
    upload: (files: FileList | File[]) => splitter.upload(files, (ids) => addPages(episode.id, ids)),
    analyzeScriptAll: () => splitter.analyzeScriptAll({ pageIds: episode.pageIds }),
  };

  return (
    <div className="space-y-4" data-fix-id="comic">
      <div className="flex flex-wrap items-center gap-2">
        {episodes.map((e) => (
          <Button key={e.id} type="button" size="sm" variant={e.id === episode.id ? 'default' : 'outline'} disabled={!!busy} onClick={() => setOpenId(e.id)}>
            {e.name}
            {e.chapterId && (e.stale ? ` · ${t('rc3_comic_stale')}` : ' ✓')}
          </Button>
        ))}
        <Button type="button" size="sm" variant="ghost" onClick={addEpisode} disabled={!!busy}>
          <Plus className="h-4 w-4" />
          {t('rc3_comic_add_episode')}
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          key={episode.id}
          defaultValue={episode.name}
          aria-label={t('rc3_comic_episode_name')}
          className="rounded-lg border border-line bg-canvas/40 px-2 py-1 text-sm"
          onBlur={(e) => {
            const name = e.target.value.trim();
            if (name && name !== episode.name) patchEpisode(episode.id, { name }).catch(fail);
          }}
        />
        <Button type="button" size="sm" variant="ghost" onClick={removeEpisode} disabled={!!busy}>
          <Trash2 className="h-4 w-4" />
          {t('rc3_comic_remove_episode')}
        </Button>
        {(['pages', 'check'] as const).map((v) => (
          <Button key={v} type="button" size="sm" variant={view === v ? 'secondary' : 'ghost'} aria-pressed={view === v} onClick={() => setView(v)}>
            {t(v === 'pages' ? 'rc3_comic_view_pages' : 'rc3_comic_view_check')}
          </Button>
        ))}
        <span className="flex-1" />
        <Button type="button" size="sm" variant="outline" onClick={() => void read(episodePages)} disabled={!!busy || splitter.isAnalyzingScript || !narrowed.hasResults}>
          {t('rc3_comic_read')}
        </Button>
        <Button type="button" size="sm" onClick={() => void applyAsStory()} disabled={!!busy || !!blocked}>
          {t('rc3_comic_use')}
        </Button>
      </div>

      {(busy || blocked) && <p role="status" className="text-xs text-ink-subtle">{busy || blocked}</p>}
      {episode.stale && <p className="text-xs text-status-draft">{t('rc3_comic_stale_hint')}</p>}
      {error && <p role="alert" className="text-sm text-status-failed">{error}</p>}
      {autosave.state === 'error' && (
        <p role="alert" className="flex items-center gap-2 text-sm text-status-failed">
          {t('rc3_comic_save_failed')}
          <Button type="button" size="sm" variant="outline" onClick={() => void autosave.retry()}>{t('rc3_comic_retry')}</Button>
        </p>
      )}

      {unassigned.map((page) => (
        <p key={page.id} className="flex items-center gap-2 text-sm">
          {interpolate(t('rc3_comic_unassigned'), { name: page.fileName })}
          <Button type="button" size="sm" variant="outline" onClick={() => addPages(episode.id, [page.id])}>
            {interpolate(t('rc3_comic_add_to'), { name: episode.name })}
          </Button>
        </p>
      ))}

      {view === 'pages' ? (
        <ImageSplitterView key={episode.id} splitter={narrowed} episodeOnly />
      ) : (
        <CheckPanels
          key={episode.id}
          pages={episodePages}
          panelsOf={panelsOf}
          roster={roster}
          disabled={!!busy}
          onChange={(pageId, next) => setChecked((all) => ({ ...all, [pageId]: next }))}
          onRename={(id, name) => {
            const next = roster.map((r) => (r.id === id ? { ...r, name } : r));
            show({ ...comicRef.current, roster: next });
            saveComic(projectId, { roster: next }).catch(fail);
          }}
          onReread={(page, index) => void read([page], [`${page.id}:${index}`])}
        />
      )}
    </div>
  );
}
