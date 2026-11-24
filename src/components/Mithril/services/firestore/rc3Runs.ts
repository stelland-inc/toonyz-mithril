import {
  collection,
  deleteField,
  doc,
  onSnapshot,
  orderBy,
  query,
  setDoc,
  Timestamp,
  type Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type {
  BackgroundDocument,
  PropDocument,
  Rc3Clip,
  Rc3ClipVoice,
  Rc3Cut,
  Rc3DialogueTiming,
  Rc3Direction,
  Rc3Frame,
  Rc3LineDirection,
  Rc3FrameHistoryEntry,
  Rc3LipsyncStatus,
  Rc3Run,
  Rc3Storyboard,
  Rc3StoryboardFrame,
  Rc3VideoPlan,
} from './types';

/**
 * RC3 test-lane runs (#980): `projects/{projectId}/rc3Runs/{runId}`.
 *
 * The backend writes everything except `approval`. Nothing outside the RC3 Script page
 * reads this collection, and `copyProject` does not copy it.
 */
function getRunsCollection(projectId: string) {
  return collection(db, 'projects', projectId, 'rc3Runs');
}

/** Fill the arrays a half-written (still `running`) run doc may not have yet. */
export function toRc3Run(id: string, data: Partial<Rc3Run>): Rc3Run {
  return {
    status: 'running',
    source: { partIndex: null, textDigest: '', paragraphCount: null },
    brief: {},
    model: null,
    storyPack: null,
    storyIssues: [],
    script: null,
    scriptIssues: [],
    checkErrors: [],
    views: null,
    approval: null,
    lastBudgetUsd: null,
    modelScript: null,
    edited: false,
    edits: [],
    calls: [],
    error: null,
    jobId: id,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
  };
}

/** Newest first; a run whose server timestamp has not landed yet sorts first. */
export function sortRc3Runs(runs: Rc3Run[]): Rc3Run[] {
  const seconds = (run: Rc3Run) => run.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...runs].sort((a, b) => seconds(b) - seconds(a));
}

export function subscribeToRc3Runs(
  projectId: string,
  callback: (runs: Rc3Run[]) => void
): Unsubscribe {
  return onSnapshot(getRunsCollection(projectId), (snapshot) => {
    callback(
      sortRc3Runs(
        snapshot.docs.map((docSnapshot) => toRc3Run(docSnapshot.id, docSnapshot.data() as Partial<Rc3Run>))
      )
    );
  });
}

/**
 * True only while the approval still matches the script on the run. A run whose script was
 * replaced after approval (never done by the page today) would not count.
 */
export function isRc3ScriptApproved(run: Rc3Run): boolean {
  return Boolean(
    run.approval && run.views && run.approval.scriptDigest === run.views.scriptDigest
  );
}

/**
 * True when the PD approved an earlier version of the script and a later edit moved the
 * digest, so the page must ask for approval again (#995 O4). False with no approval at all.
 */
export function isRc3ScriptApprovedEarlier(run: Rc3Run): boolean {
  return Boolean(run.approval && run.views && run.approval.scriptDigest !== run.views.scriptDigest);
}

/**
 * Record the PD's approval of a run's script (#980 R8).
 *
 * `merge: true` and the one `approval` key, like `markAdaptationReviewed`: it must never
 * rewrite the script it signs off. `scriptDigest` pins the approval to the script the PD
 * was shown (`run.views.scriptDigest`); the approver comes from the session user, never
 * from the run or the model.
 */
export async function markRc3ScriptApproved(
  projectId: string,
  runId: string,
  scriptDigest: string,
  approver: { id: string; name: string },
  reason?: string
): Promise<void> {
  // Audit P0.3: the server applies the approval rule and writes it; the approver id is the
  // session's, the name is display only.
  await postApproval('/api/rc3-approvals/script', {
    projectId,
    runId,
    scriptDigest,
    approverName: approver.name,
    ...(reason ? { reason } : {}),
  });
}

/**
 * Audit P0.3: why the server refused an approval (`code`), and how each error can be repaired. S3-007 R-M1: `sheets`,
 * for a `sheets_changed` refusal, the asset ids of the sheets that changed (shown by name, never as ids).
 */
export class Rc3ApprovalError extends Error {
  constructor(
    message: string,
    readonly code: string | undefined,
    readonly errors: string[],
    readonly repairs: Record<string, string[]>,
    readonly sheets: string[] = []
  ) {
    super(message);
    this.name = 'Rc3ApprovalError';
  }
}

async function postApproval(url: string, body: Record<string, unknown>): Promise<void> {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (response.ok) return;
  const data = await response.json().catch(() => ({}));
  throw new Rc3ApprovalError(
    data.error || 'Failed to approve',
    data.code,
    data.errors ?? [],
    data.repairs ?? {},
    Array.isArray(data.sheets) ? data.sheets.filter((s: unknown): s is string => typeof s === 'string') : []
  );
}

// --- Direction (#981): projects/{projectId}/rc3Runs/{runId}/directions/{directionId} ---

function getDirectionsCollection(projectId: string, runId: string) {
  return collection(db, 'projects', projectId, 'rc3Runs', runId, 'directions');
}

