/**
 * Slice 6 (fact authority, 2026-12-15): which outputs of an episode were made from approved facts that changed since,
 * read from the server (`/api/rc4-fact-sync`, backend `app/services/rc4_fact_sync.py`). Nothing here judges anything:
 * the server names each out-of-date output, why, and what would fix it; the page only says so in plain words.
 *
 * Anything the page cannot read is "not checked", never "up to date". A fix the server marks paid is only ever shown
 * as words: the page never starts one.
 */

import type { Rc3ServerConfig } from '@/lib/rc3/useRc3Config';

export type FactSyncStatus = 'current' | 'stale' | 'unknown';

export const FACT_SYNC_LAYERS = ['direction', 'frame', 'keyframe', 'clip', 'cut'] as const;
export type FactSyncLayer = (typeof FACT_SYNC_LAYERS)[number];

/**
 * The reasons, in the server's order. `other`: a reason this page does not know yet (a newer server). The four before
 * `unchecked` are why the server could not judge a shot (its `unchecked` reason's subject, review N-4): a read that
 * failed, or the shot held for something a retry cannot fix, each named in its own plain words.
 */
export const FACT_SYNC_KINDS = [
  'character', 'gender', 'outfit', 'look', 'age', 'voice', 'object', 'place', 'facing', 'scale', 'door', 'camera',
  'picture', 'instructions', 'direction', 'upstream', 'redrawn', 'direction_not_approved', 'no_staging',
  'records_not_ready', 'not_read', 'unchecked', 'other',
] as const;
export type FactSyncKind = (typeof FACT_SYNC_KINDS)[number];

/** The server's subjects of an `unchecked` reason that say why a shot could not be judged (`rc4_fact_sync.READS`, …). */
const UNCHECKED_WHY: Readonly<Record<string, FactSyncKind>> = {
  reads: 'not_read',
  direction_not_owner_approved: 'direction_not_approved',
  no_scene_graph: 'no_staging',
  no_step3_package: 'records_not_ready',
};

/** The page's own reasons: the server never names these as a kind (read from an `unchecked` reason's subject only). */
const PAGE_ONLY: ReadonlySet<string> = new Set(Object.values(UNCHECKED_WHY));

export const FACT_SYNC_ACTIONS = [
  'recompile_frame', 'rewrite_storyboard', 'remake_direction', 'redraw_keyframe', 'redraw_clip', 'revoice_clip', 'recut',
] as const;
export type FactSyncAction = (typeof FACT_SYNC_ACTIONS)[number];

/** The fixes that call a paid model. Shown as paid whatever the server says: the page never shows one as free. */
const PAID: ReadonlySet<FactSyncAction> = new Set([
  'rewrite_storyboard', 'remake_direction', 'redraw_keyframe', 'redraw_clip', 'revoice_clip',
]);

export interface FactSyncOffer {
  action: FactSyncAction;
  paid: boolean;
}

export interface FactSyncItem {
  layer: FactSyncLayer;
  /** A shot id (frames, keyframes, clips), a cut id, or `direction`. */
  id: string;
  status: FactSyncStatus;
  /** The reasons, each named once, in the server's order. */
  kinds: FactSyncKind[];
  offers: FactSyncOffer[];
  /** A cut: it is the project's final video now. */
  finalVideo: boolean;
  /** A cut: the shots it was made from. */
  shots: string[];
}

export interface FactSyncReport {
  status: FactSyncStatus;
  /** Every output the server named, in the order a story is made. */
  items: FactSyncItem[];
  stale: number;
  unknown: number;
}

/** Fact synchronisation runs on the server (with the fact gate). A missing or unreadable config says it does not. */
export function factSyncOn(config: Rc3ServerConfig | null | undefined): boolean {
  return config?.factSync === true;
}

const ID = /^[A-Za-z0-9_-]{1,128}$/;

/**
 * The backend query for the page's query, or null when a project, a run, a direction or a storyboard is missing or
 * malformed. A plan is optional (with it, the clips and the finished videos are read too); a malformed one is refused.
 */
export function factSyncBackendQuery(params: URLSearchParams): string | null {
  const project = params.get('projectId');
  const run = params.get('runId');
  const direction = params.get('directionId');
  const storyboard = params.get('storyboardId');
  const plan = params.get('planId');
  if (!project || project.length > 128) return null;
  for (const id of [run, direction, storyboard]) if (!id || !ID.test(id)) return null;
  if (plan !== null && !ID.test(plan)) return null;
  const query = new URLSearchParams({
    project_id: project,
    run_id: run as string,
    direction_id: direction as string,
    storyboard_id: storyboard as string,
  });
  if (plan !== null) query.set('plan_id', plan);
  return query.toString();
}

function statusOf(value: unknown): FactSyncStatus {
  return value === 'current' || value === 'stale' ? value : 'unknown';
}

