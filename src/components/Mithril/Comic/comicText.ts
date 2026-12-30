/** Pure rules of the Comic step (#1209): what needs checking, matching by box, the roster, and the story text. */

import { iou } from '../ImageToVideo/ImageSplitter/triage';

export const LINE_KINDS = ['speech', 'thought', 'narration', 'sfx'] as const;
export type LineKind = (typeof LINE_KINDS)[number];

export interface ComicLine {
  kind: LineKind;
  speakerId?: string;
  speakerName?: string; // typed by a person, for someone not in the roster
  text: string;
  check: boolean;
}

export interface ComicPanel {
  box: number[]; // [ymin, xmin, ymax, xmax] 0-1000; a checked text belongs to a panel by this, not by position
  characterIds: string[];
  action: string;
  lines: ComicLine[];
  edited: boolean;
  leftOut: boolean;
  missedWords?: boolean; // the reading has words no line contains (D7), the box changed under an edited text, or the model skipped the panel
}

export interface RosterEntry {
  id: string;
  name: string;
  description: string;
  referencePageId: string;
  referenceBox: number[];
}

const spoken = (kind: LineKind) => kind === 'speech' || kind === 'thought';
export const squash = (text: string) => text.replace(/\s+/g, '');

/** A line a person has to look at, whoever wrote it. */
export function lineNeedsSpeakerOrText(line: ComicLine): boolean {
  return (spoken(line.kind) && !line.speakerId && !line.speakerName?.trim()) || line.text.includes('[UNREADABLE]');
}