/** Fill the fields a half-written (still `running`) direction doc may not have yet. */
export function toRc3Direction(
  id: string,
  runId: string,
  data: Partial<Rc3Direction>
): Rc3Direction {
  return {
    status: 'running',
    scriptDigest: '',
    model: null,
    assets: [],
    assetSources: {},
    unused: [],
    unlinked: [],
    missing: { characters: [], locations: [] },
    direction: null,
    issues: [],
    checkErrors: [],
    directionDigest: null,
    approval: null,
    autoStart: null,
    modelDirection: null,
    edited: false,
    edits: [],
    calls: [],
    error: null,
    jobId: id,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
    runId,
  };
}

/** Newest first, same rule as runs. */
export function sortRc3Directions(directions: Rc3Direction[]): Rc3Direction[] {
  const seconds = (d: Rc3Direction) => d.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...directions].sort((a, b) => seconds(b) - seconds(a));
}

export function subscribeToRc3Directions(
  projectId: string,
  runId: string,
  callback: (directions: Rc3Direction[]) => void
): Unsubscribe {
  return onSnapshot(getDirectionsCollection(projectId, runId), (snapshot) => {
    callback(
      sortRc3Directions(
        snapshot.docs.map((docSnapshot) =>
          toRc3Direction(docSnapshot.id, runId, docSnapshot.data() as Partial<Rc3Direction>)
        )
      )
    );
  });
}

/**
 * A direction is current while the digest it was made on equals the run's script digest
 * (#995 D5). Mirrors the backend `direction_is_current`: fails open when either digest is
 * missing, so only a real mismatch is stale.
 */
export function isRc3DirectionCurrent(direction: Rc3Direction, run: Rc3Run): boolean {
  const runDigest = run.views?.scriptDigest;
  const pinned = direction.scriptDigest;
  if (!runDigest || !pinned) return true;
  return pinned === runDigest;
}

function sheetStamp(value: unknown): number | null {
  return typeof value === 'number' ? value : null;
}

/**
 * Asset ids whose sheet changed since `direction` read it (#1000 D9). Empty = current.
 * Mirrors the backend `direction_sheets_current` and is held to the same fixture
 * (`mithril-backend/tests/fixtures/rc3_sheet_pin_cases.json`).
 *
 * No `sheetPin` (a direction made before #1000) is current. A pinned sheet changed when its
 * doc is gone, its trimmed description differs, or its draw stamp differs (`null` vs a number
 * counts). Prompt and reference edits are not pinned, so they never show up here.
 *
 * After the pinned changes come the sheets that appeared for something the direction listed in
 * `missing` (#1024), characters, items, then locations. An empty pin (`{}`) is checked for
 * those; only an absent pin is skipped.
 *
 * `pinImage` (Step 3 M0, S3-007): sheet image pinning is enforced (`step3SheetPin` with the foundation
 * switch, O-10). Even then the image counts only for a direction marked `sheetPinImage` when it was made
 * (O-8, forward only). For such a direction a pinned sheet also changed when the image its snapshot took
 * (`assetSources[id].imageRef`) is no longer on the sheet: the snapshot's address, normalized
 * (`normalizeImageAddress`, O-7), is none of the sheet's normalized addresses now (O-9: a prop's one image;
 * any angle of a background). A source whose `imageRef` is not a string is not compared. Known limit
 * (accepted with O-9): a picture redrawn at the same address with the same stamp is invisible. Off, or for
 * an unmarked direction: as before M0.
 */
export function rc3DirectionSheetChanges(
  direction: Rc3DirectionSheetsLike,
  props: Rc3SheetPropLike[],
  backgrounds: Rc3SheetBackgroundLike[],
  options?: { pinImage?: boolean }
): string[] {
  const pin = direction.sheetPin;
  if (!pin) return [];
  const propsById = new Map(props.map((p) => [p.id, p]));
  const backgroundsById = new Map(backgrounds.map((b) => [b.id, b]));

  const compareImage = Boolean(options?.pinImage) && direction.sheetPinImage === true;
  const changed: string[] = [];
  for (const [assetId, pinned] of Object.entries(pin)) {
    const source = direction.assetSources?.[assetId];
    let description: string;
    let drawnAt: number | null;
    let images: Set<string>;
    if (source?.sheetType === 'prop') {
      const prop = propsById.get(source.docId);
      if (!prop) {
        changed.push(assetId);
        continue;
      }
      description = typeof prop.description === 'string' ? prop.description : '';
      drawnAt = sheetStamp(prop.sheetDrawnAt);
      images = new Set([normalizeImageAddress(prop.designSheetImageRef)]);
    } else if (source?.sheetType === 'background') {
      const background = backgroundsById.get(source.docId);
      if (!background) {
        changed.push(assetId);
        continue;
      }
      description = typeof background.description === 'string' ? background.description : '';
      const medium = (background.angles ?? []).find((a) => a.angle === 'medium');
      drawnAt = sheetStamp(medium?.sheetDrawnAt);
      images = backgroundImages(background);
    } else {
      changed.push(assetId);
      continue;
    }
    if (description.trim() !== (pinned.description ?? '').trim() || drawnAt !== sheetStamp(pinned.drawnAt)) {
      changed.push(assetId);
    } else if (
      compareImage &&
      typeof source.imageRef === 'string' &&
      !images.has(normalizeImageAddress(source.imageRef))
    ) {
      changed.push(assetId);
    }
  }
  for (const assetId of rc3SheetsAppeared(direction, props, backgrounds)) {
    if (!changed.includes(assetId)) changed.push(assetId);
  }
  return changed;
}

