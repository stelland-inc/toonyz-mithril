import {
  collection,
  deleteField,
  doc,
  getDoc,
  getDocs,
  limit,
  onSnapshot,
  orderBy,
  query,
  setDoc,
  Timestamp,
  type Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { isRc3ItemRef } from '@/lib/rc3/refs';
import { rc3SceneTextCurrent, type Rc3SceneTextEntry, type Rc3SceneTexts } from '@/lib/rc3/sceneText';
import { rc3ClipVoicesCurrent } from '@/lib/rc3/voices';
import type {
  BackgroundDocument,
  Rc3AssetSource,
  PropDocument,
  Rc3Clip,
  Rc3ClipVoice,
  Rc3Cut,
  Rc3MusicTrack,
  Rc3PlanMusic,
  Rc3TimelineEdit,
  Rc3DialogueTiming,
  Rc3Direction,
  Rc3FinalApprovalHead,
  Rc3Frame,
  Rc3FrameMovement,
  Rc3LineDirection,
  Rc3FrameHistoryEntry,
  Rc3LipsyncStatus,
  Rc3Run,
  Rc3SemanticReview,
  Rc3Shot,
  Rc3Storyboard,
  Rc3StoryboardFrame,
  Rc3VideoPlan,
  Rc3VideoPlanJob,
} from './types';
import { singleClipVoice } from './types';
import { listenToList, type ListCallback } from './liveList';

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
  callback: ListCallback<Rc3Run>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    getRunsCollection(projectId),
    (snapshot, answered) => {
      callback(
        sortRc3Runs(
          snapshot.docs.map((docSnapshot) => toRc3Run(docSnapshot.id, docSnapshot.data() as Partial<Rc3Run>))
        ),
        answered
      );
    },
    onError
  );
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

// --- Meaning reviews (#1059): projects/{projectId}/rc3Runs/{runId}/semanticReviews/{id} ---

/** Fill the fields a document may not have yet. */
export function toRc3SemanticReview(id: string, data: Partial<Rc3SemanticReview>): Rc3SemanticReview {
  return {
    status: 'running',
    scriptDigest: '',
    trigger: 'auto',
    requestedBy: '',
    provider: null,
    model: null,
    promptVersion: null,
    replyStatus: null,
    findings: [],
    unverifiedItems: [],
    issues: [],
    error: null,
    refusalCode: null,
    createdAt: null,
    finishedAt: null,
    ...data,
    id,
  };
}

/** Every review of a run, in no order. `onError`: the page may not read them (it must not say "never reviewed"). */
export function subscribeToRc3SemanticReviews(
  projectId: string,
  runId: string,
  callback: (reviews: Rc3SemanticReview[]) => void,
  onError: (error: Error) => void
): Unsubscribe {
  return onSnapshot(
    collection(db, 'projects', projectId, 'rc3Runs', runId, 'semanticReviews'),
    (snapshot) => {
      callback(snapshot.docs.map((d) => toRc3SemanticReview(d.id, d.data() as Partial<Rc3SemanticReview>)));
    },
    onError
  );
}

// --- Direction (#981): projects/{projectId}/rc3Runs/{runId}/directions/{directionId} ---

function getDirectionsCollection(projectId: string, runId: string) {
  return collection(db, 'projects', projectId, 'rc3Runs', runId, 'directions');
}

/** Whether any direction of the project has a storyboard; a video plan or final cut can only lie under one (#1186 D20). */
export async function hasRc3Storyboard(projectId: string): Promise<boolean> {
  for (const run of (await getDocs(getRunsCollection(projectId))).docs) {
    for (const direction of (await getDocs(getDirectionsCollection(projectId, run.id))).docs) {
      const first = await getDocs(query(getStoryboardsCollection(projectId, run.id, direction.id), limit(1)));
      if (!first.empty) return true;
    }
  }
  return false;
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
  callback: ListCallback<Rc3Direction>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    getDirectionsCollection(projectId, runId),
    (snapshot, answered) => {
      callback(
        sortRc3Directions(
          snapshot.docs.map((docSnapshot) =>
            toRc3Direction(docSnapshot.id, runId, docSnapshot.data() as Partial<Rc3Direction>)
          )
        ),
        answered
      );
    },
    onError
  );
}

/**
 * A direction is current while it still fits the run's script (#995 D5, #1027 S2). Mirrors the
 * backend `direction_is_current`.
 *
 * A direction with `shotBeats` is always current: a #995 beat edit never adds, removes or moves a
 * beat, so it cannot invalidate the direction; each shot's own note is `rc3BeatsChanged`. A
 * direction without it (made before #1027) keeps the digest rule: current while its pinned digest
 * equals the run's script digest, failing open when either digest is missing.
 */
