import type { Rc3Run } from '../../services/firestore/types';

/** Which Story Splitter part a run came from, and its number among that part's runs. */
export interface Rc3RunTag {
  /** 1-based part number; null when the run doc has no `source.partIndex`. */
  part: number | null;
  /** 1-based, oldest first within the part, so it does not shift when a new run lands. */
  seq: number;
}

/**
 * Tag every run with its part and per-part number. `runs` must be the full list (not only the
 * approved ones), newest first as `subscribeToRc3Runs` delivers it, so the script page and the
 * stepper pickers show the same label for the same run.
 */
/**
 * Audit P1.7 (UX-09): a stable number per doc, oldest first, from a newest-first list. A tab labelled
 * by its list position shifted every time a new doc landed ("#1" was always the newest), and a
 * storyboard was made from the wrong direction (QA 2026-11-14).
 */
export function seqById<T extends { id: string }>(newestFirst: T[]): Record<string, number> {
  return Object.fromEntries(newestFirst.map((doc, index) => [doc.id, newestFirst.length - index]));
}

export function rc3RunTags(runs: Rc3Run[]): Record<string, Rc3RunTag> {
  const tags: Record<string, Rc3RunTag> = {};
  const counts = new Map<number | null, number>();
  for (let i = runs.length - 1; i >= 0; i -= 1) {
    const run = runs[i];
    const partIndex = run.source?.partIndex ?? null;
    const seq = (counts.get(partIndex) ?? 0) + 1;
    counts.set(partIndex, seq);
    tags[run.id] = { part: partIndex === null ? null : partIndex + 1, seq };
  }
  return tags;
}

/**
 * "Part 2 · #1". `partLabel` turns a part number into the localized part name
 * (`rc3_script_source_part`). A run without a part shows only its number.
 */
export function formatRc3RunTag(tag: Rc3RunTag | undefined, partLabel: (n: number) => string): string {
  if (!tag) return '#?';
  return tag.part === null ? `#${tag.seq}` : `${partLabel(tag.part)} · #${tag.seq}`;
}