function kindOf(cause: unknown): FactSyncKind {
  const c = (cause && typeof cause === 'object' ? cause : {}) as Record<string, unknown>;
  const value = c.kind;
  if (value === 'unchecked' && typeof c.subject === 'string' && Object.hasOwn(UNCHECKED_WHY, c.subject)) {
    return UNCHECKED_WHY[c.subject];
  }
  return typeof value === 'string' && (FACT_SYNC_KINDS as readonly string[]).includes(value) && value !== 'other' &&
    !PAGE_ONLY.has(value)
    ? (value as FactSyncKind)
    : 'other';
}

function parseItem(value: unknown, layer: FactSyncLayer): FactSyncItem | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const v = value as Record<string, unknown>;
  if (typeof v.id !== 'string' || !v.id) return null;
  const status = statusOf(v.status);
  const kinds: FactSyncKind[] = [];
  for (const c of Array.isArray(v.causes) ? v.causes : []) {
    const kind = kindOf(c);
    if (!kinds.includes(kind)) kinds.push(kind);
  }
  // An item the server could not judge, without a reason, is still "not checked".
  if (status === 'unknown' && kinds.length === 0) kinds.push('unchecked');
  const offers: FactSyncOffer[] = [];
  for (const o of Array.isArray(v.offers) ? v.offers : []) {
    const action = (o as Record<string, unknown> | null)?.action;
    if (typeof action !== 'string' || !(FACT_SYNC_ACTIONS as readonly string[]).includes(action)) continue;
    const known = action as FactSyncAction;
    if (offers.some((x) => x.action === known)) continue;
    offers.push({ action: known, paid: PAID.has(known) || (o as Record<string, unknown>).paid === true });
  }
  const shots = Array.isArray(v.shots) ? v.shots.filter((s): s is string => typeof s === 'string') : [];
  return {
    layer,
    id: v.id,
    status,
    kinds: FACT_SYNC_KINDS.filter((k) => kinds.includes(k)),
    offers: status === 'current' ? [] : offers,
    finalVideo: v.finalVideo === true,
    shots,
  };
}

const LISTS: Array<[FactSyncLayer, string]> = [
  ['frame', 'frames'],
  ['keyframe', 'keyframes'],
  ['clip', 'clips'],
  ['cut', 'cuts'],
];

/** The server's answer as the page uses it. Anything unreadable is "not checked", never "up to date". */
export function parseFactSync(value: unknown): FactSyncReport {
  const v = (value && typeof value === 'object' && !Array.isArray(value) ? value : {}) as Record<string, unknown>;
  const items: FactSyncItem[] = [];
  const direction = parseItem(v.direction, 'direction');
  if (direction) items.push(direction);
  for (const [layer, key] of LISTS) {
    for (const entry of Array.isArray(v[key]) ? (v[key] as unknown[]) : []) {
      const item = parseItem(entry, layer);
      if (item) items.push(item);
    }
  }
  const stale = items.filter((i) => i.status === 'stale').length;
  const unknown = items.filter((i) => i.status === 'unknown').length;
  // The page's own count decides with the server's: a server "current" with an item out of date is not "current".
  const said = statusOf(v.status);
  const status: FactSyncStatus =
    stale > 0 || said === 'stale' ? 'stale' : unknown > 0 || said === 'unknown' || items.length === 0 ? 'unknown' : 'current';
  return { status, items, stale, unknown };
}

/** The items the page lists for these layers: out of date first, then not checked; up to date ones are not listed. */
export function factSyncShown(report: FactSyncReport | null, layers: readonly FactSyncLayer[]): FactSyncItem[] {
  if (!report) return [];
  const mine = report.items.filter((i) => layers.includes(i.layer) && i.status !== 'current');
  return [...mine.filter((i) => i.status === 'stale'), ...mine.filter((i) => i.status === 'unknown')];
}

/** The free fix the page itself can run for a 05 frame: check its words again against the approved facts. */
export function canResync(item: FactSyncItem): boolean {
  return item.layer === 'frame' && item.status === 'stale' && item.offers.some((o) => o.action === 'recompile_frame' && !o.paid);
}

export class FactSyncError extends Error {
  constructor(readonly status: number) {
    super(`status ${status}`);
    this.name = 'FactSyncError';
  }
}

export interface FactSyncIds {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  planId?: string | null;
}

export async function getFactSync(ids: FactSyncIds): Promise<FactSyncReport> {
  const query = new URLSearchParams({
    projectId: ids.projectId,
    runId: ids.runId,
    directionId: ids.directionId,
    storyboardId: ids.storyboardId,
    ...(ids.planId ? { planId: ids.planId } : {}),
  }).toString();
  const response = await fetch(`/api/rc4-fact-sync?${query}`);
  if (!response.ok) throw new FactSyncError(response.status);
  return parseFactSync(await response.json().catch(() => null));
}