export function isRc3DirectionCurrent(direction: Rc3Direction, run: Rc3Run): boolean {
  if (direction.shotBeats && typeof direction.shotBeats === 'object') return true;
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
      // An entry that is not an angle is skipped, as the backend does.
      const medium = (background.angles ?? []).find((a) => a?.angle === 'medium');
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
  'id' | 'description' | 'sheetDrawnAt' | 'category' | 'name' | 'designSheetImageRef' | 'rc3Aliases'
>;
export type Rc3SheetBackgroundLike = Pick<
  BackgroundDocument,
  'id' | 'description' | 'angles' | 'matchedLocationId' | 'rc3Aliases'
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
 * image on any angle. `name` is never used to link a background. A sheet also counts for every earlier
 * ID it was linked to (`rc3Aliases`, as the backend `_keys`): without them the page went on offering a
 * direction that the server, reading the linked sheet, refuses (S3-007 review F1).
 */
function sheetKeys(own: unknown, aliases: unknown): string[] {
  return [own, ...(Array.isArray(aliases) ? aliases : [])].map(trimmed).filter((key) => key !== '');
}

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
        sheetKeys(b.matchedLocationId, b.rc3Aliases).includes(wanted) &&
        (b.angles ?? []).some((a) => trimmed(a?.imageRef) !== '')
    );
  }
  const category = kind === 'character' ? 'character' : 'object';
  return props.some(
    (p) =>
      p.category === category &&
      !(kind === 'character' && isRc3ItemRef(p.name)) &&
      sheetKeys(p.name, p.rc3Aliases).includes(wanted) &&
      trimmed(p.designSheetImageRef) !== ''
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
          !isRc3ItemRef(ref) &&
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

const RC4_STAGING_SCHEMA = 'rc4.staging_versions.v1';

/**
 * Stage 2F: whether the approval is of the Staging the direction has now; true without a record of it (the backend keeps one
 * only once `rc4_staging_versions_enabled` was on). Mirrors the backend's `approval_stands` with the switch on; the two sides
 * share a fixture (`rc4_staging_approval_cases.json`).
 */
function rc3StagingApproved(direction: Rc3Direction): boolean {
  const { approval, stagingRecord: record } = direction;
  if (!approval || record?.schema !== RC4_STAGING_SCHEMA) return true;
  if (approval.stagingDigest != null) return approval.stagingDigest === record.digest;
  if (!record.changedAt) return true;
  // An approval that names no Staging stands when nothing changed since; a time that cannot be read is taken as earlier.
  const approved = approval.approvedAt?.toMillis?.() ?? NaN;
  return approved >= Date.parse(record.changedAt);
}

/** Stage 4A: whether nothing was decided about the positions since the approval. Mirrors `rc4_position_review.approval_stands`. */
function rc4PositionsApproved(direction: Rc3Direction): boolean {
  const kept = direction.positionReview;
  const decided = kept?.schema === 'rc4.position_review.v1' ? (kept.digest ?? null) : null;
  return (direction.approval?.positionsDigest ?? null) === decided;
}

/**
 * True only while the approval still matches the direction the page shows: its text, since Slice 3 the camera
 * sides the owner chose (a side chosen or changed after the approval needs approving again), since stage 2F who
 * stands where, and since stage 4A what was decided about it.
 */
export function isRc3DirectionApproved(direction: Rc3Direction): boolean {
  return Boolean(
    direction.approval &&
      direction.directionDigest &&
      direction.approval.directionDigest === direction.directionDigest &&
      (direction.approval.viewpointsDigest ?? null) === (direction.viewpointsDigest ?? null) &&
      rc3StagingApproved(direction) &&
      rc4PositionsApproved(direction)
  );
}

/** True when the PD approved an earlier version of the direction, before an edit (#996 O5). */
export function isRc3DirectionApprovedEarlier(direction: Rc3Direction): boolean {
  return Boolean(direction.approval) && !isRc3DirectionApproved(direction);
}

/**
 * A storyboard is current while it still fits the direction (#996 D7, #1027 S4). Mirrors the
 * backend `storyboard_is_current`.
 *
 * With `shotDirections` it is current while its keys are exactly the direction's shot IDs: a #996
 * edit cannot add, remove or reorder shots, so an edit leaves it current and
 * `rc3DirectionChangedShots` notes the touched frame. Without it (made before #1027) it pins the
 * direction's digest. Both rules fail open when what they compare is missing.
 */
export function isRc3StoryboardCurrent(storyboard: Rc3Storyboard, direction: Rc3Direction): boolean {
  const pinnedShots = storyboard.shotDirections;
  if (pinnedShots && typeof pinnedShots === 'object') {
    const shots = direction.direction?.shots;
    if (!shots || shots.length === 0) return true;
    const ids = new Set(shots.map((s) => s.shot_id));
    const keys = Object.keys(pinnedShots);
    return keys.length === ids.size && keys.every((k) => ids.has(k));
  }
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
  reason?: string,
  stagingDigest?: string
): Promise<void> {
  // Audit P0.3: through the server, like the script approval.
  await postApproval('/api/rc3-approvals/direction', {
    projectId,
    runId,
    directionId,
    directionDigest,
    approverName: approver.name,
    ...(reason ? { reason } : {}),
    // Stage 2F: the positions the page showed; the server refuses when they changed since.
    ...(stagingDigest ? { stagingDigest } : {}),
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
  callback: ListCallback<Rc3Storyboard>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    getStoryboardsCollection(projectId, runId, directionId),
    (snapshot, answered) => {
      callback(
        sortRc3Storyboards(
          snapshot.docs.map((docSnapshot) =>
            toRc3Storyboard(docSnapshot.id, runId, directionId, docSnapshot.data() as Partial<Rc3Storyboard>)
          )
        ),
        answered
      );
    },
    onError
  );
}

/** Frames of one storyboard in shot order (the doc field `order`). */
export function subscribeToRc3Frames(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  callback: ListCallback<Rc3Frame>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    query(getFramesCollection(projectId, runId, directionId, storyboardId), orderBy('order')),
    (snapshot, answered) => {
      callback(
        snapshot.docs.map((docSnapshot) =>
          toRc3Frame(docSnapshot.id, docSnapshot.data() as Partial<Rc3Frame>)
        ),
        answered
      );
    },
    onError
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
 * True when the frame is drawn and its image came from the frame's current text (#997 D4, #1027 S11):
 * the recorded `prompt` equals the prompt of the storyboard's frame for this shot. A frame
 * the storyboard no longer names, or a done frame with no `prompt`, is not current (fail closed).
 */
/**
 * The references a frame or clip is compared on for #1027 currency (mirror of `rc3_video.input_references`). Merge of
 * integration/rc4-redesign with sandbox: `references` records what was sent, which the RC4 parts change; the handlers
 * also record `inputReferences`, as #1027 builds them from the live sheets. Absent or `null`: not compared. A doc
 * drawn before the merge has none: an integration/rc4-redesign frame's `references` hold what it sent (identity
 * crops, state sheets, rooms), never the plain sheet pairs, so comparing them would mark every approved one stale.
 */
function inputReferences(doc: { references?: unknown; inputReferences?: unknown }): unknown {
  return 'inputReferences' in doc ? doc.inputReferences : null;
}

export function isRc3FrameImageCurrent(
  frame: Rc3Frame,
  storyboard: Rc3Storyboard,
  assetSources?: Record<string, Rc3AssetSource>,
  sceneTexts?: Record<string, Rc3SceneTexts>
): boolean {
  if (frame.status !== 'done') return false;
  const current = storyboard.storyboard?.frames.find((f) => f.shot_id === frame.shotId);
  if (!(current && frame.prompt && frame.prompt === rc3FramePrompt(current))) return false;
  // #1037 D9: with the shots' texts now, the text the frame was drawn with must equal its shot's.
  if (sceneTexts && !rc3SceneTextCurrent(frame.sceneText, sceneTexts[frame.shotId])) return false;
  // #1027 S11: with the live sheets, the images the frame was drawn from must be the ones it
  // would use now. Without sources, or without a recorded list, nothing more is compared.
  const drawnFrom = inputReferences(frame);
  if (assetSources && Array.isArray(drawnFrom)) {
    return sameReferences(drawnFrom, rc3FrameReferences(current.asset_ids, assetSources));
  }
  return true;
}

/** One image in a frame's draw list (#1019 S8): the current one or a history entry. */
export interface Rc3FrameDraw {
  imageKey: string;
  imageUrl: string;
  drawnAt: string | null;
  costUsd: number | null;
  imageModel?: string | null;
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
      imageModel: frame.imageModel,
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
        imageModel: e.imageModel,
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
export function isRc3FrameApproved(
  frame: Rc3Frame,
  storyboard: Rc3Storyboard,
  assetSources?: Record<string, Rc3AssetSource>,
  sceneTexts?: Record<string, Rc3SceneTexts>
): boolean {
  return Boolean(
    frame.approval &&
      frame.imageKey &&
      frame.approval.imageKey === frame.imageKey &&
      isRc3FrameImageCurrent(frame, storyboard, assetSources, sceneTexts)
  );
}

/** The storyboard is approved when every shot it names has a frame doc and each one is approved. */
export function isRc3StoryboardApproved(
  storyboard: Rc3Storyboard,
  frames: Rc3Frame[],
  assetSources?: Record<string, Rc3AssetSource>,
  sceneTexts?: Record<string, Rc3SceneTexts>
): boolean {
  const shotIds = (storyboard.storyboard?.frames ?? []).map((f) => f.shot_id);
  if (shotIds.length === 0) return false;
  return shotIds.every((shotId) => {
    const frame = frames.find((f) => f.shotId === shotId);
    return frame !== undefined && isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts);
  });
}

const STAGING_VERSIONS = 'rc4.staging_versions.v1';

/**
 * Stage 2F: the picture was drawn from other positions than its shot has now. What is not known is not called so. Mirrors the
 * backend `rc4_staging_versions.frame_stale`.
 */
export function rc3FramePositionsChanged(frame: Rc3Frame, record: Rc3Direction['stagingRecord']): boolean {
  if (!record || record.schema !== STAGING_VERSIONS) return false;
  const was = frame.stagingShot;
  if (was?.schema === STAGING_VERSIONS && was.imageKey && was.imageKey === frame.imageKey) {
    return was.digest !== (record.shots?.[frame.shotId] ?? 'not_staged');
  }
  const changed = record.changed?.[frame.shotId];
  if (!changed) return false;
  const [made, at] = [Date.parse(frame.drawnAt ?? ''), Date.parse(changed)];
  return Number.isNaN(made) || Number.isNaN(at) || made < at;
}

/**
 * Stage 6: the shots whose picture a clip may not open on yet. Not approved as it is now, drawn from other positions than
 * are approved now, or the last try to draw it as approved in Step 4 was stopped. Mirrors the backend `rc4_approved_clip.ready`.
 */
export function rc3PicturesNotReady(
  storyboard: Rc3Storyboard,
  frames: Rc3Frame[],
  stagingRecord: Rc3Direction['stagingRecord'],
  assetSources?: Record<string, Rc3AssetSource>,
  sceneTexts?: Record<string, Rc3SceneTexts>
): Set<string> {
  const ready = (frame: Rc3Frame | undefined): boolean => {
    if (!frame || !isRc3FrameApproved(frame, storyboard, assetSources, sceneTexts)) return false;
    if (rc3FramePositionsChanged(frame, stagingRecord)) return false;
    const mark = frame.approvedPicture;
    return !mark || mark.status === 'not_used' || (mark.status === 'as_approved' && mark.imageKey === frame.imageKey);
  };
  const shotIds = (storyboard.storyboard?.frames ?? []).map((f) => f.shot_id);
  return new Set(shotIds.filter((id) => !ready(frames.find((f) => f.shotId === id))));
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

/**
 * Save the PD's music settings for a plan (#1044 D7). `merge: true` and the one `music` key, only
 * the fields given: switch, picked track or mutes change alone and the plan is never rewritten.
 * Free: no job, and it never makes a clip stale.
 */
export async function setRc3PlanMusic(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  music: Partial<Rc3PlanMusic>
): Promise<void> {
  await setDoc(
    doc(getVideoPlansCollection(projectId, runId, directionId, storyboardId), planId),
    { music },
    { merge: true }
  );
}

/**
 * Save the PD's Step 7 timeline on a plan. Only the `timelineEdit` field is written, and it is replaced whole
 * (`mergeFields`), so a dropped entry never lingers; the rest of the plan is never rewritten. Free: no job, and it never
 * makes a clip stale.
 */
export async function saveRc3TimelineEdit(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  edit: Rc3TimelineEdit
): Promise<void> {
  // Handoff P1 (persistence): the backend writes it. The Firestore rules let a page change only a few named fields of a
  // video plan, and `timelineEdit` is not one of them, so a page write was refused and the edit was lost on reload.
  const response = await fetch('/api/rc3-cut/orchestrator/timeline', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ projectId, runId, directionId, storyboardId, planId, timelineEdit: edit }),
    // A save started as the page closes still reaches the server.
    keepalive: true,
  });
  if (!response.ok) {
    const data = (await response.json().catch(() => ({}))) as { error?: string };
    throw new Error(data.error || 'The timeline could not be saved.');
  }
}

/** Step 6: the cost limit of a plan that exists (saved by the backend, as above). Free: nothing is made. */
export async function saveRc3PlanBudget(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  budgetUsd: number
): Promise<void> {
  const response = await fetch('/api/rc3-video-request/orchestrator/budget', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ projectId, runId, directionId, storyboardId, planId, budgetUsd }),
  });
  if (!response.ok) {
    const data = (await response.json().catch(() => ({}))) as { error?: string };
    throw new Error(data.error || 'The cost limit could not be saved.');
  }
}