/** What the sheet checks read from a direction. `missing` is absent on old directions. */
export type Rc3DirectionSheetsLike = Pick<Rc3Direction, 'assetSources' | 'sheetPin'> &
  Partial<Pick<Rc3Direction, 'missing' | 'sheetPinImage'>>;
export type Rc3SheetPropLike = Pick<
  PropDocument,
  'id' | 'description' | 'sheetDrawnAt' | 'category' | 'name' | 'designSheetImageRef'
>;
export type Rc3SheetBackgroundLike = Pick<
  BackgroundDocument,
  'id' | 'description' | 'angles' | 'matchedLocationId'
>;

// `str.strip()` on the backend `_text`: anything that is not a string reads as empty.
function trimmed(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

/**
 * The characters an image address is trimmed of before it is compared (S3-007, O-7): JavaScript's
 * `String.prototype.trim` set and Python's `str.isspace` set together, so the page and the backend
 * (`rc3_direction.IMAGE_ADDRESS_SPACE`) trim exactly the same characters. Held to the shared fixture
 * (`mithril-backend/tests/fixtures/rc3_image_address_cases.json`, `space`).
 */
export const IMAGE_ADDRESS_SPACE =
  '\t\n\x0b\x0c\r\x1c\x1d\x1e\x1f \x85\xa0\u1680' +
  '\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a' +
  '\u2028\u2029\u202f\u205f\u3000\ufeff';

function trimAddress(value: string): string {
  let start = 0;
  let end = value.length;
  while (start < end && IMAGE_ADDRESS_SPACE.includes(value[start])) start += 1;
  while (end > start && IMAGE_ADDRESS_SPACE.includes(value[end - 1])) end -= 1;
  return value.slice(start, end);
}

/**
 * S3-007 (O-7): an image address as the sheet check compares it; never stored. Mirrors the backend
 * `normalize_image_address` and is held to the same fixture.
 *
 * Trimmed of `IMAGE_ADDRESS_SPACE`, then every query parameter whose name is exactly `t` (the older
 * screens' cache-busting `?t=<time>`) is dropped. Everything else is kept as it is: the other parameters,
 * their values, case and order, and a `#` fragment. A parameter's name is what comes before its first `=`
 * (a bare `t` is a name too), parameters are split on `&` only, and the query is what follows the first
 * `?` before the first `#`. Anything that is not a string reads as `''`.
 */
export function normalizeImageAddress(value: unknown): string {
  if (typeof value !== 'string') return '';
  const text = trimAddress(value);
  const cut = text.indexOf('#');
  const head = cut < 0 ? text : text.slice(0, cut);
  const fragment = cut < 0 ? '' : text.slice(cut);
  const mark = head.indexOf('?');
  if (mark < 0) return text;
  const kept = head
    .slice(mark + 1)
    .split('&')
    .filter((part) => {
      const eq = part.indexOf('=');
      return (eq < 0 ? part : part.slice(0, eq)) !== 't';
    });
  return head.slice(0, mark) + (kept.length > 0 ? '?' + kept.join('&') : '') + fragment;
}

// S3-007 (O-9): the backend `_sheet_images` for a background: one normalized address per angle with an
// image, or {''} when no angle has one. Entries that are not objects are skipped.
function backgroundImages(background: Rc3SheetBackgroundLike): Set<string> {
  const images = new Set<string>();
  for (const angle of background.angles ?? []) {
    if (angle === null || typeof angle !== 'object' || Array.isArray(angle)) continue;
    const address = normalizeImageAddress((angle as { imageRef?: unknown }).imageRef);
    if (address !== '') images.add(address);
  }
  return images.size > 0 ? images : new Set(['']);
}

/**
 * Whether the backend `build_assets` would make an asset for `ref` (`sheet_exists`, #1024). The
 * same tests, held to the same fixture: a character prop with a name and sheet image, an object
 * prop named like the item with a sheet image, a background linked by `matchedLocationId` with an
 * image on any angle. `name` is never used to link a background.
 */
function sheetExists(
  kind: 'character' | 'item' | 'background',
  ref: string,
  props: Rc3SheetPropLike[],
  backgrounds: Rc3SheetBackgroundLike[]
): boolean {
  const wanted = ref.trim();
  if (!wanted) return false;
  if (kind === 'background') {
    return backgrounds.some(
      (b) =>
        trimmed(b.matchedLocationId) === wanted &&
        (b.angles ?? []).some((a) => trimmed(a?.imageRef) !== '')
    );
  }
  const category = kind === 'character' ? 'character' : 'object';
  return props.some(
    (p) =>
      p.category === category && trimmed(p.name) === wanted && trimmed(p.designSheetImageRef) !== ''
  );
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/**
 * Script characters and places with no sheet, in order of first appearance (#1025 R8). Mirrors
 * the backend `missing_entities` (characters and locations only) on the same `sheetExists`.
 * The script is `Record<string, unknown>`, so a bad shape reads as empty instead of throwing.
 */
export function rc3MissingSheets(
  script: Record<string, unknown> | null | undefined,
  props: Rc3SheetPropLike[],
  backgrounds: Rc3SheetBackgroundLike[],
  /** IA F-2: ids known to be items (the run's `sourceItemRefs`); such an actor is never a missing character. */
  itemIds?: Iterable<string>
): { characters: string[]; locations: string[] } {
  const characters: string[] = [];
  const locations: string[] = [];
  const items = new Set(itemIds ?? []);
  // Mirrors the backend: an actor named as an item, with no character sheet. An object sheet alone
  // does not make it one (the shared cases' "object prop does not count as a character sheet").
  const isItemActor = (ref: string) => items.has(ref) && !sheetExists('character', ref, props, backgrounds);
  const scenes = asRecord(script)?.scenes;
  if (!Array.isArray(scenes)) return { characters, locations };
  for (const sceneValue of scenes) {
    const scene = asRecord(sceneValue);
    if (!scene) continue;
    const place = scene.location_ref;
    if (
      typeof place === 'string' &&
      place &&
      !locations.includes(place) &&
      !sheetExists('background', place, props, backgrounds)
    ) {
      locations.push(place);
    }
    const beats = Array.isArray(scene.beats) ? scene.beats : [];
    for (const beatValue of beats) {
      const refs = asRecord(beatValue)?.actor_refs;
      if (!Array.isArray(refs)) continue;
      for (const ref of refs) {
        if (
          typeof ref === 'string' &&
          ref &&
          !characters.includes(ref) &&
          !isItemActor(ref) &&
          !sheetExists('character', ref, props, backgrounds)
        ) {
          characters.push(ref);
        }
      }
    }
  }
  return { characters, locations };
}

/** Backgrounds with an image on any angle and no place link: the backend `unlinked` (#1025 R7). */
export function rc3UnlinkedBackgrounds<T extends Rc3SheetBackgroundLike>(backgrounds: T[]): T[] {
  return backgrounds.filter(
    (b) =>
      (b.angles ?? []).some((a) => trimmed(a?.imageRef) !== '') && trimmed(b.matchedLocationId) === ''
  );
}

/** Asset ids of `missing` entries that have a sheet now. Mirrors the backend `sheets_appeared`. */
function rc3SheetsAppeared(
  direction: Rc3DirectionSheetsLike,
  props: Rc3SheetPropLike[],
  backgrounds: Rc3SheetBackgroundLike[]
): string[] {
  const missing = direction.missing;
  if (!missing || typeof missing !== 'object') return [];
  const found: string[] = [];
  const passes: ['characters' | 'items' | 'locations', 'character' | 'item' | 'background', string][] = [
    ['characters', 'character', 'CHAR:'],
    ['items', 'item', 'ITEM:'],
    ['locations', 'background', 'BG:'],
  ];
  for (const [key, kind, prefix] of passes) {
    const refs = missing[key];
    for (const ref of Array.isArray(refs) ? refs : []) {
      if (typeof ref !== 'string' || !sheetExists(kind, ref, props, backgrounds)) continue;
      const assetId = prefix + ref.trim();
      if (!found.includes(assetId)) found.push(assetId);
    }
  }
  return found;
}

/** The prop and background docs a gate compares a direction's `sheetPin` against (#1000 D10). */
export interface Rc3SheetDocsLike {
  props: Rc3SheetPropLike[];
  backgrounds: Rc3SheetBackgroundLike[];
  loaded: boolean;
  /** Step 3 M0 (S3-007): the server's Step 3 switch is on, so the pinned image counts too. Absent = off. */
  pinImage?: boolean;
}

/**
 * True unless the docs are loaded and a sheet the direction pinned changed. Fails open when no
 * docs are given or they are still loading, so a direction never flickers stale (#1000 D10).
 */
export function isRc3DirectionSheetsCurrent(
  direction: Rc3DirectionSheetsLike,
  sheetDocs?: Rc3SheetDocsLike
): boolean {
  if (!sheetDocs || !sheetDocs.loaded) return true;
  return (
    rc3DirectionSheetChanges(direction, sheetDocs.props, sheetDocs.backgrounds, { pinImage: sheetDocs.pinImage })
      .length === 0
  );
}

/** True only while the approval still matches the direction the page shows. */
export function isRc3DirectionApproved(direction: Rc3Direction): boolean {
  return Boolean(
    direction.approval &&
      direction.directionDigest &&
      direction.approval.directionDigest === direction.directionDigest
  );
}

/** True when the PD approved an earlier version of the direction, before an edit (#996 O5). */
export function isRc3DirectionApprovedEarlier(direction: Rc3Direction): boolean {
  return Boolean(direction.approval) && !isRc3DirectionApproved(direction);
}

/**
 * A storyboard is current while it pins the direction's digest (#996 D7). Mirrors the
 * backend `storyboard_is_current`: fails open when either digest is missing.
 */
export function isRc3StoryboardCurrent(storyboard: Rc3Storyboard, direction: Rc3Direction): boolean {
  const current = direction.directionDigest;
  const pinned = storyboard.directionDigest;
  if (!current || !pinned) return true;
  return pinned === current;
}

/**
 * Record the PD's approval of a direction (#981 R9). Same `merge: true`, one-key pattern as
 * `markRc3ScriptApproved`; `directionDigest` pins it to the shots the PD was shown.
 */
export async function markRc3DirectionApproved(
  projectId: string,
  runId: string,
  directionId: string,
  directionDigest: string,
  approver: { id: string; name: string },
  reason?: string
): Promise<void> {
  // Audit P0.3: through the server, like the script approval.
  await postApproval('/api/rc3-approvals/direction', {
    projectId,
    runId,
    directionId,
    directionDigest,
    approverName: approver.name,
    ...(reason ? { reason } : {}),
  });
}

// --- Storyboard (#982): .../directions/{directionId}/storyboards/{storyboardId} ---

function getStoryboardsCollection(projectId: string, runId: string, directionId: string) {
  return collection(db, 'projects', projectId, 'rc3Runs', runId, 'directions', directionId, 'storyboards');
}

function getFramesCollection(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string
) {
  return collection(
    db,
    'projects',
    projectId,
    'rc3Runs',
    runId,
    'directions',
    directionId,
    'storyboards',
    storyboardId,
    'frames'
  );
}

/** Fill the fields a half-written (still `running`) storyboard doc may not have yet. */
export function toRc3Storyboard(
  id: string,
  runId: string,
  directionId: string,
  data: Partial<Rc3Storyboard>
): Rc3Storyboard {
  return {
    status: 'running',
    directionDigest: '',
    model: null,
    providerProfile: null,
    imageSettings: null,
    storyboard: null,
    issues: [],
    checkErrors: [],
    storyboardDigest: null,
    autoStart: null,
    modelStoryboard: null,
    edited: false,
    edits: [],
    calls: [],
    error: null,
    jobId: id,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
    runId,
    directionId,
  };
}

/** Fill the fields a frame doc may not have yet (it is created `queued` with few fields). */
export function toRc3Frame(shotId: string, data: Partial<Rc3Frame>): Rc3Frame {
  return {
    order: 0,
    status: 'queued',
    missing: [],
    prompt: '',
    stylePrompt: '',
    aspectRatio: '',
    references: [],
    imageKey: null,
    imageUrl: null,
    drawnAt: null,
    imagePrompt: null,
    history: [],
    costUsd: null,
    latencyMs: null,
    approval: null,
    jobId: null,
    error: null,
    ...data,
    id: shotId,
    shotId,
  };
}

/** Newest first, same rule as runs and directions. */
export function sortRc3Storyboards(storyboards: Rc3Storyboard[]): Rc3Storyboard[] {
  const seconds = (s: Rc3Storyboard) => s.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...storyboards].sort((a, b) => seconds(b) - seconds(a));
}

export function subscribeToRc3Storyboards(
  projectId: string,
  runId: string,
  directionId: string,
  callback: (storyboards: Rc3Storyboard[]) => void
): Unsubscribe {
  return onSnapshot(getStoryboardsCollection(projectId, runId, directionId), (snapshot) => {
    callback(
      sortRc3Storyboards(
        snapshot.docs.map((docSnapshot) =>
          toRc3Storyboard(docSnapshot.id, runId, directionId, docSnapshot.data() as Partial<Rc3Storyboard>)
        )
      )
    );
  });
}

/** Frames of one storyboard in shot order (the doc field `order`). */
export function subscribeToRc3Frames(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  callback: (frames: Rc3Frame[]) => void
): Unsubscribe {
  return onSnapshot(
    query(getFramesCollection(projectId, runId, directionId, storyboardId), orderBy('order')),
    (snapshot) => {
      callback(
        snapshot.docs.map((docSnapshot) =>
          toRc3Frame(docSnapshot.id, docSnapshot.data() as Partial<Rc3Frame>)
        )
      );
    }
  );
}

/**
 * The text a frame image is drawn from: `start_state`, a blank line, `visual_instruction`.
 * Mirrors the backend `frame_prompt` (#997 D3); the two sides share a fixture.
 */
export function rc3FramePrompt(frame: Pick<Rc3StoryboardFrame, 'start_state' | 'visual_instruction'>): string {
  return `${frame.start_state}\n\n${frame.visual_instruction}`;
}

/**
 * True when the frame is drawn and its image came from the frame's current text (#997 D4):
 * the recorded `prompt` equals the prompt of the storyboard's frame for this shot. A frame
 * the storyboard no longer names, or a done frame with no `prompt`, is not current (fail closed).
 */
export function isRc3FrameImageCurrent(frame: Rc3Frame, storyboard: Rc3Storyboard): boolean {
  if (frame.status !== 'done') return false;
  const current = storyboard.storyboard?.frames.find((f) => f.shot_id === frame.shotId);
  return Boolean(current && frame.prompt && frame.prompt === rc3FramePrompt(current));
}

/** One image in a frame's draw list (#1019 S8): the current one or a history entry. */
export interface Rc3FrameDraw {
  imageKey: string;
  imageUrl: string;
  drawnAt: string | null;
  costUsd: number | null;
  current: boolean;
  entry: Rc3FrameHistoryEntry | null;
}

/**
 * The frame's images, current first, then history newest first by `drawnAt` (#1019 S8).
 * Entries without an `imageUrl` are left out; a restore reorders the array, `drawnAt` does not move.
 */
export function rc3FrameDraws(frame: Rc3Frame): Rc3FrameDraw[] {
  const draws: Rc3FrameDraw[] = [];
  if (frame.imageKey && frame.imageUrl) {
    draws.push({
      imageKey: frame.imageKey,
      imageUrl: frame.imageUrl,
      drawnAt: frame.drawnAt,
      costUsd: frame.costUsd,
      current: true,
      entry: null,
    });
  }
  const earlier = frame.history
    .filter((e) => Boolean(e.imageUrl))
    .map(
      (e): Rc3FrameDraw => ({
        imageKey: e.imageKey,
        imageUrl: e.imageUrl as string,
        drawnAt: e.drawnAt,
        costUsd: e.costUsd ?? null,
        current: false,
        entry: e,
      })
    )
    .sort((a, b) => (b.drawnAt ?? '').localeCompare(a.drawnAt ?? ''));
  return [...draws, ...earlier];
}

/**
 * True when a history entry was drawn from the shot's current text (#1019 S4): its `prompt`
 * equals the prompt of the storyboard's frame. An entry with no `prompt`, or a shot the
 * storyboard no longer names, is not restorable (fail closed). Mirrors the backend
 * `restore_frame`; the two sides share a fixture.
 */
export function isRc3FrameEntryRestorable(
  entry: Rc3FrameHistoryEntry,
  storyboard: Rc3Storyboard,
  shotId: string
): boolean {
  const current = storyboard.storyboard?.frames.find((f) => f.shot_id === shotId);
  return Boolean(current && entry.prompt && entry.prompt === rc3FramePrompt(current));
}

/**
 * True only while the frame is drawn, the approval names the image on the frame, and that
 * image was drawn from the frame's current text (#997 D3). A finished redraw writes a new
 * `imageKey`; until then (queued, drawing, failed) the old image is not the shot's current
 * result, so it stops counting. The approval's `storyboardDigest` is kept for the record
 * but not compared: another frame's edit must not clear this one.
 */
export function isRc3FrameApproved(frame: Rc3Frame, storyboard: Rc3Storyboard): boolean {
  return Boolean(
    frame.approval &&
      frame.imageKey &&
      frame.approval.imageKey === frame.imageKey &&
      isRc3FrameImageCurrent(frame, storyboard)
  );
}

/** The storyboard is approved when every shot it names has a frame doc and each one is approved. */
export function isRc3StoryboardApproved(storyboard: Rc3Storyboard, frames: Rc3Frame[]): boolean {
  const shotIds = (storyboard.storyboard?.frames ?? []).map((f) => f.shot_id);
  if (shotIds.length === 0) return false;
  return shotIds.every((shotId) => {
    const frame = frames.find((f) => f.shotId === shotId);
    return frame !== undefined && isRc3FrameApproved(frame, storyboard);
  });
}

/**
 * Record the PD's approval of one shot's frame (#982 R10). `merge: true` and the one
 * `approval` key, like the script and direction approvals: it must never rewrite the frame
 * it signs off. `imageKey` and `storyboardDigest` pin it to what the PD was shown.
 */
export async function markRc3FrameApproved(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  shotId: string,
  imageKey: string,
  storyboardDigest: string,
  approver: { id: string; name: string }
): Promise<void> {
  await setDoc(
    doc(
      db,
      'projects',
      projectId,
      'rc3Runs',
      runId,
      'directions',
      directionId,
      'storyboards',
      storyboardId,
      'frames',
      shotId
    ),
    {
      approval: {
        imageKey,
        storyboardDigest,
        approvedBy: approver,
        approvedAt: Timestamp.now(),
      },
    },
    { merge: true }
  );
}

// --- Video (#983): .../storyboards/{storyboardId}/videoPlans/{planId}[/clips/{shotId}] ---

function getVideoPlansCollection(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string
) {
  return collection(
    db,
    'projects',
    projectId,
    'rc3Runs',
    runId,
    'directions',
    directionId,
    'storyboards',
    storyboardId,
    'videoPlans'
  );
}

function getClipsCollection(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string
) {
  return collection(
    db,
    'projects',
    projectId,
    'rc3Runs',
    runId,
    'directions',
    directionId,
    'storyboards',
    storyboardId,
    'videoPlans',
    planId,
    'clips'
  );
}

/**
 * Save the PD's delivery tag for one plan job's spoken line (#1009 D6). `merge: true` and the one
 * `dialogueDelivery` key, so the plan is never rewritten; an empty tag removes the entry. The tag
 * is read when the next clip render starts, so it never makes an existing clip stale.
 */
export async function saveRc3DialogueDelivery(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  jobId: string,
  tag: string
): Promise<void> {
  const trimmed = tag.trim();
  await setDoc(
    doc(getVideoPlansCollection(projectId, runId, directionId, storyboardId), planId),
    { dialogueDelivery: { [jobId]: trimmed === '' ? deleteField() : trimmed } },
    { merge: true }
  );
}

/**
 * Audit P3.1: the PD's direction for one spoken line (`plan.lineDirection[lineId]`). An empty
 * direction removes the entry, so the line is voiced from its compiled delivery again.
 */
export async function saveRc3LineDirection(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  lineId: string,
  direction: Rc3LineDirection
): Promise<void> {
  const cleaned = Object.fromEntries(
    Object.entries(direction).map(([k, v]) => [k, typeof v === 'string' ? v.trim() : v]).filter(([, v]) => v)
  );
  await setDoc(
    doc(getVideoPlansCollection(projectId, runId, directionId, storyboardId), planId),
    { lineDirection: { [lineId]: Object.keys(cleaned).length === 0 ? deleteField() : cleaned } },
    { merge: true }
  );
}

/** Fill the fields a half-written (still `running`) plan doc may not have yet. */
export function toRc3VideoPlan(
  id: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  data: Partial<Rc3VideoPlan>
): Rc3VideoPlan {
  return {
    status: 'running',
    model: null,
    budgetUsd: 0,
    aspectRatio: '',
    frameAspectRatio: null,
    storyboardDigest: null,
    framePrompts: null,
    directionDigest: null,
    plan: null,
    brief: null,
    planChecks: [],
    waived: [],
    totalSec: null,
    targetSec: null,
    generation: null,
    promptRevision: 0,
    autoStart: null,
    issues: [],
    calls: [],
    error: null,
    jobId: id,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
    runId,
    directionId,
    storyboardId,
  };
}

/** Fill the fields a clip doc may not have yet (it is created `queued` with few fields). */
export function toRc3Clip(shotId: string, data: Partial<Rc3Clip>): Rc3Clip {
  return {
    order: 0,
    jobKey: '',
    status: 'queued',
    providerPrompt: '',
    durationSec: null,
    aspectRatio: '',
    model: null,
    generateAudio: false,
    startImage: null,
    references: [],
    skipped: [],
    frameImageKey: null,
    storyboardDigest: null,
    seedanceTaskId: null,
    submitKey: null,
    videoKey: null,
    videoUrl: null,
    drawnAt: null,
    history: [],
    jobId: null,
    costUsd: null,
    totalTokens: null,
    latencyMs: null,
    error: null,
    ...data,
    sentPrompt: data.sentPrompt ?? data.providerPrompt ?? '',
    imageRoster: data.imageRoster ?? [],
    unboundTags: data.unboundTags ?? [],
    id: shotId,
    shotId,
  };
}

/** The draw a final cut uses for one shot, with the line data that belongs to that draw. */
export interface Rc3ChosenDraw {
  videoKey: string;
  videoUrl: string | null;
  /** True when this is the clip's current draw, false when it is an older one from history. */
  isCurrent: boolean;
  lipsyncStatus: Rc3LipsyncStatus | null;
  dialogueTiming: Rc3DialogueTiming[] | null;
  /** Owner decision R3: the voice this draw was spoken with; `null` on older history entries. */
  lipsyncVoice: Rc3ClipVoice | null;
}

/**
 * The draw the final cut uses (#1017 D3): `chosenVideoKey` when it names the current draw or an
 * entry in `history` that kept a file, otherwise the current draw. An unknown key (a draw that
 * is gone, a key from another clip) falls back to the current draw. `null` when the clip has no
 * video at all. Older history entries without line data give `null` for both, so the caller
 * falls back to the clip's joined caption.
 */
export function rc3ChosenDraw(clip: Rc3Clip): Rc3ChosenDraw | null {
  const chosen = clip.chosenVideoKey;
  if (chosen && chosen !== clip.videoKey) {
    const entry = (clip.history ?? []).find((h) => h.videoKey === chosen);
    if (entry && entry.videoKey) {
      return {
        videoKey: entry.videoKey,
        videoUrl: entry.videoUrl ?? null,
        isCurrent: false,
        lipsyncStatus: entry.lipsyncStatus ?? null,
        dialogueTiming: entry.dialogueTiming ?? null,
        lipsyncVoice: entry.lipsyncVoice ?? null,
      };
    }
  }
  if (!clip.videoKey) return null;
  return {
    videoKey: clip.videoKey,
    videoUrl: clip.videoUrl,
    isCurrent: true,
    lipsyncStatus: clip.lipsyncStatus ?? null,
    dialogueTiming: clip.dialogueTiming ?? null,
    lipsyncVoice: clip.lipsyncVoice ?? null,
  };
}

/**
 * Record which draw the final cut uses for one shot (#1017 R3). `merge: true` and the one
 * `chosenVideoKey` key, like the frame approval: it must never rewrite the clip. `null` returns
 * the shot to its current draw. A running redraw writes `null` itself and wins the race (D4).
 */
export async function markRc3ClipDraw(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  shotId: string,
  videoKey: string | null
): Promise<void> {
  await setDoc(
    doc(
      db,
      'projects',
      projectId,
      'rc3Runs',
      runId,
      'directions',
      directionId,
      'storyboards',
      storyboardId,
      'videoPlans',
      planId,
      'clips',
      shotId
    ),
    { chosenVideoKey: videoKey },
    { merge: true }
  );
}

/** Newest first, same rule as runs, directions and storyboards. */
export function sortRc3VideoPlans(plans: Rc3VideoPlan[]): Rc3VideoPlan[] {
  const seconds = (p: Rc3VideoPlan) => p.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...plans].sort((a, b) => seconds(b) - seconds(a));
}

