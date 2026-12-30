/** Pure rules for which panels of a comic show a character or a place (#1209 part 2). */
import type { ComicPick } from '../services/firestore/types';
import type { ScreenplayScene } from '../Rc3Script/utils/screenplay';
import { boxArea } from '../ImageToVideo/ImageSplitter/triage';
import { squash, type ComicSourcePanel, type RosterEntry } from './comicText';

/** A run's panels, one per paragraph, as `panelsOfRun` gives them. */
export type RunPanels = ReadonlyArray<ComicSourcePanel | null>;

const MAX_PICKS = 3;

/**
 * The roster entry a script character is. A person's choice wins ('' is "not in the comic"); else the one entry of the
 * same name, ignoring spaces. None or two is left open.
 */
export function matchRoster(name: string, roster: RosterEntry[], chosen?: string): RosterEntry | null {
  if (chosen !== undefined) return roster.find((r) => r.id === chosen) ?? null;
  const same = roster.filter((r) => squash(r.name) === squash(name));
  return same.length === 1 ? same[0] : null;
}

function panelsOfBeats(panels: RunPanels, beats: ScreenplayScene['beats']): ComicSourcePanel[] {
  const at = new Set(beats.flatMap((beat) => beat.source_refs.map((ref) => Number(ref.replace(/^P/, '')) - 1)));
  return [...at].flatMap((i) => panels[i] ?? []);
}

/** Best first: the preferred panels, then those without words, then the largest. */
function ranked(panels: ComicSourcePanel[], preferred: (panel: ComicSourcePanel) => boolean): ComicSourcePanel[] {
  // Pixels and box units cannot be compared, so one panel without a size puts the whole list on box area.
  const pixels = panels.every((p) => p.size);
  const area = ({ size, box }: ComicSourcePanel) => (pixels ? size![0] * size![1] : boxArea(box));
  return [...panels].sort(
    (a, b) =>
      Number(preferred(b)) - Number(preferred(a)) || Number(!!a.words) - Number(!!b.words) || area(b) - area(a),
  );
}

const alone = (rosterId: string) => (panel: ComicSourcePanel) =>
  panel.characterIds.length === 1 && panel.characterIds[0] === rosterId;
const empty = (panel: ComicSourcePanel) => panel.characterIds.length === 0;

/**
 * The panels of the beats this script character acts in that show the roster character, so a child and an adult of one
 * name keep their own. None: every panel showing them, marked as maybe another age or outfit.
 */
export function characterCandidates(panels: RunPanels, scenes: ScreenplayScene[], actorId: string, rosterId: string) {
  const shows = (panel: ComicSourcePanel) => panel.characterIds.includes(rosterId);
  const beats = scenes.flatMap((scene) => scene.beats).filter((beat) => beat.actor_refs.includes(actorId));
  const own = panelsOfBeats(panels, beats).filter(shows);
  const found = own.length ? own : panels.flatMap((panel) => (panel && shows(panel) ? [panel] : []));
  return { panels: ranked(found, alone(rosterId)), otherVersion: !own.length && found.length > 0 };
}

export function placeCandidates(panels: RunPanels, scenes: ScreenplayScene[], locationId: string): ComicSourcePanel[] {
  const beats = scenes.filter((scene) => scene.location_ref === locationId).flatMap((scene) => scene.beats);
  return ranked(panelsOfBeats(panels, beats), empty);
}

/** Picked without asking: only panels of the character alone. `room`: the places left beside sheets and uploads. */
export const characterPicks = (candidates: ComicSourcePanel[], rosterId: string, room = MAX_PICKS) =>
  candidates.filter(alone(rosterId)).slice(0, Math.max(0, Math.min(room, MAX_PICKS)));

/** Picked without asking: only panels with no listed character. */
export const placePicks = (candidates: ComicSourcePanel[], room = MAX_PICKS) =>
  candidates.filter(empty).slice(0, Math.max(0, Math.min(room, MAX_PICKS)));

/** #1209 E10: the panels for the project's style images: with a character and no words, largest first, one per page. */
export function stylePicks(panels: RunPanels): ComicSourcePanel[] {
  const fit = panels.flatMap((panel) => (panel && panel.characterIds.length && !panel.words ? [panel] : []));
  const byPage = new Map<string, ComicSourcePanel>();
  for (const panel of ranked(fit, () => true)) if (!byPage.has(panel.pageId)) byPage.set(panel.pageId, panel);
  return [...byPage.values()].slice(0, 4);
}

/** #1209 section 5: the style text of a webtoon whose project has none. */
export const COMIC_STYLE_TEXT =
  "The original webtoon's own drawing style, exactly as the style images show it: the same line, colouring, shading and palette.";

/** A picture a card sends from the comic: a saved pick (with its own file), or a panel still to be cut. */
export type PanelPick = ComicPick | (ComicSourcePanel & { url?: undefined });

export const panelKey = (panel: { pageId: string; box: number[] }) => `${panel.pageId}:${panel.box.join(',')}`;
/** What stands for a pick in a list of pictures: its file, or before the cut, its place on the page. */
export const panelRef = (pick: PanelPick) => pick.url ?? panelKey(pick);
/** The same pictures, in any order. */
export const samePictures = (a: string[], b: string[]) => a.length === b.length && a.every((url) => b.includes(url));