/** Handoff open item: whether the export burns captions in, kept on the video plan (saved by the backend, as above). */
export async function saveRc3Captions(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  captionsEnabled: boolean
): Promise<void> {
  const response = await fetch('/api/rc3-cut/orchestrator/timeline', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ projectId, runId, directionId, storyboardId, planId, captionsEnabled }),
  });
  if (!response.ok) {
    const data = (await response.json().catch(() => ({}))) as { error?: string };
    throw new Error(data.error || 'The caption choice could not be saved.');
  }
}

/**
 * Save the PD's on-screen text list for a run (#1037 D4). `merge: true` and the one `sceneText`
 * key: it never rewrites the script or the approval, and the direction is not made stale by it.
 */
export async function saveRc3SceneText(
  projectId: string,
  runId: string,
  entries: Rc3SceneTextEntry[]
): Promise<void> {
  await setDoc(doc(db, 'projects', projectId, 'rc3Runs', runId), { sceneText: entries }, { merge: true });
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
    dialogueFit: null,
    dialogueTooLong: null,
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
    lipsyncSpeedup: data.lipsyncSpeedup ?? null,
    lipsyncVoice: data.lipsyncVoice ?? null,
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
    lipsyncVoice: singleClipVoice(clip.lipsyncVoice),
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

/**
 * CC-13 (owner 2026-12-16): the person listened to the clip's current render (`videoKey`), which keeps the voice made
 * with the video, and found the voice right. The server checks the person may decide and records who and when; it
 * refuses a clip that changed since (`clip_changed`) or does not need a listen.
 */
export async function markRc3ClipVoiceChecked(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  shotId: string,
  videoKey: string,
  approver: { id: string; name: string }
): Promise<void> {
  await postApproval('/api/rc3-approvals/clip-voice-check', {
    projectId,
    runId,
    directionId,
    storyboardId,
    planId,
    shotId,
    videoKey,
    approverName: approver.name,
  });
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
  callback: ListCallback<Rc3VideoPlan>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    getVideoPlansCollection(projectId, runId, directionId, storyboardId),
    (snapshot, answered) => {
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
        ),
        answered
      );
    },
    onError
  );
}

