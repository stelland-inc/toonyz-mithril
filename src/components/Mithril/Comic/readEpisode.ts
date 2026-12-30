/** #1209 step 6: reads one episode's pages: the splitter's reading, then the roster, then the speakers page by page. */
import { getComic, getComicPages, saveComic, saveComicPage } from '../services/firestore/comic';
import { recordPromptProvenance } from '../services/firestore/promptProvenance';
import type { MangaPage, MangaPanel } from '../ImageToVideo/ImageSplitter/types';
import { fitCrops } from '../ImageToVideo/ImageToScriptWriter/utils/imageCompression';
import { checkAgainstReading, comicLanguage, matchPanels, mergeRoster, type ComicPanel, type LineKind, type RosterEntry } from './comicText';

const ROSTER_WINDOW = 12;

export interface ReadEpisodeInput {
  projectId: string;
  pages: MangaPage[]; // the episode's pages only, panels already found
  /** The whole episode's readings: one page without words does not show the comic's language. */
  episodeTexts: string[];
  apiKey?: string;
  /** Panels a person asked to have read again, as `${pageId}:${index}`; other edited panels are never overwritten. */
  redo?: string[];
  /** The splitter's `analyzeScriptAll`, `createAnnotatedImage` and `cropPanelFromSource`. */
  transcribe: (pageIds: string[]) => Promise<Record<string, MangaPanel[]>>;
  annotate: (page: MangaPage) => Promise<string>;
  crop: (imageUrl: string, box: number[], width: number, height: number) => Promise<string>;
  onProgress?: (done: number, total: number) => void;
}

const base64 = (dataUrl: string) => dataUrl.slice(dataUrl.indexOf(',') + 1);

async function post(url: string, body: object) {
  const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || !result.success) throw new Error(result.error || `${url} failed`);
  return result;
}

export interface ReadEpisodeResult {
  failed: string[]; // pages that could not be read; running again continues from there
  roster: RosterEntry[];
  pages: Record<string, ComicPanel[]>; // the pages read and saved by this run
}