/** The dialogue and narration of a reading (`DIALOGUE: who: words`), without headers and speaker descriptions. */
function readWords(reading: string): string[] {
  const words: string[] = [];
  let section = '';
  for (const raw of reading.split('\n')) {
    const header = raw.match(/^\s*\*{0,2}(VISUAL|DIALOGUE|NARRATION|SFX|NSFW|Video Prompt|Video Model)\b\*{0,2}:?/i);
    let text = raw;
    if (header) {
      section = header[1].toUpperCase();
      text = raw.slice(header[0].length);
      if (section === 'DIALOGUE') text = text.replace(/^[^:"“]*:/, '');
    }
    if ((section === 'DIALOGUE' || section === 'NARRATION') && text.trim()) words.push(text);
  }
  return words;
}

/** D7: marks what the model got wrong against the literal reading of the same panel. */
export function checkAgainstReading(
  lines: Omit<ComicLine, 'check'>[],
  reading: string,
): { lines: ComicLine[]; missedWords: boolean } {
  const source = squash(reading);
  const checked = lines.map((line) => {
    const changed = !source.includes(squash(line.text));
    return { ...line, check: changed || lineNeedsSpeakerOrText({ ...line, check: false }) };
  });
  // Joined first: a sentence can wrap over two lines of the reading.
  let left = squash(readWords(reading).join(''));
  // One occurrence per line, longest first: a word said twice needs two lines, and "No" never cuts into "No way".
  const said = lines.map((line) => squash(line.text)).filter(Boolean).sort((a, b) => b.length - a.length);
  for (const words of said) left = left.replace(words, ' ');
  return { lines: checked, missedWords: /[\p{L}\p{N}]/u.test(left) };
}

/**
 * The saved panel for each of the page's current boxes; undefined means it has to be read. A panel whose box changed
 * is read again, except that a person's text moves to the box that overlaps it most and is marked to check.
 */
export function matchPanels(saved: ComicPanel[], boxes: number[][]): (ComicPanel | undefined)[] {
  const key = (box: number[]) => box.join(',');
  const matched = boxes.map((box) => saved.find((panel) => key(panel.box) === key(box)));
  for (const panel of saved) {
    if (!panel.edited || matched.includes(panel)) continue;
    let best = -1;
    boxes.forEach((box, i) => {
      if (!matched[i] && iou(panel.box, box) > (best < 0 ? 0.5 : iou(panel.box, boxes[best]))) best = i;
    });
    if (best >= 0) matched[best] = { ...panel, box: boxes[best], missedWords: true, lines: panel.lines.map((l) => ({ ...l, check: true })) };
  }
  return matched;
}

/** D19: adds people who are new; never changes anyone already there. */
export function mergeRoster(existing: RosterEntry[], returned: RosterEntry[]): RosterEntry[] {
  const known = new Set(existing.map((r) => r.id));
  return [...existing, ...returned.filter((r) => !known.has(r.id) && !!known.add(r.id))];
}

/** One line, double quotes turned single, so a panel stays one paragraph and its quotes stay paired. */
const flat = (text: string) => text.replace(/["“”]/g, "'").replace(/\s+/g, ' ').trim();

function panelText(panel: ComicPanel, roster: RosterEntry[], language: string): string {
  const korean = language === 'ko';
  const lines = panel.lines
    .filter((line) => line.kind !== 'sfx' && flat(line.text))
    .map((line) => {
      const words = `"${flat(line.text)}"`;
      if (line.kind === 'narration') return `${korean ? '내레이션' : 'Narration'}: ${words}`;
      const name = flat(line.speakerName || roster.find((r) => r.id === line.speakerId)?.name || '');
      const thought = line.kind === 'thought' ? (korean ? '(생각)' : ' (thinking)') : '';
      return name ? `${name}${thought}: ${words}` : words;
    });
  return [flat(panel.action), ...lines].filter(Boolean).join(' ');
}

/** D10: one paragraph per panel used, in order. `used[n]` is the panel of paragraph n. */
export function episodeText<T extends ComicPanel>(panels: T[], roster: RosterEntry[], language: string) {
  const entries = panels
    .filter((panel) => !panel.leftOut)
    .map((panel) => ({ panel, text: panelText(panel, roster, language) }))
    .filter((entry) => entry.text);
  return { text: entries.map((e) => e.text).join('\n\n'), used: entries.map((e) => e.panel) };
}

/** D7: a panel a person still has to look at. A left-out panel is never one. */
export function needsCheck(panel: ComicPanel): boolean {
  return !panel.leftOut && (!!panel.missedWords || panel.lines.some((line) => line.check));
}

/** A person has looked at the panel: only a missing speaker or an unreadable word still needs them. */
export function markChecked(panel: ComicPanel): ComicPanel {
  return {
    ...panel,
    edited: true,
    missedWords: false,
    lines: panel.lines.map((line) => ({ ...line, check: lineNeedsSpeakerOrText(line) })),
  };
}

/** D15: episodes used as a story, in the order of Story setup's files; the others follow. */
export function inStoryOrder<T extends { chapterId?: string }>(episodes: T[], chapterIds: string[]): T[] {
  const place = (e: T) => {
    const at = e.chapterId ? chapterIds.indexOf(e.chapterId) : -1;
    return at < 0 ? chapterIds.length : at;
  };
  return [...episodes].sort((a, b) => place(a) - place(b));
}

/** Which words the story frames are in. shortcut: Korean or English only; add a choice if other comics arrive. */
export const comicLanguage = (texts: string[]) => (texts.some((t) => /[가-힣]/.test(t)) ? 'ko' : 'en');

export interface ComicSourcePanel {
  pageId: string;
  pageImageUrl: string;
  box: number[];
  characterIds: string[];
  camera?: unknown;
  sfx: string[];
  words?: number; // letters in the panel's lines; absent on lists saved before it was kept
  size?: number[]; // [width, height] in pixels; absent when the page's size is unknown
}

/** How much text a panel holds and how large it is, to rank the pictures of a character or place. */
export function panelMeasures(panel: Pick<ComicPanel, 'box' | 'lines'>, width?: number, height?: number) {
  const [ymin, xmin, ymax, xmax] = panel.box;
  return {
    words: panel.lines.reduce((sum, line) => sum + squash(line.text).length, 0),
    size: width && height ? [Math.round(((xmax - xmin) / 1000) * width), Math.round(((ymax - ymin) / 1000) * height)] : undefined,
  };
}

/** The panel list saved for one episode's text (D14), found again by a story part's text digest (D18). */
export interface ComicSource {
  panels: ComicSourcePanel[];
  roster: RosterEntry[];
  partDigests: string[];
}

/**
 * D17: a run's panels, one per paragraph, or null when they cannot be trusted. A panel whose page is gone is null.
 */
export function panelsOfRun(sources: ComicSource[], textDigest: string, paragraphs: number, pageIds: Set<string>) {
  const source = sources.find((s) => s.partDigests.includes(textDigest));
  if (!source || source.panels.length !== paragraphs) return null;
  return source.panels.map((panel) => (pageIds.has(panel.pageId) ? panel : null));
}
