/**
 * What a script leaves out of the story it was written from (19 Dec 2026), for the person who approves it: what the
 * writer says it dropped, parts of the story no line of the script comes from, spoken lines nobody says, and thoughts
 * nobody hears. Read from the run and the story's text; no model call.
 */
import type { Rc3Issue, Rc3Run } from '../../services/firestore/types';
import { sourceParagraphs, spokenLines, tellsStory, thoughtLines, type SourceParagraph } from './storySource';

export type LeftOutWhere = 'opening' | 'middle' | 'ending';

export interface LeftOutPart {
  where: LeftOutWhere;
  /** The story's own words, or '' when its text is not at hand. */
  quote: string;
  /** The writer's reason; '' when it gave none. */
  reason: string;
}

export interface LeftOut {
  parts: LeftOutPart[];
  lines: string[];
  thoughts: string[];
  /** What the writer itself says it could not settle. */
  unsettled: string[];
  /** The opening, the ending or something unsettled: approving it needs the person's explicit yes. */
  important: boolean;
}

const NOTHING: LeftOut = { parts: [], lines: [], thoughts: [], unsettled: [], important: false };

const rows = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.filter((x): x is Record<string, unknown> => Boolean(x) && typeof x === 'object') : [];
const refsOf = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : []);
const number = (id: string): number => Number(/^P0*(\d+)$/.exec(id)?.[1] ?? NaN);

/** The letters of a line, for comparing what is said whatever its spaces and marks. */
const letters = (text: string): string => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');

/** What two texts are compared by: words, and pairs of letters where endings change the words (Korean). */
const pieces = (text: string): string[] =>
  (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).flatMap((word) =>
    /[\uAC00-\uD7A3]/.test(word) && word.length > 1 ? Array.from({ length: word.length - 1 }, (_, i) => word.slice(i, i + 2)) : [word]
  );
/** How much of `line` is in `said`. */
function kept(line: string, said: string[]): number {
  const all = pieces(line);
  const have = new Set(said.flatMap(pieces));
  return all.length === 0 ? 1 : all.filter((p) => have.has(p)).length / all.length;
}
/** Under this much of a line, it was not shortened but dropped. */
const KEPT = 0.25;
/** "Hm?" or "Hey!" is no loss worth a line. */
const MIN_LINE = 6;

/** Notes about time are the length advice's, shown beside the script. */
const ABOUT_TIME = /timing|duration|length/i;
/** An issue about what the story tells: it points at a line of the script or at what was planned to be shown. */
const ABOUT_STORY = /\bbeats?\b|narrative_plan/i;

export function unsettledIssues(issues: Rc3Issue[] | null | undefined): string[] {
  return (issues ?? [])
    .filter((i) => ABOUT_STORY.test(i.path ?? '') && !ABOUT_TIME.test(`${i.code} ${i.repair_owner}`) && i.message?.trim())
    .map((i) => i.message.trim());
}

export function leftOut(run: Rc3Run, sourceText: string | null): LeftOut {
  const beats = rows(run.script?.scenes).flatMap((scene) => rows(scene.beats));
  if (beats.length === 0) return NOTHING;
  const unsettled = unsettledIssues(run.scriptIssues);
  const cited = new Set(beats.flatMap((b) => refsOf(b.source_refs)));
  const numbers = [...cited].map(number).filter(Number.isFinite);
  const first = Math.min(...numbers);
  const last = Math.max(...numbers);
  const whereOf = (ids: string[]): LeftOutWhere => {
    const at = ids.filter((id) => !cited.has(id)).map(number).filter(Number.isFinite);
    if (numbers.length === 0 || at.length === 0) return 'middle';
    return at.some((n) => n < first) ? 'opening' : at.some((n) => n > last) ? 'ending' : 'middle';
  };

  // Never quote a text this script was not written from.
  const split = run.source?.paragraphSplit ?? 'blank';
  const read = sourceText ? sourceParagraphs(sourceText, split) : [];
  const paragraphs: SourceParagraph[] = read.length > 0 && read.length === run.source?.paragraphCount ? read : [];
  const textOf = new Map(paragraphs.map((p) => [p.id, p.text]));
  const quoteOf = (ids: string[]) => ids.map((id) => textOf.get(id) ?? '').filter(Boolean).join(' ');

  const events = new Map(rows(run.storyPack?.events).map((e) => [String(e.event_id), refsOf(e.source_refs)]));
  const changes = rows(run.script?.adaptation_changes).map((c) => ({
    dropped: c.operation === 'omit' || c.operation === 'defer',
    reason: typeof c.reason === 'string' ? c.reason : '',
    ids: [...new Set(refsOf(c.source_refs).flatMap((ref) => events.get(ref) ?? [ref]))].sort(),
  }));
  const parts: (LeftOutPart & { at: number })[] = changes
    .filter((c) => c.dropped && c.ids.length > 0)
    .map((c) => ({ where: whereOf(c.ids), quote: quoteOf(c.ids), reason: c.reason, at: number(c.ids[0]) }));

  // Parts of the story that no line comes from and no note mentions, each run of neighbours as one.
  const spokenFor = new Set([...cited, ...changes.flatMap((c) => c.ids)]);
  const silent: string[][] = [];
  if (numbers.length > 0) {
    let open: string[] | null = null;
    for (const p of paragraphs) {
      if (spokenFor.has(p.id) || !tellsStory(p.text)) {
        open = null;
        continue;
      }
      if (open) open.push(p.id);
      else silent.push((open = [p.id]));
    }
  }
  parts.push(...silent.map((ids) => ({ where: whereOf(ids), quote: quoteOf(ids), reason: '', at: number(ids[0]) })));
  parts.sort((a, b) => a.at - b.at);

  // Of the parts that are told, the lines nobody says and the thoughts nobody hears.
  const texts = beats.map((b) => String(b.text ?? ''));
  const dropped = (read: (text: string) => string[]) =>
    paragraphs
      .filter((p) => cited.has(p.id))
      .flatMap((p) => {
        const from = texts.filter((_, i) => refsOf(beats[i].source_refs).includes(p.id));
        return read(p.text).filter(
          (line) => letters(line).length >= MIN_LINE && kept(line, from) < KEPT && texts.every((text) => kept(line, [text]) < KEPT)
        );
      });
  // Thoughts are told from speech by the story as a whole, not by one paragraph of it.
  const allThoughts = new Set(thoughtLines(paragraphs.map((p) => p.text).join('\n')));
  const endingSaidMissing =
    run.sourceChecks?.scriptDigest === run.views?.scriptDigest &&
    (run.sourceChecks?.findings ?? []).some((f) => f.code === 'ENDING_LEFT_OUT');

  return {
    parts: parts.map(({ where, quote, reason }) => ({ where, quote, reason })),
    lines: dropped((text) => text.split('\n').flatMap(spokenLines)),
    thoughts: dropped((text) => text.split('\n').flatMap((line) => [...allThoughts].filter((thought) => line.includes(thought)))),
    unsettled,
    important: parts.some((p) => p.where !== 'middle') || endingSaidMissing || unsettled.length > 0,
  };
}

export function leavesOut(found: LeftOut): boolean {
  return found.parts.length + found.lines.length + found.thoughts.length + found.unsettled.length > 0 || found.important;
}
