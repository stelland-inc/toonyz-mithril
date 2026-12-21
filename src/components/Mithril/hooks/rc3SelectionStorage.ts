/**
 * The RC3 step picks (part, script, direction, storyboard, video plan) kept per project in this browser, so a reload
 * keeps what the producer chose instead of jumping back to the newest of each.
 *
 * Only ids are kept, never the items. What is read back is checked for shape only: the step pickers
 * (`pickApproved`, `useRc3Upstream`) already fall back to the newest usable item when a kept pick is no longer
 * usable, and the left-out-direction notice says why. The one-shot focus fields are never kept.
 */
export interface StoredRc3Picks {
  partIndex: number | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  planId: string | null;
}

const KEY_PREFIX = 'mithril.rc3Picks.';
const VERSION = 1;

/** The storage this helper reads and writes; a test passes its own. */
export type PickStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function browserStorage(): PickStorage | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null;
  } catch {
    // Storage can be blocked (private mode, a sandboxed frame): the picks then live in memory only, as before.
    return null;
  }
}

export function rc3PicksKey(projectId: string): string {
  return `${KEY_PREFIX}${projectId}`;
}

const id = (value: unknown): string | null => (typeof value === 'string' && value.trim() !== '' ? value : null);
const part = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null;

/** The picks kept for a project, or null when none are kept or what is kept cannot be read. */
export function readRc3Picks(projectId: string | null, storage: PickStorage | null = browserStorage()): StoredRc3Picks | null {
  if (!projectId || !storage) return null;
  let raw: string | null;
  try {
    raw = storage.getItem(rc3PicksKey(projectId));
  } catch {
    return null;
  }
  if (!raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
  const record = parsed as Record<string, unknown>;
  if (record.v !== VERSION) return null;
  return {
    partIndex: part(record.partIndex),
    runId: id(record.runId),
    directionId: id(record.directionId),
    storyboardId: id(record.storyboardId),
    planId: id(record.planId),
  };
}

/** Keeps the picks for a project; with nothing picked the entry is removed. Never throws. */
export function writeRc3Picks(
  projectId: string | null,
  picks: StoredRc3Picks,
  storage: PickStorage | null = browserStorage()
): void {
  if (!projectId || !storage) return;
  const clean: StoredRc3Picks = {
    partIndex: part(picks.partIndex),
    runId: id(picks.runId),
    directionId: id(picks.directionId),
    storyboardId: id(picks.storyboardId),
    planId: id(picks.planId),
  };
  try {
    if (Object.values(clean).every((value) => value === null)) {
      storage.removeItem(rc3PicksKey(projectId));
      return;
    }
    storage.setItem(rc3PicksKey(projectId), JSON.stringify({ v: VERSION, ...clean }));
  } catch {
    // Full or blocked storage: the picks stay in memory for this visit.
  }
}
