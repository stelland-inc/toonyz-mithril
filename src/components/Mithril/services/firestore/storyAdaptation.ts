import {
  collection,
  collectionGroup,
  deleteDoc,
  doc,
  getDoc,
  getDocs,
  setDoc,
  Timestamp,
  writeBatch,
} from 'firebase/firestore';
import { nanoid } from 'nanoid';
import { db } from '@/lib/firestore';
import { StoryAdaptationDocument, AdaptedScene, AdaptedClip } from './types';
import { getStorySplitsDocument } from './storySplitter';

/**
 * The exact text a Story Adaptation job ran on, or null when it cannot be read.
 *
 * Every submit (and every "Generate all parts" chain link) uploads its part text to the
 * videos bucket and records the key on the job doc as `story_adaptation_text_s3_key`.
 * Read back through the S3 proxy, so a saved part can be regenerated when the
 * StorySplitter text is not loaded.
 */
export async function getAdaptationSourceText(jobId: string): Promise<string | null> {
  const snapshot = await getDoc(doc(db, 'job_queue', jobId));
  const key = snapshot.exists()
    ? (snapshot.data().story_adaptation_text_s3_key as string | undefined)
    : undefined;
  const cdnHost = (process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT ?? '')
    .replace(/^https?:\/\//, '')
    .replace(/\/+$/, '');
  if (!key || !cdnHost) return null;

  const url = `https://${cdnHost}/${key}`;
  const response = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(url)}`);
  if (!response.ok) return null;
  const text = await response.text();
  return text.trim() ? text : null;
}

export type { AdaptedScene };

const getRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'storyAdaptation', 'data');

const getPartsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'storyAdaptation', 'data', 'parts');

const getPartRef = (projectId: string, partIndex: number) =>
  doc(db, 'projects', projectId, 'storyAdaptation', 'data', 'parts', `part_${partIndex}`);

export async function getStoryAdaptation(
  projectId: string
): Promise<StoryAdaptationDocument | null> {
  const docRef = getRef(projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  return docSnap.data() as StoryAdaptationDocument;
}

export async function getStoryAdaptations(
  projectId: string
): Promise<Record<number, StoryAdaptationDocument>> {
  const snapshot = await getDocs(getPartsCollection(projectId));
  const parts: Record<number, StoryAdaptationDocument> = {};

  snapshot.docs.forEach((docSnapshot) => {
    const data = docSnapshot.data() as StoryAdaptationDocument;
    const partIndex = data.partIndex ?? Number(docSnapshot.id.replace('part_', ''));
    if (!Number.isNaN(partIndex)) {
      parts[partIndex] = { ...data, partIndex };
    }
  });

  if (Object.keys(parts).length > 0) {
    return parts;
  }

  const legacy = await getStoryAdaptation(projectId);
  if (!legacy) {
    return {};
  }

  const partIndex = legacy.partIndex ?? 0;
  return {
    [partIndex]: { ...legacy, partIndex },
  };
}

/** One part's document, or null when it has never been written.
 *
 *  Reads the part directly rather than going through `getStoryAdaptations`, which fetches
 *  every part and falls back to the legacy root document. Callers that need to know what a
 *  single part currently holds — the replay guard in `StoryAdaptation/utils/jobReplay.ts`
 *  — must not have a legacy root doc stand in for a part that does not exist. */
export async function getStoryAdaptationPart(
  projectId: string,
  partIndex: number
): Promise<StoryAdaptationDocument | null> {
  const docSnap = await getDoc(getPartRef(projectId, partIndex));
  if (!docSnap.exists()) return null;
  return docSnap.data() as StoryAdaptationDocument;
}

/** Firestore's setDoc rejects any field whose value is literally `undefined`.
 *  Callers frequently pass optional fields (ragReferences, ragSkipped,
 *  directionValidation) as undefined, so drop those keys before writing. */
function stripUndefined<T extends Record<string, unknown>>(obj: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(obj).filter(([, v]) => v !== undefined)
  ) as Partial<T>;
}

type FrozenOriginal = Pick<
  StoryAdaptationDocument,
  'originalScenes' | 'originalJobId' | 'originalCapturedAt'
>;

/** #734 / #806: every scene and every clip gets a stable id that survives reorder and
 *  delete. Backfilled here rather than at the call sites, because `saveStoryAdaptation`
 *  is a `setDoc` *without* merge — a field threaded through callers would be wiped by
 *  whichever caller omits it (the JSON-import path passes only six fields).
 *
 *  Existing uids are preserved at both levels: minting on every write would hand a
 *  reordered or partly deleted scene a fresh set of ids, which is the exact failure the
 *  field exists to prevent. */
function withSceneAndClipUids(scenes: AdaptedScene[] | undefined): AdaptedScene[] | undefined {
  if (!Array.isArray(scenes)) return scenes;
  return scenes.map((scene) => {
    const withClips = Array.isArray(scene?.clips)
      ? {
          ...scene,
          clips: scene.clips.map((clip) =>
            clip?.clipUid ? clip : { ...clip, clipUid: nanoid() }
          ),
        }
      : scene;
    return withClips?.sceneUid ? withClips : { ...withClips, sceneUid: nanoid() };
  });
}

const IMPORT_JOB_ID_PREFIX = 'import-';

/** #902: a JSON import has no generation job, but plan approval is pinned to `jobId`
 *  (`reviewedJobId === jobId`) and gates script generation — an import saved with no
 *  `jobId` could never be approved, so its script button would stay locked for good.
 *  Import paths mint one of these instead; a second import mints a new one, which clears
 *  the previous approval the same way a regeneration does. */
export function newImportJobId(): string {
  return `${IMPORT_JOB_ID_PREFIX}${nanoid()}`;
}

/** True only for an id a real generation job wrote. The provenance resolvers below claim
 *  an AI draft (frozen original, source split, LLM) only for these — an import id is
 *  approvable, not generated, and treating it as a draft would feed hand-written scenes
 *  into the #733 first-pass stats as if the AI had produced them. */
function isGeneratedJobId(jobId: string | undefined): jobId is string {
  return jobId !== undefined && !jobId.startsWith(IMPORT_JOB_ID_PREFIX);
}

/** #734: decide whether this write seeds a new frozen AI original, carries the existing
 *  one forward, or clears it.
 *
 *  Keyed on the previous doc's `originalJobId` rather than its `jobId`, so a
 *  backend-promoted regen (`promote_story_adaptation_result`, which writes a fresh
 *  `jobId` with `merge=True` and never seeds an original) re-seeds on the next frontend
 *  save instead of silently pairing new scenes against a stale original. */
function resolveFrozenOriginal(
  jobId: string | undefined,
  scenes: AdaptedScene[] | undefined,
  prev: StoryAdaptationDocument | null
): FrozenOriginal {
  // JSON import — there is no AI draft to compare against, so drop any stale one.
  if (!isGeneratedJobId(jobId)) return {};

  // Same job that produced the frozen original: this is a director edit. Keep it.
  if (prev?.originalJobId === jobId) {
    return {
      originalScenes: prev.originalScenes,
      originalJobId: prev.originalJobId,
      originalCapturedAt: prev.originalCapturedAt,
    };
  }

  // A new AI result — it becomes the new original.
  return {
    originalScenes: scenes,
    originalJobId: jobId,
    originalCapturedAt: Timestamp.now(),
  };
}

type ReviewFields = Pick<
  StoryAdaptationDocument,
  'reviewedAt' | 'reviewedBy' | 'reviewedJobId'
>;

/** #733: carry a director's sign-off across a save, or drop it when it no longer applies.
 *
 *  `saveStoryAdaptation` is a `setDoc` *without* merge, so anything not returned here is
 *  gone — the same trap that silently dropped `targetDurationSeconds` until `CARRY_ALWAYS`
 *  existed. This cannot live in `CARRY_ALWAYS` though, because the sign-off is not
 *  unconditional: it is a claim about one specific draft.
 *
 *  Keyed on `reviewedJobId` against the incoming `jobId`. A director edit (same job) keeps
 *  the sign-off — editing after approving does not undo having looked. A new generation
 *  (different job) drops it, so a regenerated adaptation starts unreviewed instead of
 *  inheriting approval of scenes nobody has read. A JSON import drops it for the same
 *  reason it drops the frozen original: the scenes did not come from the reviewed draft. */
function resolveReview(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null
): ReviewFields {
  if (jobId === undefined || !prev?.reviewedJobId) return {};
  if (prev.reviewedJobId !== jobId) return {};

  return {
    reviewedAt: prev.reviewedAt,
    reviewedBy: prev.reviewedBy,
    reviewedJobId: prev.reviewedJobId,
  };
}

/** #911: carry the backend's source-coverage report across a save, or drop it on a new job.
 *
 *  Same trap and same rule as `resolveReview`: `saveStoryAdaptation` is a `setDoc` without
 *  merge, so a director edit or the comparison with-context save would erase the `coverage`
 *  the backend wrote. The report describes one draft, so it follows the `jobId`: an edit
 *  (same job) keeps the AI draft's report, a regeneration (different job) brings its own
 *  or none — never the previous draft's. A JSON import has no `jobId` and drops it.
 *  A caller-supplied value always wins (handled by the spread order in the caller). */
function resolveCoverage(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null
): Pick<StoryAdaptationDocument, 'coverage'> {
  if (jobId === undefined || !prev || prev.jobId !== jobId) return {};
  return prev.coverage === undefined ? {} : { coverage: prev.coverage };
}

/** #927: the action lint follows the same rule as `resolveCoverage`, for the same reason —
 *  it describes the AI draft of one job, so an edit keeps it and a new job or an import
 *  drops it. It is deliberately not recomputed after a director edit: it measures what the
 *  model wrote, not what the director fixed. */
function resolveActionLint(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null
): Pick<StoryAdaptationDocument, 'actionLint'> {
  if (jobId === undefined || !prev || prev.jobId !== jobId) return {};
  return prev.actionLint === undefined ? {} : { actionLint: prev.actionLint };
}

/** #944: the order lint follows the same rule as `resolveActionLint`: it describes the AI
 *  draft of one job, so an edit keeps it and a new job or an import drops it. */
function resolveOrderLint(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null
): Pick<StoryAdaptationDocument, 'orderLint'> {
  if (jobId === undefined || !prev || prev.jobId !== jobId) return {};
  return prev.orderLint === undefined ? {} : { orderLint: prev.orderLint };
}

/** #950: the hook check follows the same rule as `resolveOrderLint`. The hook-callback badge
 *  gates on it, so a director edit must not drop it. */
function resolveHookCheck(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null
): Pick<StoryAdaptationDocument, 'hookCheck'> {
  if (jobId === undefined || !prev || prev.jobId !== jobId) return {};
  return prev.hookCheck === undefined ? {} : { hookCheck: prev.hookCheck };
}

/** #970: the place context follows the same rule as `resolveHookCheck`. The scene badges and the
 *  part-header note read it, so a director edit must not drop it. */
function resolvePlaceContext(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null
): Pick<StoryAdaptationDocument, 'placeContext'> {
  if (jobId === undefined || !prev || prev.jobId !== jobId) return {};
  return prev.placeContext === undefined ? {} : { placeContext: prev.placeContext };
}

type SplitProvenance = Pick<
  StoryAdaptationDocument,
  'sourceSplitJobId' | 'sourceSplitGeneratedAt'
>;

/** #764: record which story split this adaptation was made from.
 *
 *  Frozen on exactly the same schedule as the original (`resolveFrozenOriginal` above),
 *  and for the same reason: the claim describes the generation, so a director edit must
 *  not restamp it. Restamping is the bug — edit a part after a re-split and the document
 *  would assert it came from a split it has never seen, which is precisely the silent
 *  misattribution this field exists to catch.
 *
 *  Read live from `storySplits/data` rather than threaded through callers: there are ten
 *  `saveStoryAdaptationResult` call sites across four stages, and a `setDoc` without merge
 *  drops whatever any one of them forgets to pass.
 */
async function resolveSplitProvenance(
  projectId: string,
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null,
  data: SaveInput
): Promise<SplitProvenance> {
  // JSON import — the scenes did not come from this project's split, so claim nothing.
  if (!isGeneratedJobId(jobId)) return {};

  if (prev?.originalJobId === jobId) {
    return {
      sourceSplitJobId: prev.sourceSplitJobId,
      sourceSplitGeneratedAt: prev.sourceSplitGeneratedAt,
    };
  }

  if (data.sourceSplitJobId !== undefined || data.sourceSplitGeneratedAt !== undefined) {
    return {
      sourceSplitJobId: data.sourceSplitJobId,
      sourceSplitGeneratedAt: data.sourceSplitGeneratedAt,
    };
  }

  // A failed read must not be recorded as "no split" — that reads as a JSON import to
  // every consumer. Leave both absent and let the export report unknown provenance.
  const splits = await getStorySplitsDocument(projectId).catch(() => null);
  if (!splits) return {};

  return {
    sourceSplitJobId: splits.jobId,
    sourceSplitGeneratedAt: splits.generatedAt,
  };
}

type LlmProvenance = Pick<StoryAdaptationDocument, 'llmProvider' | 'llmModel'>;

/** #865: which LLM produced this adaptation. Frozen on exactly the same schedule as
 *  `resolveFrozenOriginal` — the claim describes the generation, so a director edit must
 *  not restamp it, and a JSON import has no LLM behind it to claim. */
function resolveLlmProvenance(
  jobId: string | undefined,
  prev: StoryAdaptationDocument | null,
  data: SaveInput
): LlmProvenance {
  // JSON import — there is no AI generation behind these scenes, so claim nothing.
  if (!isGeneratedJobId(jobId)) return {};

  // Same job that produced the frozen original: this is a director edit. Keep it.
  if (prev?.originalJobId === jobId) {
    return {
      llmProvider: prev.llmProvider,
      llmModel: prev.llmModel,
    };
  }

  // A new AI result — take the incoming value.
  return {
    llmProvider: data.llmProvider,
    llmModel: data.llmModel,
  };
}

/** A field a caller can actually pass — the three the save function owns are excluded, so
 *  a carried key is always readable off both the input and the previous document. */
type SaveInput = Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>;
type CarryKey = keyof SaveInput;

/** Backend-derived fields that survive a director edit unconditionally: generation inputs
 *  and episode-level settings, none of which are a function of the scene array. The edit
 *  handlers hand-list the fields they pass and this is a `setDoc` *without* merge, so
 *  without this carry-forward the first edit silently drops them — which is how
 *  `targetDurationSeconds` reached the pair record (#736) as null and the stage header
 *  rendered `0:00 target`. */
const CARRY_ALWAYS = [
  'targetDurationSeconds',
  'techLevel',
  'visualTheme',
  'episodeGoal',
  'emotionCurve',
] as const satisfies readonly CarryKey[];

/** Backend-derived fields keyed to scene and clip *position*, carried only when both
 *  sequences are untouched.
 *
 *  `VideoScript/index.tsx` joins `episodeVideoScript.scenes[i]` by array index and looks up
 *  `shotPlan` by that entry's positional `sceneId`. Carried across a delete or reorder they
 *  mis-join, rendering one scene's directing intent under another — worse than absent,
 *  since the component falls back to the raw scene fields when they are missing. The three
 *  totals are likewise recomputed from the clip array and go stale the moment it changes.
 *  Since #808 every clip owns a `shotPlan` entry, so a clip edit alone is enough to stale
 *  all five (#810). The backend rewrites them on the next generation. */
const CARRY_IF_SEQUENCE_UNCHANGED = [
  'shotPlan',
  'episodeVideoScript',
  'totalClipCount',
  'totalDurationSeconds',
  'budgetOvershoot',
] as const satisfies readonly CarryKey[];

/** Same clips in the same order within one scene. Compared on `clipUid` (#806).
 *
 *  A clip the previous document carries with no `clipUid` predates that backfill and is
 *  matched on position alone. Treating it as changed — the convention `sequenceUnchanged`
 *  uses for a missing `sceneUid` — would drop the five carried fields on every edit of a
 *  legacy document, which is worse than the staleness the check exists to prevent. The
 *  length comparison still catches an add or a delete there; only a same-count
 *  add-plus-delete slips through, and only until the backend regenerates the document. */
function clipSequenceUnchanged(
  next: AdaptedClip[] | undefined,
  prev: AdaptedClip[] | undefined
): boolean {
  const nextClips = Array.isArray(next) ? next : [];
  const prevClips = Array.isArray(prev) ? prev : [];
  if (nextClips.length !== prevClips.length) return false;
  return nextClips.every((clip, index) => {
    const before = prevClips[index]?.clipUid;
    if (!before) return true;
    return before === clip?.clipUid;
  });
}

/** Same scenes in the same order *and* the same clips inside each of them — no delete, no
 *  reorder, no insert at either level. Compared on `sceneUid` (#734) and `clipUid` (#806),
 *  which is why stable ids had to exist before this was decidable. A doc predating the
 *  scene backfill has no uids to compare, so it is treated as changed.
 *
 *  Clip granularity is load-bearing (#810). A clip added, deleted, or reordered *inside* a
 *  scene leaves every `sceneUid` intact, so a scene-only check reads the sequence as
 *  unchanged and carries a `shotPlan` holding a shot for a clip that no longer exists,
 *  alongside three totals that no longer count the array they describe. That was invisible
 *  while `shotPlan` only covered scenes with split clips; #808 made it dense — one shot per
 *  clip on every scene — so the stale entry now renders. */
function sequenceUnchanged(
  next: AdaptedScene[] | undefined,
  prev: AdaptedScene[] | undefined
): boolean {
  if (!Array.isArray(next) || !Array.isArray(prev)) return false;
  if (next.length !== prev.length) return false;
  return next.every((scene, index) => {
    const before = prev[index];
    if (!before?.sceneUid || before.sceneUid !== scene?.sceneUid) return false;
    return clipSequenceUnchanged(scene?.clips, before.clips);
  });
}

/** Fields the caller omitted that should be preserved from the existing document.
 *  Only ever fills gaps — a key the caller passed always wins, including when it is
 *  explicitly `null`. */
function carryForward(
  data: SaveInput,
  adaptedScenes: AdaptedScene[] | undefined,
  prev: StoryAdaptationDocument | null
): Partial<StoryAdaptationDocument> {
  if (!prev) return {};

  const keys: readonly CarryKey[] = sequenceUnchanged(adaptedScenes, prev.adaptedScenes)
    ? [...CARRY_ALWAYS, ...CARRY_IF_SEQUENCE_UNCHANGED]
    : CARRY_ALWAYS;

  const carried: Partial<StoryAdaptationDocument> = {};
  for (const key of keys) {
    if (data[key] === undefined && prev[key] !== undefined) {
      Object.assign(carried, { [key]: prev[key] });
    }
  }
  return carried;
}

/** Returns the document as written — with `sceneUid`s and `clipUid`s backfilled and the frozen original
 *  resolved. Callers need that version rather than their own input: pair capture (#736)
 *  joins on `sceneUid` and diffs against `originalScenes`, and neither field exists on
 *  what the caller passed in. */
export async function saveStoryAdaptation(
  projectId: string,
  data: Omit<StoryAdaptationDocument, 'createdAt' | 'updatedAt' | 'projectId'>
): Promise<StoryAdaptationDocument> {
  const partIndex = data.partIndex ?? 0;
  const docRef = getPartRef(projectId, partIndex);
  const existing = await getDoc(docRef);
  const prev = existing.exists() ? (existing.data() as StoryAdaptationDocument) : null;

  const adaptedScenes = withSceneAndClipUids(data.adaptedScenes);
  // Seeded from the backfilled array so original and edited scenes share scene/clip uids.
  const frozenOriginal = resolveFrozenOriginal(data.jobId, adaptedScenes, prev);
  const review = resolveReview(data.jobId, prev);
  const coverage = resolveCoverage(data.jobId, prev);
  const actionLint = resolveActionLint(data.jobId, prev);
  const orderLint = resolveOrderLint(data.jobId, prev);
  const hookCheck = resolveHookCheck(data.jobId, prev);
  const placeContext = resolvePlaceContext(data.jobId, prev);
  const splitProvenance = await resolveSplitProvenance(projectId, data.jobId, prev, data);
  const llmProvenance = resolveLlmProvenance(data.jobId, prev, data);

  const written = {
    // Carry-forward goes first: it only ever fills keys the caller omitted, so the
    // caller's own values must be able to overwrite it.
    ...carryForward(data, adaptedScenes, prev),
    ...stripUndefined(data),
    ...(adaptedScenes !== undefined ? { adaptedScenes } : {}),
    ...stripUndefined(frozenOriginal),
    ...stripUndefined(review),
    // Placed after the caller's spread, so skip it when the caller passed `coverage` (even null).
    ...(data.coverage === undefined ? stripUndefined(coverage) : {}),
    ...(data.actionLint === undefined ? stripUndefined(actionLint) : {}),
    ...(data.orderLint === undefined ? stripUndefined(orderLint) : {}),
    ...(data.hookCheck === undefined ? stripUndefined(hookCheck) : {}),
    ...(data.placeContext === undefined ? stripUndefined(placeContext) : {}),
    // After the caller's own fields: `resolveSplitProvenance` has already given a
    // caller-supplied value precedence, so this is the resolved answer, not a default.
    ...stripUndefined(splitProvenance),
    ...stripUndefined(llmProvenance),
    partIndex,
    projectId,
    createdAt: prev?.createdAt ?? Timestamp.now(),
    updatedAt: Timestamp.now(),
  } as StoryAdaptationDocument;

  await setDoc(docRef, written);

  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });

  return written;
}

export interface CaseSceneCount {
  projectId: string;
  partIndex: number;
  /** `originalScenes.length` — the frozen AI draft, never `adaptedScenes` (which moves as
   *  the director edits). This is the first-pass-rate denominator (#762, epic #733). */
  sceneCount: number;
  genre: string;
  /** Both scene arrays, so `countTouchedByDiff` (`scripts/lib/adaptationPairStats.ts`) can
   *  score a case that has no `adaptationPairs` rows — which is every case written before
   *  pair capture (#736) landed. No extra read cost: `getDocs` already returns the whole
   *  document, this just stops discarding the part of it the diff needs. */
  originalScenes: AdaptedScene[];
  adaptedScenes?: AdaptedScene[];
  /** A director signed off on *this* draft (#733). `reviewedJobId` must still match the
   *  document's current `jobId`: a sign-off left over from a superseded draft is stale, and
   *  counting it would readmit the exact "scored without being read" case the review gate
   *  exists to keep out. */
  reviewed: boolean;
}

export interface ListAdaptationOptions {
  /** Count parts made by `copyProject` too (#978). Off by default: a copy carries the source's
   *  approval and frozen original, so counting it would score the same case twice. */
  includeCopies?: boolean;
}

function isSkippedCopy(data: StoryAdaptationDocument, options: ListAdaptationOptions): boolean {
  return Boolean(data.copiedFromProjectId) && !options.includeCopies;
}

/**
 * Every case's frozen-original scene count, cross-project — the denominator side of the
 * first-pass rate (#762). Pure Firestore read; the rate itself is computed in
 * `scripts/lib/adaptationPairStats.ts` so it stays unit-testable.
 *
 * A doc with no `originalScenes` (JSON import, or not re-saved since #734) cannot be
 * scored — 100% would misreport "no corrections" as "not yet imported". Such docs are
 * dropped from `cases` and counted in `excludedCases` instead of being silently skipped.
 *
 * Queries both storage shapes `getStoryAdaptations` reads: the current per-part
 * `parts` subcollection, and the pre-multi-part legacy single `storyAdaptation/data` doc.
 * A project cannot have both for the same `partIndex` in practice (the legacy doc is only
 * ever written by the JSON-import path, which never creates `parts`), so no dedupe is
 * needed between the two queries.
 *
 * `parts` is NOT a storyAdaptation-only collection name: `savePartMeta`
 * (`services/firestore/storyboard.ts`) materializes `projects/{id}/storyboard/data/parts/
 * part_N` as a real document. Those carry no `originalScenes`, so without the grandparent
 * check below every storyboard part would land in `excludedCases` and the report would
 * print a fabricated "not yet imported" count.
 */
export async function listAdaptationSceneCounts(options: ListAdaptationOptions = {}): Promise<{
  cases: CaseSceneCount[];
  excludedCases: number;
}> {
  const [partsSnapshot, legacySnapshot] = await Promise.all([
    getDocs(collectionGroup(db, 'parts')),
    getDocs(collectionGroup(db, 'storyAdaptation')),
  ]);

  const cases: CaseSceneCount[] = [];
  let excludedCases = 0;

  const consume = (docSnapshot: (typeof partsSnapshot)['docs'][number]) => {
    const data = docSnapshot.data() as StoryAdaptationDocument;
    if (isSkippedCopy(data, options)) return;
    if (!Array.isArray(data.originalScenes)) {
      excludedCases += 1;
      return;
    }
    const partIndex = data.partIndex ?? Number(docSnapshot.id.replace('part_', ''));
    cases.push({
      projectId: data.projectId,
      partIndex: Number.isNaN(partIndex) ? 0 : partIndex,
      sceneCount: data.originalScenes.length,
      genre: data.genre ?? '',
      originalScenes: data.originalScenes,
      adaptedScenes: Array.isArray(data.adaptedScenes) ? data.adaptedScenes : undefined,
      reviewed: Boolean(data.reviewedJobId) && data.reviewedJobId === data.jobId,
    });
  };

  // projects/{projectId}/storyAdaptation/data/parts/part_N — the doc's parent is the
  // `parts` collection, whose parent is the `data` doc, whose parent collection must be
  // `storyAdaptation`. A storyboard part fails this and is dropped outright, never
  // counted as excluded.
  partsSnapshot.docs
    .filter((docSnapshot) => docSnapshot.ref.parent.parent?.parent.id === 'storyAdaptation')
    .forEach(consume);
  legacySnapshot.docs.forEach(consume);

  return { cases, excludedCases };
}

/**
 * Record a director's explicit sign-off on the current draft (epic #733).
 *
 * `merge: true` and three keys only — this must never rewrite the adaptation it is
 * signing off on. Deliberately does not touch `updatedAt`: reviewing is not editing, and
 * restamping it would make an approve-as-is case look freshly edited to every consumer
 * that sorts on it.
 *
 * `jobId` pins the sign-off to the draft it was given for. `saveStoryAdaptation`'s
 * `resolveReview` drops the whole set when a later generation writes a different `jobId`,
 * so approval never carries onto scenes nobody has read.
 */
export async function markAdaptationReviewed(
  projectId: string,
  partIndex: number,
  jobId: string,
  reviewer: { id: string; name: string },
  isLegacyRoot = false
): Promise<void> {
  const docRef = isLegacyRoot ? getRef(projectId) : getPartRef(projectId, partIndex);

  await setDoc(
    docRef,
    {
      reviewedAt: Timestamp.now(),
      reviewedBy: reviewer,
      reviewedJobId: jobId,
    },
    { merge: true }
  );
}

export type BackfillOutcome =
  /** Written. */
  | 'backfilled'
  /** Another writer froze an original between the audit and this write — left alone. */
  | 'already_frozen'
  /** The document vanished between the audit and this write. */
  | 'missing';

/**
 * Freeze a recovered AI draft as this document's `originalScenes` (epic #733).
 *
 * Only ever *adds* the three frozen-original fields, via `merge: true`, and only when the
 * document has none. This is deliberately not `saveStoryAdaptation`: that function is a
 * `setDoc` **without** merge and would rewrite the whole document from whatever the caller
 * passed, which for a backfill means destroying the director edits it exists to measure.
 *
 * `updatedAt` is left untouched on purpose. It marks when a human last changed the
 * adaptation, and a backfill is not that — restamping it would make every historical
 * document look freshly edited to any consumer that sorts or filters on it.
 *
 * Re-reads the document inside the write path rather than trusting the audit's verdict, so
 * a concurrent save that froze an original in the meantime is never overwritten. Safe to
 * re-run: a second pass reports `already_frozen` and writes nothing.
 */
export async function backfillOriginalScenes(
  projectId: string,
  partIndex: number,
  scenes: AdaptedScene[],
  jobId: string,
  /** When the AI produced this draft (the job's `completed_at`/`created_at`), not now —
   *  `originalCapturedAt` is a claim about the draft's age. Converted to a `Timestamp`
   *  here rather than by the caller: a script that constructs one from its own copy of the
   *  SDK hands Firestore an object from the wrong module instance and the write is
   *  rejected. `null` falls back to now. */
  capturedAt: Date | null,
  /** True for a pre-multi-part `storyAdaptation/data` document. Without this the write
   *  would go to `parts/part_N` and *create* a second document for the same case rather
   *  than freezing the one the audit read. */
  isLegacyRoot = false
): Promise<BackfillOutcome> {
  const docRef = isLegacyRoot ? getRef(projectId) : getPartRef(projectId, partIndex);
  const existing = await getDoc(docRef);
  if (!existing.exists()) return 'missing';

  const prev = existing.data() as StoryAdaptationDocument;
  if (Array.isArray(prev.originalScenes)) return 'already_frozen';

  await setDoc(
    docRef,
    {
      originalScenes: scenes,
      originalJobId: jobId,
      originalCapturedAt:
        capturedAt && !Number.isNaN(capturedAt.getTime())
          ? Timestamp.fromDate(capturedAt)
          : Timestamp.now(),
    },
    { merge: true }
  );

  return 'backfilled';
}

/** One adaptation part document, reduced to what the backfill audit needs (epic #733). */
export interface AdaptationDocSummary {
  projectId: string;
  partIndex: number;
  /** True once `originalScenes` is an array — the doc is already scoreable. */
  hasOriginalScenes: boolean;
  /** Absent on JSON-import docs, which never had an AI draft to freeze. */
  jobId?: string;
  /** `adaptedScenes.length` — the director's current version. */
  currentSceneCount: number;
  /** True for a pre-multi-part `storyAdaptation/data` document, which the backfill must
   *  write back to that same path rather than to `parts/part_N`. */
  isLegacyRoot: boolean;
}

/**
 * Every adaptation part document, cross-project, with the fields the `originalScenes`
 * backfill audit classifies on (`scripts/adaptation-backfill-audit.ts`).
 *
 * Distinct from `listAdaptationSceneCounts` above, which answers a different question:
 * that one *drops* docs with no `originalScenes` because they cannot be scored, whereas
 * this one exists precisely to enumerate them and report which are recoverable.
 *
 * Queries both storage shapes and applies the same grandparent check, for the same reason
 * documented there — `parts` is also used by `storyboard.ts`'s `savePartMeta`, and those
 * docs would otherwise be audited as adaptation docs missing a draft.
 */
export async function listAdaptationDocSummaries(
  options: ListAdaptationOptions = {}
): Promise<AdaptationDocSummary[]> {
  const [partsSnapshot, legacySnapshot] = await Promise.all([
    getDocs(collectionGroup(db, 'parts')),
    getDocs(collectionGroup(db, 'storyAdaptation')),
  ]);

  const summaries: AdaptationDocSummary[] = [];

  const consume =
    (isLegacyRoot: boolean) => (docSnapshot: (typeof partsSnapshot)['docs'][number]) => {
      const data = docSnapshot.data() as StoryAdaptationDocument;
      if (isSkippedCopy(data, options)) return;
      const partIndex = data.partIndex ?? Number(docSnapshot.id.replace('part_', ''));
      summaries.push({
        projectId: data.projectId,
        partIndex: Number.isNaN(partIndex) ? 0 : partIndex,
        hasOriginalScenes: Array.isArray(data.originalScenes),
        jobId: data.jobId || undefined,
        currentSceneCount: Array.isArray(data.adaptedScenes) ? data.adaptedScenes.length : 0,
        isLegacyRoot,
      });
    };

  partsSnapshot.docs
    .filter((docSnapshot) => docSnapshot.ref.parent.parent?.parent.id === 'storyAdaptation')
    .forEach(consume(false));
  legacySnapshot.docs.forEach(consume(true));

  return summaries;
}

export async function deleteStoryAdaptation(projectId: string, partIndex?: number): Promise<void> {
  if (partIndex !== undefined) {
    await deleteDoc(getPartRef(projectId, partIndex));
    return;
  }

  const snapshot = await getDocs(getPartsCollection(projectId));
  const batch = writeBatch(db);
  snapshot.docs.forEach((docSnapshot) => {
    batch.delete(docSnapshot.ref);
  });
  batch.delete(getRef(projectId));
  await batch.commit();
}