export function subscribeToRc3VideoPlans(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  callback: (plans: Rc3VideoPlan[]) => void
): Unsubscribe {
  return onSnapshot(
    getVideoPlansCollection(projectId, runId, directionId, storyboardId),
    (snapshot) => {
      callback(
        sortRc3VideoPlans(
          snapshot.docs.map((docSnapshot) =>
            toRc3VideoPlan(
              docSnapshot.id,
              runId,
              directionId,
              storyboardId,
              docSnapshot.data() as Partial<Rc3VideoPlan>
            )
          )
        )
      );
    }
  );
}

/** Clips of one plan in shot order (the doc field `order`). */
export function subscribeToRc3Clips(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  callback: (clips: Rc3Clip[]) => void
): Unsubscribe {
  return onSnapshot(
    query(getClipsCollection(projectId, runId, directionId, storyboardId, planId), orderBy('order')),
    (snapshot) => {
      callback(
        snapshot.docs.map((docSnapshot) =>
          toRc3Clip(docSnapshot.id, docSnapshot.data() as Partial<Rc3Clip>)
        )
      );
    }
  );
}

/** Fill the fields a cut doc may not have yet (it is created `pending` with few fields). */
export function toRc3Cut(id: string, data: Partial<Rc3Cut>): Rc3Cut {
  return {
    status: 'pending',
    progress: 0,
    clipCount: 0,
    videoKey: null,
    videoUrl: null,
    downloadFileName: null,
    durationSec: null,
    leftOut: [],
    latencyMs: null,
    renderSec: null,
    error: null,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
  };
}