export async function readEpisode(input: ReadEpisodeInput): Promise<ReadEpisodeResult> {
  const { projectId, apiKey, redo = [] } = input;
  const [comic, saved] = await Promise.all([getComic(projectId), getComicPages(projectId)]);

  // A panel asked for again gets its words read again too, not only its speakers.
  const again = (page: MangaPage) => page.panels.some((_, i) => redo.includes(`${page.id}:${i}`));
  const unread = input.pages.filter((p) => again(p) || p.panels.some((panel) => !panel.storyboard?.text)).map((p) => p.id);
  const read = unread.length ? await input.transcribe(unread) : {};
  const failed: string[] = [];
  const language = comicLanguage([
    ...input.episodeTexts,
    ...input.pages.flatMap((p) => (read[p.id] ?? p.panels).map((panel) => panel.storyboard?.text ?? '')),
  ]);

  // What each page still needs.
  const todo = input.pages.flatMap((page) => {
    const panels = read[page.id] ?? page.panels;
    const kept = matchPanels(saved[page.id] ?? [], panels.map((p) => p.box_2d));
    const wanted = panels.map((_, i) => i).filter((i) => !kept[i] || redo.includes(`${page.id}:${i}`));
    if (!wanted.length) return [];
    if (!page.width || !page.height || panels.some((p) => !p.storyboard?.text) || (again(page) && !read[page.id])) {
      failed.push(page.id);
      return [];
    }
    return [{ page, panels, kept, wanted }];
  });

  const crops = new Map<string, string>();
  const cropped: typeof todo = [];
  for (const item of todo) {
    const { page, panels } = item;
    try {
      await Promise.all(panels.map(async (panel, i) => {
        crops.set(`${page.id}:${i}`, base64(await input.crop(page.previewUrl, panel.box_2d, page.width!, page.height!)));
      }));
      cropped.push(item);
    } catch (error) {
      console.error(`[comic] could not crop the panels of page ${page.id}:`, error);
      failed.push(page.id);
    }
  }

  // One roster for the project, passed on window by window (D19).
  let roster = comic.roster;
  const inRoster = new Set(roster.map((r) => r.id));
  const assigned = new Map<string, string[]>();
  const wantedPanels = cropped.flatMap(({ page, panels, wanted }) =>
    wanted.map((i) => ({ panel_id: `${page.id}:${i}`, pageId: page.id, box: panels[i].box_2d, script_text: panels[i].storyboard!.text })),
  );
  for (let start = 0; start < wantedPanels.length; start += ROSTER_WINDOW) {
    const window = wantedPanels.slice(start, start + ROSTER_WINDOW);
    try {
      const images = await fitCrops(window.map((p) => crops.get(p.panel_id)!));
      const result = await post('/api/manga/extract-characters', {
        apiKey,
        roster_so_far: roster.map((r) => ({ id: r.id, name: r.name, description: r.description, reference_panel_id: `${r.referencePageId}:0` })),
        panels: window.map((p, i) => ({ panel_id: p.panel_id, crop_image: images[i], script_text: p.script_text })),
      });
      await recordPromptProvenance(projectId, result.promptProvenance);
      roster = mergeRoster(roster, (result.roster as Array<{ id: string; name: string; description: string; reference_panel_id: string }>).map((r): RosterEntry => {
        const reference = wantedPanels.find((p) => p.panel_id === r.reference_panel_id) ?? window[0];
        return { id: r.id, name: r.name, description: r.description, referencePageId: reference.pageId, referenceBox: reference.box };
      }));
      for (const a of result.panel_assignments) assigned.set(a.panel_id, a.character_ids);
    } catch (error) {
      const pageIds = [...new Set(window.map((p) => p.pageId))];
      console.error(`[comic] could not find the characters of pages ${pageIds.join(', ')}:`, error);
      failed.push(...pageIds.filter((id) => !failed.includes(id)));
    }
  }
  if (cropped.length) await saveComic(projectId, { roster });

  const pages: Record<string, ComicPanel[]> = {};
  for (const [done, { page, panels, kept, wanted }] of cropped.entries()) {
    if (failed.includes(page.id)) continue;
    input.onProgress?.(done, cropped.length);
    try {
      const image = await input.annotate(page);
      if (!image) throw new Error('the page picture could not be loaded');
      const pageImage = base64(image);
      const images = await fitCrops(panels.map((_, i) => crops.get(`${page.id}:${i}`)!), pageImage.length);
      const result = await post('/api/manga/name-speakers', {
        apiKey,
        image: pageImage,
        language: language === 'ko' ? 'Korean' : 'English',
        characters: roster.map(({ id, name, description }) => ({ id, name, description })),
        panels: panels.map((p, i) => ({ crop: images[i], reading: p.storyboard!.text })),
      });
      await recordPromptProvenance(projectId, result.promptProvenance);

      // Only people added by this run are renamed into the comic's language; a name already there stays (D19).
      const renamed = roster.map((r) => (!inRoster.has(r.id) && result.characterNames?.[r.id] ? { ...r, name: result.characterNames[r.id] } : r));
      if (renamed.some((r, i) => r.name !== roster[i].name)) await saveComic(projectId, { roster: renamed });
      roster = renamed;
      for (const id of Object.keys(result.characterNames ?? {})) inRoster.add(id);

      const next = panels.map((panel, i): ComicPanel => {
        if (!wanted.includes(i)) return kept[i]!;
        const reply = result.panels[i] as { action: string; missing: boolean; lines: Array<{ kind: LineKind; speakerId?: string; text: string }> };
        const { lines, missedWords } = checkAgainstReading(reply.lines, panel.storyboard!.text);
        return {
          box: panel.box_2d,
          characterIds: assigned.get(`${page.id}:${i}`) ?? [],
          action: reply.action,
          lines,
          missedWords: missedWords || reply.missing,
          edited: false,
          leftOut: false,
        };
      });
      await saveComicPage(projectId, page.id, next);
      pages[page.id] = next;
    } catch (error) {
      console.error(`[comic] could not name the speakers of page ${page.id}:`, error);
      failed.push(page.id);
    }
  }
  return { failed, roster, pages };
}