/** Clips of one plan in shot order (the doc field `order`). */
export function subscribeToRc3Clips(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  callback: ListCallback<Rc3Clip>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    query(getClipsCollection(projectId, runId, directionId, storyboardId, planId), orderBy('order')),
    (snapshot, answered) => {
      callback(
        snapshot.docs.map((docSnapshot) => toRc3Clip(docSnapshot.id, docSnapshot.data() as Partial<Rc3Clip>)),
        answered
      );
    },
    onError
  );
}

/** Fill the fields a track doc may not have yet (it is created `pending` with few fields). */
export function toRc3MusicTrack(id: string, data: Partial<Rc3MusicTrack>): Rc3MusicTrack {
  return {
    status: 'pending',
    jobId: id,
    prompt: null,
    mood: null,
    model: null,
    lengthSec: null,
    requestedSec: null,
    audioKey: null,
    audioUrl: null,
    costUsd: null,
    error: null,
    createdBy: '',
    createdAt: null,
    ...data,
    id,
  };
}

/** Newest first; a track whose server time is not in yet is the one just asked for, so it leads. */
export function sortRc3MusicTracks(tracks: Rc3MusicTrack[]): Rc3MusicTrack[] {
  const seconds = (t: Rc3MusicTrack) => t.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return [...tracks].sort((a, b) => seconds(b) - seconds(a));
}

