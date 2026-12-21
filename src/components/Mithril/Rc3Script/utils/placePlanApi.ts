'use client';

/**
 * The place plan (owner decision 2026-12-19), through the Next proxy `/api/rc3-place-plan`: what is in each place, worked
 * out from the script, what its doors open onto, and its two pictures. Shapes as the backend's `rc3_place_plan.summary`.
 */

export interface PlaceText {
  ko?: string;
  en?: string;
}

/** Where a value comes from: the story (with its sentence), worked out, or the person. */
export interface PlaceSource {
  basis: 'stated' | 'guess' | 'user';
  quote?: string;
  paragraph?: string;
}

/** As one sees it coming in by the main door. `wall`: the place has no door to come in by. */
export type PlaceWhere = 'far' | 'left' | 'right' | 'door' | 'middle' | 'wall';

export interface PlaceThing extends PlaceSource {
  id: string;
  label: PlaceText;
  look: string;
  where: PlaceWhere;
}

export interface PlaceOpening extends PlaceSource {
  id: string;
  label: PlaceText;
  kind: 'door' | 'archway' | 'window';
  /** The place on the other side. */
  to: string;
  toLabel: PlaceText;
  /** Which way a door opens, as seen from this place. */
  opens: 'in' | 'out' | null;
}

/** What an AI look at a drawn picture found against the place's list (backend `rc3_room_check`). */
export type PlaceCheckKind = 'there' | 'handle' | 'front' | 'straight' | 'look' | 'more_doors' | 'more_things' | 'living' | 'marks';

export interface PlacePictureCheck {
  /** `unchecked`: the look could not run. `missed`: drawn from another angle than asked for, so nothing was compared. */
  status: 'ok' | 'differs' | 'unchecked' | 'missed';
  /** `thing`: what it is about; null for the picture as a whole. `unsure`: nobody could tell from the picture. */
  findings: Array<{ kind: PlaceCheckKind; thing: PlaceText | null; unsure: boolean }>;
}

export interface PlacePicture {
  view: 'in' | 'back';
  imageRef: string | null;
  /** The list changed after it was drawn. */
  outOfDate: boolean;
  /** Absent: it was never looked at. */
  check?: PlacePictureCheck;
}

export interface PlaceSummary extends PlaceSource {
  place: string;
  /** A space the script never names (a corridor behind a door). */
  workedOut: boolean;
  label: PlaceText;
  things: PlaceThing[];
  opensOnto: PlaceOpening[];
  pictures: PlacePicture[];
  /** The person's yes to this place as it stands; any change or new picture asks again. Absent: a space with no card. */
  approval?: 'approved' | 'waiting' | 'not_drawn';
}

export interface PlaceGroup {
  group: string[];
  version: number;
  places: PlaceSummary[];
  toDraw: Array<{ room: string; view: 'in' | 'back' }>;
}

export interface PlaceWork {
  status?: 'running' | 'done' | 'failed';
  error?: string | null;
  done?: number;
  count?: number;
  places?: string[];
}

export interface PlacePlanView {
  plan: PlaceWork | null;
  pictures: PlaceWork | null;
  /** Places with nothing worked out for the script as it is now. */
  open: string[];
  groups: PlaceGroup[];
  planUsd: number;
  pictureUsd: number;
  /** New pictures are looked at against their list; one without a check says so. */
  looksAtPictures?: boolean;
}

export interface PlaceValues {
  label?: PlaceText;
  look?: string;
  where?: Exclude<PlaceWhere, 'wall'>;
  opens?: 'in' | 'out';
}

export interface PlaceChange {
  place: string;
  op: 'add' | 'edit' | 'remove';
  target?: string;
  values?: PlaceValues;
}

export class PlacePlanError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined
  ) {
    super(code || `status ${status}`);
    this.name = 'PlacePlanError';
  }
}

const BASE = '/api/rc3-place-plan';

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init);
  const data = (await response.json().catch(() => ({}))) as T & { code?: string };
  if (!response.ok) throw new PlacePlanError(response.status, data?.code);
  return data;
}

const send = (method: 'POST' | 'PATCH', body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export function readPlacePlan(projectId: string, runId: string | null): Promise<PlacePlanView> {
  const run = runId ? `&runId=${encodeURIComponent(runId)}` : '';
  return call<PlacePlanView>(`?projectId=${encodeURIComponent(projectId)}${run}`);
}

/** Paid: one reading of the script. `places`: these again, changed or not; none, every place that is still open. */
export function makePlacePlan(projectId: string, runId: string | null, estimateUsd: number, places?: string[]) {
  return call<{ outcome: string }>('', send('POST', { projectId, runId, ...(places ? { places } : {}), estimateUsd }));
}

/** Free: one correction. The layout is worked out again at once. */
export function changePlace(projectId: string, change: PlaceChange): Promise<PlaceGroup> {
  return call<PlaceGroup>('', send('PATCH', { projectId, ...change }));
}

/** Free: the person approves one place as its card shows it. */
export function approvePlace(projectId: string, place: string): Promise<PlaceGroup> {
  return call<PlaceGroup>('/approve', send('POST', { projectId, place }));
}

/** Paid: the pictures these rooms lack, never more than `count`. */
export function drawPlacePictures(projectId: string, place: string, rooms: string[], count: number, estimateUsd: number, style = '') {
  return call<{ outcome: string; count: number }>('/pictures', send('POST', { projectId, place, rooms, count, estimateUsd, ...(style ? { projectStyle: style } : {}) }));
}