/** Newest first. A cut whose server time is not in yet is the one just submitted, so it leads. */
export function sortRc3Cuts(cuts: Rc3Cut[]): Rc3Cut[] {
  const seconds = (c: Rc3Cut) => c.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...cuts].sort((a, b) => seconds(b) - seconds(a));
}

/** The cuts of one plan (#1017 D18). Status, progress and the file all arrive here. */
export function subscribeToRc3Cuts(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  callback: (cuts: Rc3Cut[]) => void
): Unsubscribe {
  return onSnapshot(
    collection(
      db,
      'projects',
      projectId,
      'rc3Runs',
      runId,
      'directions',
      directionId,
      'storyboards',
      storyboardId,
      'videoPlans',
      planId,
      'cuts'
    ),
    (snapshot) => {
      callback(
        sortRc3Cuts(
          snapshot.docs.map((docSnapshot) =>
            toRc3Cut(docSnapshot.id, docSnapshot.data() as Partial<Rc3Cut>)
          )
        )
      );
    }
  );
}

/**
 * Whether the plan still fits the storyboard (#1026 S2, S3); shown, never rebuilt on its own (D9).
 * A plan with `framePrompts` is current while its keys are exactly the storyboard's shot IDs:
 * frame text differences do not stale it (see `rc3FrameTextChanged`). A plan without them
 * keeps the digest rule. Mirrors the backend's `plan_is_current`.
 */