/** The music tracks of one plan (#1044 D6): status, length and the audio arrive here. */
export function subscribeToRc3MusicTracks(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  callback: (tracks: Rc3MusicTrack[]) => void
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
      'musicTracks'
    ),
    (snapshot) => {
      callback(
        sortRc3MusicTracks(
          snapshot.docs.map((docSnapshot) =>
            toRc3MusicTrack(docSnapshot.id, docSnapshot.data() as Partial<Rc3MusicTrack>)
          )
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
    .filter((f) => pinned[f.shot_id] !== [rc3FramePrompt(f), ...rc3MovementText(storyboard.frameMovement?.[f.shot_id])].join('\n\n'))
    .map((f) => f.shot_id);
}

/** A person's words for what happens during a shot, as one text (none: empty). Mirrors the backend's `_moves_text`. */
function rc3MovementText(edits: Rc3FrameMovement | undefined): string[] {
  const said = [edits?.acting?.now, edits?.exit_state?.now, edits?.camera_movement?.now].filter((x) => x !== undefined);
  return said.length > 0 ? [said.flat().join('\n')] : [];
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
 * False when the clip opened on the last frame of the clip before it and that clip was made again since, so the two no
 * longer meet. Nothing recorded, or that clip is gone: nothing to compare. Mirrors the backend's `chain_current`.
 */
export function isRc3ChainCurrent(clip: Rc3Clip, clips: Rc3Clip[]): boolean {
  if (clip.frameMode !== 'chain' || !clip.chainedFromFrameKey) return true;
  const now = clips.find((c) => c.shotId === clip.chainedFrom)?.lastFrameKey;
  return !now || now === clip.chainedFromFrameKey;
}

/**
 * A clip counts only while its pinned frame image and prompt are still the current ones
 * (D9, #998 D3, #1026 S6): a redraw or a prompt edit makes it stale. With `live` (#1027 S12) the
 * sheets it rendered with and, when the clip recorded `spokenLine`, the line it said must also
 * still be the ones the shot would use now. The clip's recorded
 * `storyboardDigest` is not compared, so an edit to another shot's frame leaves it current.
 * Mirrors the backend's `clip_is_current`.
 */
export function isRc3ClipCurrent(
  clip: Rc3Clip,
  frame: Rc3Frame,
  storyboard: Rc3Storyboard,
  plan: Rc3VideoPlan,
  live?: Rc3ClipLiveInputs
): boolean {
  if (
    !(
      isRc3FrameApproved(frame, storyboard, live?.assetSources, live?.sceneTexts) &&
      clip.frameImageKey === frame.imageKey &&
      isRc3ClipPromptCurrent(clip, plan)
    )
  ) {
    return false;
  }
  if (!live) return true;
  if (live.clips && !isRc3ChainCurrent(clip, live.clips)) return false;
  // #1037 D9: the text the clip rendered with must equal its shot's text now.
  if (live.sceneTexts && !rc3SceneTextCurrent(clip.sceneText, live.sceneTexts[clip.shotId])) return false;
  const planJob = plan.plan?.jobs.find((j) => j.shot_ids[0] === clip.shotId);
  if (!planJob) return false;
  // #1027 S12, each only when its inputs are passed and the clip recorded the field.
  const renderedFrom = inputReferences(clip);
  if (live.assetSources && Array.isArray(renderedFrom)) {
    if (!sameReferences(renderedFrom, rc3ClipReferences(planJob.reference_ids, live.assetSources))) {
      return false;
    }
  }
  if (live.direction && live.script && clip.spokenLine !== undefined) {
    if (clip.spokenLine !== rc3SpokenLine(planJob, live.direction, live.script)) return false;
  }
  if (live.voices && !rc3ClipVoicesCurrent(clip, live.voices, live.picks)) return false;
  return true;
}

// --- #1027: per-shot pins, notes, live sheets. Mirrors of the backend core, one shared fixture ---
// (`mithril-backend/tests/fixtures/rc3_shot_currency_cases.json`).

/** Stable JSON text for a pin: sorted keys, no spaces, non-ASCII kept. The backend `canonical`. */
function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record)
      .sort()
      .filter((k) => record[k] !== undefined)
      .map((k) => `${JSON.stringify(k)}:${canonicalJson(record[k])}`)
      .join(',')}}`;
  }
  return JSON.stringify(value ?? null);
}

function scriptBeats(script: Record<string, unknown> | null | undefined): Record<string, unknown>[] {
  const scenes = asRecord(script)?.scenes;
  if (!Array.isArray(scenes)) return [];
  const beats: Record<string, unknown>[] = [];
  for (const scene of scenes) {
    const list = asRecord(scene)?.beats;
    if (!Array.isArray(list)) continue;
    for (const beat of list) {
      const record = asRecord(beat);
      if (record) beats.push(record);
    }
  }
  return beats;
}

/**
 * The beat text one shot reads (#1027 S1): its `primary_beat_ids` in order, one line per beat,
 * `beat_id`, speaker refs and text tab separated. A beat the script no longer holds reads as empty
 * text. Mirrors the backend `beats_text`.
 */
export function rc3BeatsText(
  script: Record<string, unknown> | null | undefined,
  shot: Pick<Rc3Shot, 'primary_beat_ids'>
): string {
  const byId = new Map(scriptBeats(script).map((b) => [b.beat_id, b]));
  return (shot.primary_beat_ids ?? [])
    .map((beatId) => {
      const beat = byId.get(beatId);
      const refs = Array.isArray(beat?.actor_refs) ? (beat?.actor_refs as unknown[]).join(',') : '';
      const text = typeof beat?.text === 'string' ? beat.text : '';
      return `${beatId}\t${refs}\t${text}`;
    })
    .join('\n');
}

/** Every shot's beat text: what a new direction pins as `shotBeats`. */
export function rc3ShotBeats(
  direction: { shots: Rc3Shot[] },
  script: Record<string, unknown> | null | undefined
): Record<string, string> {
  const pins: Record<string, string> = {};
  for (const shot of direction.shots ?? []) {
    if (shot.shot_id) pins[shot.shot_id] = rc3BeatsText(script, shot);
  }
  return pins;
}

/**
 * Shot IDs whose beat text differs from the direction's pin, in shot order (#1027 S3). Empty for a
 * direction without `shotBeats`: it stays on the digest rule and shows no per-shot note.
 */
export function rc3BeatsChanged(
  direction: Pick<Rc3Direction, 'shotBeats' | 'direction'>,
  script: Record<string, unknown> | null | undefined
): string[] {
  const pinned = direction.shotBeats;
  if (!pinned || typeof pinned !== 'object' || !direction.direction) return [];
  const current = rc3ShotBeats(direction.direction, script);
  return Object.entries(current)
    .filter(([shotId, text]) => pinned[shotId] !== text)
    .map(([shotId]) => shotId);
}

const SHOT_TEXT_FIELDS = [
  'purpose',
  'entry_state',
  'exit_state',
  'camera_movement',
  'focus',
  'composition',
  'audio_intent',
] as const;

/**
 * The direction text a frame reads for one shot (#1027 S4): canonical JSON of the seven text
 * fields, `acting` and `asset_ids`. `''` for an unknown shot. Mirrors the backend `shot_text`.
 */
export function rc3ShotText(direction: { shots: Rc3Shot[] }, shotId: string): string {
  const shot = (direction.shots ?? []).find((s) => s.shot_id === shotId);
  if (!shot) return '';
  const record = shot as unknown as Record<string, unknown>;
  const fields: Record<string, unknown> = {};
  for (const name of SHOT_TEXT_FIELDS) fields[name] = record[name] ?? null;
  fields.acting = shot.acting ?? [];
  fields.asset_ids = shot.asset_ids ?? [];
  return canonicalJson(fields);
}

/** Every shot's direction text: what a new storyboard pins as `shotDirections`. */
export function rc3ShotDirections(direction: { shots: Rc3Shot[] }): Record<string, string> {
  const pins: Record<string, string> = {};
  for (const shot of direction.shots ?? []) {
    if (shot.shot_id) pins[shot.shot_id] = rc3ShotText(direction, shot.shot_id);
  }
  return pins;
}

/**
 * Shot IDs whose direction text differs from the storyboard's pin, in shot order (#1027 S5).
 * Empty for a storyboard without `shotDirections`.
 */
export function rc3DirectionChangedShots(
  direction: Pick<Rc3Direction, 'direction'>,
  storyboard: Pick<Rc3Storyboard, 'shotDirections'>
): string[] {
  const pinned = storyboard.shotDirections;
  if (!pinned || typeof pinned !== 'object' || !direction.direction) return [];
  return Object.entries(rc3ShotDirections(direction.direction))
    .filter(([shotId, text]) => pinned[shotId] !== text)
    .map(([shotId]) => shotId);
}

function sheetDoc(
  source: Rc3AssetSource,
  props: Rc3SheetPropLike[],
  backgrounds: Rc3SheetBackgroundLike[]
): Rc3SheetPropLike | Rc3SheetBackgroundLike | undefined {
  if (source.sheetType === 'prop') return props.find((p) => p.id === source.docId);
  if (source.sheetType === 'background') return backgrounds.find((b) => b.id === source.docId);
  return undefined;
}

/**
 * The direction's `assetSources` with each `imageRef` read from the sheet doc now (#1027 S9).
 * An asset keeps its snapshot when it is not pinned, its doc is gone, its description changed
 * (that stales the whole direction instead, S10) or the doc has no image now. A direction without
 * a `sheetPin` returns the snapshot. Mirrors the backend `live_asset_sources`.
 */
export function rc3LiveAssetSources(
  direction: Rc3DirectionSheetsLike,
  props: Rc3SheetPropLike[],
  backgrounds: Rc3SheetBackgroundLike[]
): Record<string, Rc3AssetSource> {
  const sources = direction.assetSources ?? {};
  const pin = direction.sheetPin;
  if (!pin || Object.keys(pin).length === 0) return sources;
  const live: Record<string, Rc3AssetSource> = {};
  for (const [assetId, source] of Object.entries(sources)) live[assetId] = { ...source };
  for (const [assetId, pinned] of Object.entries(pin)) {
    const source = live[assetId];
    if (!source) continue;
    const doc = sheetDoc(source, props, backgrounds);
    if (!doc) continue;
    if (trimmed(doc.description) !== trimmed(pinned.description)) continue;
    let image = '';
    if (source.sheetType === 'background') {
      const angle = ((doc as Rc3SheetBackgroundLike).angles ?? []).find(
        (a) => trimmed(a?.imageRef) !== ''
      );
      image = angle?.imageRef ?? '';
    } else {
      image = trimmed((doc as Rc3SheetPropLike).designSheetImageRef);
    }
    if (image) source.imageRef = image;
  }
  return live;
}

interface ReferencePair {
  assetId: string;
  imageRef: string;
}

/**
 * The references `frame_request` / `clip_request` build: the ids in order, an asset with no image
 * left out.
 */
function rc3ReferencePairs(
  ids: string[] | undefined,
  sources: Record<string, Rc3AssetSource>
): ReferencePair[] {
  const pairs: ReferencePair[] = [];
  for (const assetId of ids ?? []) {
    const image = trimmed(sources[assetId]?.imageRef);
    if (image) pairs.push({ assetId, imageRef: image });
  }
  return pairs;
}

const rc3FrameReferences = rc3ReferencePairs;
const rc3ClipReferences = rc3ReferencePairs;

function sameReferences(
  recorded: { assetId: string; imageRef: string }[],
  wanted: ReferencePair[]
): boolean {
  return (
    recorded.length === wanted.length &&
    recorded.every((r, i) => r?.assetId === wanted[i].assetId && r?.imageRef === wanted[i].imageRef)
  );
}

/** What a clip needs to be judged against the sheets and the line as they are now (#1027 S12). */
export interface Rc3ClipLiveInputs {
  assetSources?: Record<string, Rc3AssetSource>;
  direction?: { shots: Rc3Shot[] } | null;
  script?: Record<string, unknown> | null;
  /** #1033 R7: each speaker's voice now, and the PD's picks (see `rc3ClipVoicesCurrent`). */
  voices?: Record<string, string>;
  picks?: Record<string, string> | null;
  /** #1037 D9: each shot's on-screen texts now (`rc3SceneTextsForRun`); omitted = not compared. */
  sceneTexts?: Record<string, Rc3SceneTexts>;
  /** The plan's clips now, for a clip that continues the one before it (`isRc3ChainCurrent`); omitted = not compared. */
  clips?: Rc3Clip[];
}

const UNKNOWN_SPEAKER = '?';

/**
 * What a plan job says, as the text a clip records to tell a later edit (#1027 S12): one line per
 * dialogue beat in the job's shots, in order, `speaker<TAB>text` (speaker empty for unknown, none
 * or several); `null` when the job speaks nothing. Mirrors the backend `spoken_line`.
 */
export function rc3SpokenLine(
  planJob: Pick<Rc3VideoPlanJob, 'shot_ids'>,
  direction: { shots: Rc3Shot[] },
  script: Record<string, unknown>
): string | null {
  const beatsById = new Map(scriptBeats(script).map((b) => [b.beat_id, b]));
  const lines: string[] = [];
  for (const shotId of planJob.shot_ids ?? []) {
    const shot = (direction.shots ?? []).find((s) => s.shot_id === shotId);
    for (const beatId of shot?.primary_beat_ids ?? []) {
      const beat = beatsById.get(beatId);
      if (!beat || beat.kind !== 'dialogue') continue;
      const text = typeof beat.text === 'string' ? beat.text.trim() : '';
      if (!text) continue;
      const refs = (Array.isArray(beat.actor_refs) ? beat.actor_refs : []).filter(
        (r): r is string => typeof r === 'string' && r.trim() !== ''
      );
      const speaker = refs.length === 1 ? refs[0].trim() : null;
      lines.push(`${speaker === null || speaker === UNKNOWN_SPEAKER ? '' : speaker}\t${text}`);
    }
  }
  return lines.length ? lines.join('\n') : null;
}

// A change to one of these context parts is a direction cause; `beats` is the script cause.
const DIRECTION_CONTEXT_PARTS = ['shots', 'previous_state', 'next_state', 'text_policy', 'audio_mode'];

/** Why a plan job's prompt may be out of date (#1027 S6), in this order when several apply. */
export type Rc3ShotInputCause = 'frame' | 'direction' | 'script';
const CAUSE_ORDER: Rc3ShotInputCause[] = ['frame', 'direction', 'script'];

/**
 * What prompt 06 read for each plan job (#1027 S6): the canonical JSON of the job's context,
 * keyed by the job's first shot ID. Mirrors the backend `shot_contexts` on the same fixture.
 * `story_view` and the two hashes are left out (they move on any edit anywhere). A dialogue beat
 * with no speaker reads as the placeholder speaker, as the backend `renderable_script` does.
 * A job whose shots are unknown or not contiguous is left out.
 */
export function rc3ShotContexts(
  script: Record<string, unknown>,
  direction: { shots: Rc3Shot[] },
  plan: { jobs: Rc3VideoPlanJob[] },
  brief: Record<string, unknown>
): Record<string, string> {
  const shots = direction.shots ?? [];
  const order = shots.map((s) => s.shot_id);
  const beatsById = new Map(scriptBeats(script).map((b) => [b.beat_id as string, b]));
  const pins: Record<string, string> = {};
  for (const job of plan.jobs ?? []) {
    const ids = job.shot_ids ?? [];
    if (ids.length === 0) continue;
    const indexes = ids.map((id) => order.indexOf(id));
    const first = Math.min(...indexes);
    const last = Math.max(...indexes);
    const contiguous =
      new Set(ids).size === ids.length &&
      indexes.every((i) => i >= 0) &&
      indexes.length === last - first + 1 &&
      indexes.every((i, n) => i === first + n);
    if (!contiguous) continue;
    const selected = ids.map((id) => shots[order.indexOf(id)]);
    const beats = selected.flatMap((shot) =>
      shot.primary_beat_ids.map((beatId) => {
        const beat = beatsById.get(beatId);
        if (!beat) return null;
        const noSpeaker =
          beat.kind === 'dialogue' && !(Array.isArray(beat.actor_refs) && beat.actor_refs.length);
        return noSpeaker ? { ...beat, actor_refs: [UNKNOWN_SPEAKER] } : beat;
      })
    );
    if (beats.some((b) => b === null)) continue;
    pins[ids[0]] = canonicalJson({
      shots: selected,
      beats,
      previous_state: first === 0 ? null : shots[first - 1].exit_state,
      next_state: last === shots.length - 1 ? null : shots[last + 1].entry_state,
      text_policy: brief.text_policy ?? null,
      audio_mode: brief.audio_mode ?? null,
    });
  }
  return pins;
}

function contextCauses(pinned: string | undefined, current: string): Rc3ShotInputCause[] {
  let before: Record<string, unknown>;
  let after: Record<string, unknown>;
  try {
    before = pinned ? (JSON.parse(pinned) as Record<string, unknown>) : {};
    after = JSON.parse(current) as Record<string, unknown>;
  } catch {
    return ['direction'];
  }
  const causes: Rc3ShotInputCause[] = [];
  if (DIRECTION_CONTEXT_PARTS.some((k) => canonicalJson(before[k]) !== canonicalJson(after[k]))) {
    causes.push('direction');
  }
  if (canonicalJson(before.beats) !== canonicalJson(after.beats)) causes.push('script');
  return causes.length ? causes : ['direction'];
}

/**
 * Shots whose prompt was written from inputs that have since changed, with the causes (#1027 S6):
 * `frame` (the frame text, #1026), `direction` (the shot's entry or a neighbour's entry / exit
 * state) and `script` (the shot's beats), in that order. A plan without `shotContexts` reports the
 * frame cause only; one without `framePrompts` reports nothing (the digest rule). Mirrors the
 * backend `shot_input_changed`.
 */
export function rc3ShotInputChanged(
  plan: Rc3VideoPlan,
  storyboard: Rc3Storyboard,
  direction: Pick<Rc3Direction, 'direction'>,
  script: Record<string, unknown> | null | undefined
): Record<string, Rc3ShotInputCause[]> {
  const causes: Record<string, Rc3ShotInputCause[]> = {};
  for (const shotId of rc3FrameTextChanged(plan, storyboard)) {
    (causes[shotId] ??= []).push('frame');
  }
  const pinned = plan.shotContexts;
  if (
    pinned &&
    typeof pinned === 'object' &&
    plan.plan &&
    plan.brief &&
    direction.direction &&
    script &&
    Object.keys(script).length > 0
  ) {
    const current = rc3ShotContexts(script, direction.direction, plan.plan, plan.brief);
    for (const [shotId, text] of Object.entries(current)) {
      if (pinned[shotId] === text) continue;
      const found = (causes[shotId] ??= []);
      for (const cause of contextCauses(pinned[shotId], text)) {
        if (!found.includes(cause)) found.push(cause);
      }
    }
  }
  for (const list of Object.values(causes)) {
    list.sort((a, b) => CAUSE_ORDER.indexOf(a) - CAUSE_ORDER.indexOf(b));
  }
  return causes;
}

/** Newest-independent: heads ordered by part. A head with `partIndex >= n` is ignored by the caller (#1105 D13). */
export function sortRc3FinalApprovalHeads(heads: Rc3FinalApprovalHead[]): Rc3FinalApprovalHead[] {
  return [...heads].sort((a, b) => a.partIndex - b.partIndex);
}

/** The final approval of each story part (#1105 D2). Read-only: the server writes it. */
export function subscribeToRc3FinalApprovals(
  projectId: string,
  callback: (heads: Rc3FinalApprovalHead[]) => void
): Unsubscribe {
  return onSnapshot(collection(db, 'projects', projectId, 'rc3FinalApprovals'), (snapshot) => {
    callback(
      sortRc3FinalApprovalHeads(
        snapshot.docs.map((docSnapshot) => {
          const data = docSnapshot.data() as Partial<Rc3FinalApprovalHead>;
          return {
            partIndex: Number(docSnapshot.id.replace('part_', '')),
            currentRecordId: null,
            current: null,
            updatedAt: null,
            ...data,
            id: docSnapshot.id,
          };
        })
      )
    );
  });
}

/** What a final approval was made from, read once (#1105 D15): not a subscription. Any piece may be gone (`null`). */
export interface Rc3ApprovalChainData {
  run: Rc3Run | null;
  direction: Rc3Direction | null;
  storyboard: Rc3Storyboard | null;
  plan: Rc3VideoPlan | null;
  frames: Rc3Frame[];
  clips: Rc3Clip[];
  cut: Rc3Cut | null;
}

/** Reads the run, direction, storyboard, plan, frames, clips and cut an approval names, once. */
export async function loadRc3ApprovalChain(
  projectId: string,
  ids: { runId: string; directionId: string; storyboardId: string; planId: string; cutId: string }
): Promise<Rc3ApprovalChainData> {
  const { runId, directionId, storyboardId, planId, cutId } = ids;
  const base = ['projects', projectId, 'rc3Runs', runId] as const;
  const directionPath = [...base, 'directions', directionId] as const;
  const storyboardPath = [...directionPath, 'storyboards', storyboardId] as const;
  const planPath = [...storyboardPath, 'videoPlans', planId] as const;
  const [runDoc, directionDoc, storyboardDoc, planDoc, cutDoc, frameDocs, clipDocs] = await Promise.all([
    getDoc(doc(db, base[0], ...base.slice(1))),
    getDoc(doc(db, directionPath[0], ...directionPath.slice(1))),
    getDoc(doc(db, storyboardPath[0], ...storyboardPath.slice(1))),
    getDoc(doc(db, planPath[0], ...planPath.slice(1))),
    getDoc(doc(db, planPath[0], ...planPath.slice(1), 'cuts', cutId)),
    getDocs(query(getFramesCollection(projectId, runId, directionId, storyboardId), orderBy('order'))),
    getDocs(query(getClipsCollection(projectId, runId, directionId, storyboardId, planId), orderBy('order'))),
  ]);
  return {
    run: runDoc.exists() ? toRc3Run(runDoc.id, runDoc.data() as Partial<Rc3Run>) : null,
    direction: directionDoc.exists()
      ? toRc3Direction(directionDoc.id, runId, directionDoc.data() as Partial<Rc3Direction>)
      : null,
    storyboard: storyboardDoc.exists()
      ? toRc3Storyboard(storyboardDoc.id, runId, directionId, storyboardDoc.data() as Partial<Rc3Storyboard>)
      : null,
    plan: planDoc.exists()
      ? toRc3VideoPlan(planDoc.id, runId, directionId, storyboardId, planDoc.data() as Partial<Rc3VideoPlan>)
      : null,
    frames: frameDocs.docs.map((d) => toRc3Frame(d.id, d.data() as Partial<Rc3Frame>)),
    clips: clipDocs.docs.map((d) => toRc3Clip(d.id, d.data() as Partial<Rc3Clip>)),
    cut: cutDoc.exists() ? toRc3Cut(cutDoc.id, cutDoc.data() as Partial<Rc3Cut>) : null,
  };
}
