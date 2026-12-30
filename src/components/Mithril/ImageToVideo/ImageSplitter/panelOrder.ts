import type { MangaPanel, ReadingDirection } from './types';

/** Boxes ([ymin, xmin, ymax, xmax]) sharing half the lower one's height are one row, read in `direction`. */
function precedes(a: number[], b: number[], direction: ReadingDirection): boolean {
  const shared = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
  if (shared > Math.min(a[2] - a[0], b[2] - b[0]) / 2) {
    return direction === 'rtl' ? a[1] + a[3] > b[1] + b[3] : a[1] + a[3] < b[1] + b[3];
  }
  return a[0] + a[2] < b[0] + b[2];
}

/** Puts a hand-drawn panel before the first panel read after it. The other panels keep their order. */
export function insertInReadingOrder(panels: MangaPanel[], panel: MangaPanel, direction: ReadingDirection): MangaPanel[] {
  const at = panels.findIndex((other) => precedes(panel.box_2d, other.box_2d, direction));
  return at < 0 ? [...panels, panel] : [...panels.slice(0, at), panel, ...panels.slice(at)];
}