export function isRc3VideoPlanCurrent(plan: Rc3VideoPlan, storyboard: Rc3Storyboard): boolean {
  if (plan.framePrompts) {
    const shots = (storyboard.storyboard?.frames ?? []).map((f) => f.shot_id);
    const pinned = Object.keys(plan.framePrompts);
    return pinned.length === new Set(shots).size && shots.every((id) => id in plan.framePrompts!);
  }
  return Boolean(
    plan.storyboardDigest &&
      storyboard.storyboardDigest &&
      plan.storyboardDigest === storyboard.storyboardDigest
  );
}

/**
 * Shot IDs whose current frame text differs from what the plan pinned (#1026 S4), in storyboard
 * order. A shot missing from the pins counts as changed. Empty for a plan without `framePrompts`.
 * Mirrors the backend's `frame_text_changed`.
 */
export function rc3FrameTextChanged(plan: Rc3VideoPlan, storyboard: Rc3Storyboard): string[] {
  const pinned = plan.framePrompts;
  if (!pinned) return [];
  return (storyboard.storyboard?.frames ?? [])
    .filter((f) => pinned[f.shot_id] !== rc3FramePrompt(f))
    .map((f) => f.shot_id);
}

/**
 * The `provider_prompt` the plan holds for a shot now (#998 D3), or null. The shot's job is the
 * plan job whose first shot is `shotId`; its prompt is the `generation` job with the same id.
 * Mirrors the backend's `current_prompt`.
 */
