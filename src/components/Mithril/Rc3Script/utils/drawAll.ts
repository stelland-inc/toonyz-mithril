import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { Rc3SheetRow } from './sheets';

/** #1158 (spec D9): how many entries of one batch draw at once. The backend allows 6 image calls across all projects. */
export const DRAW_ALL_LIMIT = 3;

type Row = Pick<Rc3SheetRow, 'kind' | 'id' | 'docId' | 'imageRef' | 'inScript' | 'reached'>;

/** The same key as `rowKey` (`useRc3Sheets`), which this pure file does not import. */
const keyOf = (row: Pick<Row, 'kind' | 'id'>) => `${row.kind}:${row.id}`;

export interface DrawAllView<R extends Row = Row> {
  rows: readonly R[];
  /** The row is drawing now, in this batch or by its own button. */
  drawing: (key: string) => boolean;
  /** The identity list, or null when identity assets are off. */
  list: Rc3IdentityList | null;
}

export interface DrawAllPlan<R extends Row = Row> {
  /** The series' own sheet of the same person at the same age is applied: free (spec D1, D5). */
  reuse: R[];
  /** Drawn on the series sheet of the same person at another age as the face reference (spec D2, D4). */
  reference: R[];
  /** Drawn with nothing from the series. */
  draw: R[];
  /** The script does not reach it: a story-pack character no beat uses, or a glossary item no beat tags (spec D7). */
  outside: R[];
  /** With the age switch: the base's face is not approved, so there is nothing to anchor on (spec D12). */
  unapproved: R[];
  /** Linked to a character that has no sheet and gets none here (spec D11). */
  blocked: R[];
}

/** What the series gives an entry: its own sheet, a face reference, or nothing. */
export type SeriesKind = 'reuse' | 'reference' | null;

/** Left out of a batch, and marked on its card: the script's scenes do not reach it (spec D7). */
export const isOutsideScript = (row: Pick<Row, 'kind' | 'inScript' | 'reached'>): boolean => row.inScript === false || (row.kind === 'item' && row.reached === false);

/**
 * The character whose new picture this row must wait for. Null with the age switch on: the anchor is then the base's
 * approved face, which a drawing cannot supply, so there is no order to keep (`faceMissing` leaves the row out).
 */
function baseOf(row: Row, list: Rc3IdentityList | null): string | null {
  if (row.kind !== 'character' || !list || list.variantBases) return null;
  return list.records?.[row.id]?.inheritsFrom ?? null;
}

const faceMissing = (row: Row, list: Rc3IdentityList | null): boolean => {
  const base = row.kind === 'character' ? list?.variantBases?.[row.id] : undefined;
  return Boolean(base && !base.faceUrl);
};

/** Whether the row is linked to another version of its character, by whichever source the server uses. */
export const isLinked = (row: Row, list: Rc3IdentityList | null): boolean =>
  baseOf(row, list) !== null || (row.kind === 'character' && Boolean(list?.variantBases?.[row.id]));

/** 'ready': the base has its picture; 'drawing': one is on its way; 'none': neither. */
function baseState(baseId: string, view: DrawAllView): 'ready' | 'drawing' | 'none' {
  const key = `character:${baseId}`;
  if (view.drawing(key)) return 'drawing';
  const card = view.rows.find((row) => keyOf(row) === key);
  if (card?.imageRef || view.list?.rows.find((row) => row.entityId === baseId)?.sheetImageRef) return 'ready';
  return 'none';
}

/**
 * What "Draw all remaining" fills, and what it leaves out and why. Each entry is in exactly one group, the first match
 * of: outside, reuse, unapproved, reference, draw or blocked (spec D5).
 */
export function planDrawAll<R extends Row>(view: DrawAllView<R>, seriesKind: (row: R) => SeriesKind): DrawAllPlan<R> {
  const remaining = view.rows.filter((row) => row.docId && !row.imageRef && !view.drawing(keyOf(row)));
  const outside = remaining.filter(isOutsideScript);
  const inside = remaining.filter((row) => !isOutsideScript(row));
  const kinds = new Map(inside.map((row) => [keyOf(row), seriesKind(row)]));
  const reuse = inside.filter((row) => kinds.get(keyOf(row)) === 'reuse');
  const rest = inside.filter((row) => !reuse.includes(row));
  const unapproved = rest.filter((row) => faceMissing(row, view.list));
  const candidates = rest.filter((row) => !unapproved.includes(row));

  // A reused base gets its picture before the draws start (spec D8), so a row linked to it is not blocked.
  const reused = new Set(reuse.map(keyOf));
  // Grown from the rows that wait for nothing, so a chain is followed and a loop of links is never let in.
  const accepted = new Set<string>();
  for (let grew = true; grew; ) {
    grew = false;
    for (const row of candidates) {
      if (accepted.has(keyOf(row))) continue;
      const base = baseOf(row, view.list);
      const baseKey = base === null ? '' : `character:${base}`;
      if (base === null || accepted.has(baseKey) || reused.has(baseKey) || baseState(base, view) !== 'none') {
        accepted.add(keyOf(row));
        grew = true;
      }
    }
  }
  const drawn = candidates.filter((row) => accepted.has(keyOf(row)));
  return {
    reuse,
    reference: drawn.filter((row) => kinds.get(keyOf(row)) === 'reference'),
    draw: drawn.filter((row) => kinds.get(keyOf(row)) !== 'reference'),
    outside,
    unapproved,
    blocked: candidates.filter((row) => !accepted.has(keyOf(row))),
  };
}

/** The waiting rows to start now, and those that can no longer be drawn. `active` is how many of the batch are drawing. */
export function nextDrawAll(
  pending: readonly string[],
  active: number,
  view: DrawAllView
): { start: string[]; skip: string[]; drop: string[] } {
  const start: string[] = [];
  const skip: string[] = [];
  const drop: string[] = [];
  const waiting: Array<{ key: string; base: string }> = [];
  for (const key of pending) {
    const row = view.rows.find((r) => keyOf(r) === key);
    // Gone, drawn meanwhile, or started by its own button: never paid for a second time here.
    if (!row?.docId || row.imageRef || view.drawing(key)) {
      drop.push(key);
      continue;
    }
    if (faceMissing(row, view.list)) {
      skip.push(key);
      continue;
    }
    const base = baseOf(row, view.list);
    if (base === null || baseState(base, view) === 'ready') start.push(key);
    else waiting.push({ key, base });
  }
  // A waiting row goes on waiting only while its base draws, or is reached by rows that are still to be drawn.
  const coming = new Set(start);
  for (let grew = true; grew; ) {
    grew = false;
    for (const { key, base } of waiting) {
      if (coming.has(key)) continue;
      if (coming.has(`character:${base}`) || baseState(base, view) === 'drawing') {
        coming.add(key);
        grew = true;
      }
    }
  }
  skip.push(...waiting.filter(({ key }) => !coming.has(key)).map(({ key }) => key));
  return { start: start.slice(0, Math.max(0, DRAW_ALL_LIMIT - active)), skip, drop };
}