export function rc3CurrentPrompt(plan: Rc3VideoPlan, shotId: string): string | null {
  const planJob = plan.plan?.jobs.find((j) => j.shot_ids[0] === shotId);
  if (!planJob) return null;
  const job = plan.generation?.jobs.find((j) => j.job_id === planJob.job_id);
  return job?.provider_prompt ?? null;
}

/**
 * The clip was sent with the shot's current prompt (#998 D3). Fails closed: a clip with no
 * recorded `providerPrompt` is not current.
 */
export function isRc3ClipPromptCurrent(clip: Rc3Clip, plan: Rc3VideoPlan): boolean {
  return Boolean(clip.providerPrompt && clip.providerPrompt === rc3CurrentPrompt(plan, clip.shotId));
}

/**
 * A clip counts only while its pinned frame image and prompt are still the current ones
 * (D9, #998 D3, #1026 S6): a redraw or a prompt edit makes it stale. The clip's recorded
 * `storyboardDigest` is not compared, so an edit to another shot's frame leaves it current.
 * Mirrors the backend's `clip_is_current`.
 */
export function isRc3ClipCurrent(
  clip: Rc3Clip,
  frame: Rc3Frame,
  storyboard: Rc3Storyboard,
  plan: Rc3VideoPlan
): boolean {
  return Boolean(
    isRc3FrameApproved(frame, storyboard) &&
      clip.frameImageKey === frame.imageKey &&
      isRc3ClipPromptCurrent(clip, plan)
  );
}
