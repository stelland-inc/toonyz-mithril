import {
  arrayUnion,
  collection,
  doc,
  addDoc,
  getDoc,
  getDocs,
  setDoc,
  updateDoc,
  deleteDoc,
  deleteField,
  serverTimestamp,
  Timestamp,
  query,
  orderBy,
  where,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { getProjectPrefix } from '../s3/types';
import {
  ProjectMetadata,
  CreateProjectInput,
  UpdateProjectInput,
  MithrilUserRole,
  ProjectSeriesAssignment,
} from './types';
import { getSeries } from './characterMasters';
import { fromRc3ProjectType, getPipelineStages, isRc3ComicProjectType, toRc3ProjectType } from '../../config/projectTypes';
import { isRc3Enabled } from '@/lib/rc3/rc3Enabled';
import { assertProjectDeletionAvailable } from '@/lib/projectDeletion';

// User context for access control
export interface UserContext {
  id: string;
  role: MithrilUserRole;
}

const PROJECTS_COLLECTION = 'projects';

function getDocRefFromPath(pathSegments: string[]) {
  const [firstSegment, ...remainingSegments] = pathSegments;
  if (!firstSegment) {
    throw new Error('Document path cannot be empty');
  }

  return doc(db, firstSegment, ...remainingSegments);
}

function getCollectionRefFromPath(pathSegments: string[]) {
  const [firstSegment, ...remainingSegments] = pathSegments;
  if (!firstSegment) {
    throw new Error('Collection path cannot be empty');
  }

  return collection(db, firstSegment, ...remainingSegments);
}

/**
 * Series rules shared by `createProject` and `setProjectSeries` (#986, FR5).
 * Throws unless: the series exists, its projectType equals the project's, a
 * non-admin owns it, and any predecessor sits in the same series and is
 * visible to the user. A null/absent series is always valid (the write clears the
 * episode links). Does not check project access; callers do.
 */
export async function validateSeriesAssignment(
  project: Pick<ProjectMetadata, 'projectType'>,
  value: ProjectSeriesAssignment,
  user: UserContext
): Promise<void> {
  if (!value.seriesId) return;

  const series = await getSeries(value.seriesId);
  if (!series) {
    throw new Error('Series not found');
  }
  // An RC3 project (#991) belongs to the series of its base type: the picker only knows that one.
  if ((series.projectType && fromRc3ProjectType(series.projectType)) !== fromRc3ProjectType(project.projectType)) {
    throw new Error('Series project type does not match the project');
  }
  if (user.role !== 'admin' && series.ownerId !== user.id) {
    throw new Error('Access denied to series');
  }

  if (value.predecessorId) {
    const predecessor = await getProject(value.predecessorId, user);
    if (!predecessor || predecessor.seriesId !== value.seriesId) {
      throw new Error('Predecessor is not in the series');
    }
  }
}

/**
 * The only writer of `seriesId`, `predecessorId` and `continuity` on an existing
 * project (#986, FR5). `null` clears a field; an absent predecessor/continuity is
 * kept unless the series changes, which clears both. Clearing the series clears
 * both. `continuity` needs a predecessor. Never writes `episodeNumber`.
 */
export async function setProjectSeries(
  projectId: string,
  value: ProjectSeriesAssignment,
  user: UserContext
): Promise<void> {
  const project = await getProject(projectId, user);
  if (!project) {
    throw new Error('Project not found or access denied');
  }

  await validateSeriesAssignment(project, value, user);

  const cleared = !value.seriesId;
  const seriesChanged = (value.seriesId ?? null) !== (project.seriesId ?? null);
  const resetLinks = cleared || seriesChanged;
  const predecessorId =
    value.predecessorId !== undefined ? value.predecessorId : resetLinks ? null : project.predecessorId ?? null;
  const continuity =
    value.continuity !== undefined ? value.continuity : resetLinks ? null : project.continuity ?? null;

  if (cleared && (value.predecessorId || value.continuity)) {
    throw new Error('Predecessor needs a series');
  }
  if (continuity && !predecessorId) {
    throw new Error('Continuity needs a predecessor');
  }

  await updateDoc(doc(db, PROJECTS_COLLECTION, projectId), {
    seriesId: value.seriesId ?? null,
    predecessorId: cleared ? null : predecessorId,
    continuity: cleared ? null : continuity,
    updatedAt: Timestamp.now(),
  });
}

/**
 * Create a new project. A `seriesId` is validated like `setProjectSeries`; creation takes
 * no predecessor or continuity (set later in Project Settings, #986);
 * `user` defaults to the owner as a non-admin.
 */
export async function createProject(
  input: CreateProjectInput,
  user: UserContext = { id: input.ownerId, role: 'user' }
): Promise<string> {
  const now = Timestamp.now();

  if (input.seriesId) {
    await validateSeriesAssignment({ projectType: input.projectType }, { seriesId: input.seriesId }, user);
  }

  // RC3 kill-switch ON (#991 D2): new text-to-video / webnovel-trailer projects get the RC3 stepper.
  const projectType = isRc3Enabled() ? toRc3ProjectType(input.projectType) : input.projectType;

  const projectData = {
    name: input.name,
    projectType,
    ownerId: input.ownerId,
    ...(input.seriesId !== undefined ? { seriesId: input.seriesId } : {}),
    ...(input.styleId !== undefined ? { styleId: input.styleId } : {}),
    ...(input.outputLanguage !== undefined ? { outputLanguage: input.outputLanguage } : {}),
    ...(input.ipPrompt !== undefined ? { ipPrompt: input.ipPrompt } : {}),
    createdAt: now,
    updatedAt: now,
    currentStage: getPipelineStages(projectType)[0].id, // a comic opens on Comic (46), everything else on 1
  };

  const docRef = await addDoc(collection(db, PROJECTS_COLLECTION), projectData);
  return docRef.id;
}

/**
 * Check if user has access to a project
 * Admin can access all projects, users can only access their own
 */
function hasProjectAccess(project: ProjectMetadata, user: UserContext): boolean {
  if (user.role === 'admin') return true;
  return project.ownerId === user.id;
}

/**
 * A copy that is still being made, or that failed, or any archived project (D-4): not a valid project. It is
 * never listed and never opened; its documents are kept for checking, because project deletion is unavailable.
 * A project without `copyStatus` (every original and every copy made before this) is valid.
 */
export function isUnfinishedOrArchivedProject(project: Pick<ProjectMetadata, 'archivedAt' | 'copyStatus'>): boolean {
  if (project.archivedAt) return true;
  return project.copyStatus === 'copying' || project.copyStatus === 'failed';
}

/**
 * Get a single project by ID
 * @param projectId - The project ID
 * @param user - Optional user context for access control. If provided, checks access.
 * @param options.includeUnfinished - Also return a copy still being made, a failed copy or an archived project.
 *   Only the copy flow itself needs this; everything else gets `null` for them.
 */
export async function getProject(
  projectId: string,
  user?: UserContext,
  options: { includeUnfinished?: boolean } = {}
): Promise<ProjectMetadata | null> {
  const docRef = doc(db, PROJECTS_COLLECTION, projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  const data = docSnap.data();
  const project = {
    id: docSnap.id,
    ...data,
    // Default to 'text-to-video' for existing projects without projectType
    projectType: data.projectType || 'text-to-video',
    // Default ownerId for legacy projects (assign to empty string, only admins can access)
    ownerId: data.ownerId || '',
  } as ProjectMetadata;

  // Check access if user context provided
  if (user && !hasProjectAccess(project, user)) {
    return null; // Return null if user doesn't have access
  }

  if (!options.includeUnfinished && isUnfinishedOrArchivedProject(project)) {
    return null;
  }

  return project;
}

/**
 * List projects based on user role
 * Admin: sees all projects
 * User: sees only projects they own
 * @param user - User context for filtering
 */
export async function listProjects(user: UserContext): Promise<ProjectMetadata[]> {
  let q;

  if (user.role === 'admin') {
    // Admin sees all projects
    q = query(
      collection(db, PROJECTS_COLLECTION),
      orderBy('updatedAt', 'desc')
    );
  } else {
    // Regular user sees only their own projects
    q = query(
      collection(db, PROJECTS_COLLECTION),
      where('ownerId', '==', user.id),
      orderBy('updatedAt', 'desc')
    );
  }

  const snapshot = await getDocs(q);

  return (snapshot.docs.map((docSnap) => {
    const data = docSnap.data();
    return {
      id: docSnap.id,
      ...data,
      // Default to 'text-to-video' for existing projects without projectType
      projectType: data.projectType || 'text-to-video',
      // Default ownerId for legacy projects
      ownerId: data.ownerId || '',
    };
  }) as ProjectMetadata[]).filter((project) => !isUnfinishedOrArchivedProject(project));
}

/**
 * List projects in a series that `user` can open, for populating a predecessor
 * picker (#561, #986).
 * Excludes `excludeProjectId` (the project being created/edited) so it can't
 * be picked as its own predecessor.
 */
export async function listProjectsBySeries(
  seriesId: string,
  user: UserContext,
  excludeProjectId?: string
): Promise<ProjectMetadata[]> {
  const q = query(
    collection(db, PROJECTS_COLLECTION),
    where('seriesId', '==', seriesId)
  );
  const snapshot = await getDocs(q);

  return snapshot.docs
    .filter((docSnap) => docSnap.id !== excludeProjectId)
    .map((docSnap) => {
      const data = docSnap.data();
      return {
        id: docSnap.id,
        ...data,
        projectType: data.projectType || 'text-to-video',
        ownerId: data.ownerId || '',
      } as ProjectMetadata;
    })
    .filter((project) => hasProjectAccess(project, user) && !isUnfinishedOrArchivedProject(project));
}

/**
 * Update a project's metadata
 * @param projectId - The project ID
 * @param updates - The fields to update
 * @param user - Optional user context for access control
 * @throws Error if user doesn't have access
 */
export async function updateProject(
  projectId: string,
  updates: UpdateProjectInput,
  user?: UserContext
): Promise<void> {
  // Check access if user context provided
  if (user) {
    const project = await getProject(projectId);
    if (!project) {
      throw new Error('Project not found');
    }
    if (!hasProjectAccess(project, user)) {
      throw new Error('Access denied');
    }
  }

  const docRef = doc(db, PROJECTS_COLLECTION, projectId);

  await updateDoc(docRef, {
    ...updates,
    updatedAt: Timestamp.now(),
  });
}

/**
 * Update the current stage of a project
 * @param projectId - The project ID
 * @param stage - The new stage number
 * @param user - Optional user context for access control
 */
export async function updateCurrentStage(
  projectId: string,
  stage: number,
  user?: UserContext
): Promise<void> {
  await updateProject(projectId, { currentStage: stage }, user);
}

/**
 * Records that the user has navigated into a stage at least once. Uses
 * `arrayUnion` so concurrent calls (or the same stage marked twice) never
 * race or duplicate — no read-before-write needed.
 */
export async function markStageVisited(
  projectId: string,
  stage: number
): Promise<void> {
  const docRef = doc(db, PROJECTS_COLLECTION, projectId);
  await updateDoc(docRef, {
    visitedStages: arrayUnion(stage),
    updatedAt: Timestamp.now(),
  });
}

/**
 * Per-stage copy behaviour. `keepJobIds` is for documents whose job ids are provenance rather
 * than live state (Stage 35: `reviewedJobId` must still match `jobId` for the approval to
 * hold). `keepPageIds` is for comic pages (#1209): their episodes and checked panels refer to `originalPageId`.
 * `overrides` stamps fields onto the copied document after the transform.
 */
interface CopyOptions {
  keepJobIds?: boolean;
  keepPageIds?: boolean;
  overrides?: Record<string, unknown>;
}

function shouldResetCopyField(fieldName: string, { keepJobIds, keepPageIds }: CopyOptions): boolean {
  const normalized = fieldName.toLowerCase();
  if (normalized.endsWith('jobid')) return !keepJobIds;
  if (normalized === 'sessionid') return true;
  if (normalized === 'originalpageid') return !keepPageIds;
  return false;
}

function transformCopiedValue(
  value: unknown,
  sourcePrefix: string,
  destinationPrefix: string,
  options: CopyOptions
): unknown {
  if (typeof value === 'string') {
    return value.includes(sourcePrefix)
      ? value.replaceAll(sourcePrefix, destinationPrefix)
      : value;
  }

  if (Array.isArray(value)) {
    return value.map((item) => transformCopiedValue(item, sourcePrefix, destinationPrefix, options));
  }

  if (!value || typeof value !== 'object') {
    return value;
  }

  // A Firestore Timestamp is an object with seconds/nanoseconds; walking it would write back a
  // plain map and lose `toDate()`.
  if (typeof (value as { toDate?: unknown }).toDate === 'function') {
    return value;
  }

  const sourceObject = value as Record<string, unknown>;
  const transformed: Record<string, unknown> = {};

  for (const [key, nestedValue] of Object.entries(sourceObject)) {
    if (shouldResetCopyField(key, options)) {
      continue;
    }

    transformed[key] = transformCopiedValue(nestedValue, sourcePrefix, destinationPrefix, options);
  }

  return transformed;
}

async function copyDocumentIfExists(
  sourcePath: string[],
  destinationPath: string[],
  sourcePrefix: string,
  destinationPrefix: string,
  options: CopyOptions = {}
): Promise<void> {
  const sourceRef = getDocRefFromPath(sourcePath);
  const sourceSnapshot = await getDoc(sourceRef);

  if (!sourceSnapshot.exists()) {
    return;
  }

  const destinationRef = getDocRefFromPath(destinationPath);
  const sourceData = sourceSnapshot.data();
  const transformedData = transformCopiedValue(
    sourceData,
    sourcePrefix,
    destinationPrefix,
    options
  ) as Record<string, unknown>;

  await setDoc(destinationRef, { ...transformedData, ...options.overrides });
}

async function copyCollectionWithNested(
  sourcePath: string[],
  destinationPath: string[],
  sourcePrefix: string,
  destinationPrefix: string,
  copyNested?: (sourceDocPath: string[], destinationDocPath: string[]) => Promise<void>,
  options: CopyOptions = {}
): Promise<void> {
  const sourceCollectionRef = getCollectionRefFromPath(sourcePath);
  const sourceSnapshot = await getDocs(sourceCollectionRef);

  for (const sourceDoc of sourceSnapshot.docs) {
    const destinationDocPath = [...destinationPath, sourceDoc.id];
    const destinationRef = getDocRefFromPath(destinationDocPath);
    const transformedData = transformCopiedValue(
      sourceDoc.data(),
      sourcePrefix,
      destinationPrefix,
      options
    ) as Record<string, unknown>;

    await setDoc(destinationRef, { ...transformedData, ...options.overrides });

    if (copyNested) {
      await copyNested([...sourcePath, sourceDoc.id], destinationDocPath);
    }
  }
}

/**
 * A copy could not be finished. Its project document and whatever was copied are kept, marked
 * `copyStatus: 'failed'` and `archivedAt`, so it is hidden and never opened; nothing was rolled back (D-4).
 */
export class ProjectCopyIncompleteError extends Error {
  constructor(readonly copyProjectId: string, cause?: unknown) {
    super(`The copy ${copyProjectId} could not be finished; it is kept hidden for checking`);
    this.name = 'ProjectCopyIncompleteError';
    if (cause !== undefined) (this as { cause?: unknown }).cause = cause;
  }
}

function copyErrorReason(error: unknown): string {
  const text = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  return text.slice(0, 300);
}

/**
 * Mark a copy that could not be finished (D-4): `copyStatus: 'failed'`, `archivedAt` (server time) and a short
 * `copyError`. It also removes `seriesId`, in case `finalizeProjectCopy` had already set it (its write went through
 * but the read-back failed): a hidden copy must never count as an episode in the backend's series reads. No document
 * is deleted. Allowed by the Sandbox rules: an update that changes neither `ownerId` nor `rc3EndState`.
 */
export async function markProjectCopyFailed(copyProjectId: string, error: unknown): Promise<void> {
  await updateDoc(doc(db, PROJECTS_COLLECTION, copyProjectId), {
    copyStatus: 'failed',
    archivedAt: serverTimestamp(),
    copyError: copyErrorReason(error),
    seriesId: deleteField(),
    updatedAt: Timestamp.now(),
  });
}

/**
 * Finish a copy once its files are copied too: `copyStatus: 'ready'`, and only now the source's series, so an
 * unfinished copy never counts as an episode of that series (the backend reads projects by `seriesId`). Returns
 * the copy, now a valid project.
 */
export async function finalizeProjectCopy(
  copyProjectId: string,
  source: Pick<ProjectMetadata, 'seriesId'>,
  user?: UserContext
): Promise<ProjectMetadata> {
  await updateDoc(doc(db, PROJECTS_COLLECTION, copyProjectId), {
    copyStatus: 'ready',
    ...(source.seriesId ? { seriesId: source.seriesId } : {}),
    updatedAt: Timestamp.now(),
  });
  const copied = await getProject(copyProjectId, user);
  if (!copied) {
    throw new Error('Failed to fetch the finished copy');
  }
  return copied;
}

/**
 * Duplicate a project and all Firestore input/generated data.
 * S3 media copy is handled separately by the S3 service.
 *
 * The copy starts as `copyStatus: 'copying'` without a series: it is hidden and cannot be opened until the caller
 * has copied the files and called `finalizeProjectCopy`. If this function fails after creating the copy, the copy
 * is marked failed (never deleted: project deletion is unavailable, D-4) and `ProjectCopyIncompleteError` is thrown.
 */
export async function copyProject(
  sourceProjectId: string,
  newName: string,
  user?: UserContext
): Promise<ProjectMetadata> {
  const sourceProject = await getProject(sourceProjectId, user);

  if (!sourceProject) {
    throw new Error('Project not found');
  }

  const trimmedName = newName.trim();
  if (!trimmedName) {
    throw new Error('Project name is required');
  }

  const now = Timestamp.now();
  // No `seriesId` yet: `finalizeProjectCopy` sets it once the copy is complete.
  const destinationProjectData = {
    name: trimmedName,
    projectType: sourceProject.projectType,
    ownerId: sourceProject.ownerId,
    ...(sourceProject.outputLanguage ? { outputLanguage: sourceProject.outputLanguage } : {}),
    copiedFromProjectId: sourceProjectId,
    copyStatus: 'copying' as const,
    createdAt: now,
    updatedAt: now,
    currentStage: sourceProject.currentStage || 1,
  };

  const destinationProjectRef = await addDoc(collection(db, PROJECTS_COLLECTION), destinationProjectData);
  const destinationProjectId = destinationProjectRef.id;
  const sourcePrefix = getProjectPrefix(sourceProjectId);
  const destinationPrefix = getProjectPrefix(destinationProjectId);

  try {
    // Single-doc stage roots
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'chapter', 'data'],
      ['projects', destinationProjectId, 'chapter', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'idConverter', 'data'],
      ['projects', destinationProjectId, 'idConverter', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'settings', 'pipeline'],
      ['projects', destinationProjectId, 'settings', 'pipeline'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'storySplits', 'data'],
      ['projects', destinationProjectId, 'storySplits', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'characterSheet', 'settings'],
      ['projects', destinationProjectId, 'characterSheet', 'settings'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'propDesigner', 'settings'],
      ['projects', destinationProjectId, 'propDesigner', 'settings'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'bgSheet', 'settings'],
      ['projects', destinationProjectId, 'bgSheet', 'settings'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'storyboard', 'data'],
      ['projects', destinationProjectId, 'storyboard', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'storyboard', 'voicePrompts'],
      ['projects', destinationProjectId, 'storyboard', 'voicePrompts'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'storyboard', 'video'],
      ['projects', destinationProjectId, 'storyboard', 'video'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'imageGen', 'settings'],
      ['projects', destinationProjectId, 'imageGen', 'settings'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'imageSplitter', 'data'],
      ['projects', destinationProjectId, 'imageSplitter', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'panelEditor', 'data'],
      ['projects', destinationProjectId, 'panelEditor', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'i2vScript', 'data'],
      ['projects', destinationProjectId, 'i2vScript', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'i2vScript', 'voicePrompts'],
      ['projects', destinationProjectId, 'i2vScript', 'voicePrompts'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'i2vStoryboard', 'data'],
      ['projects', destinationProjectId, 'i2vStoryboard', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'i2vStoryboard', 'voicePrompts'],
      ['projects', destinationProjectId, 'i2vStoryboard', 'voicePrompts'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'i2vVideo', 'data'],
      ['projects', destinationProjectId, 'i2vVideo', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'csvVideo', 'data'],
      ['projects', destinationProjectId, 'csvVideo', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'nsfwVideo', 'data'],
      ['projects', destinationProjectId, 'nsfwVideo', 'data'],
      sourcePrefix,
      destinationPrefix
    );
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'styleConverter', 'data'],
      ['projects', destinationProjectId, 'styleConverter', 'data'],
      sourcePrefix,
      destinationPrefix
    );

    // Stage 35 (#978): approval is kept, so job ids stay. `projectId` points at the copy, and
    // `copiedFromProjectId` keeps cross-project adaptation reads from counting it twice.
    const adaptationCopyOptions: CopyOptions = {
      keepJobIds: true,
      overrides: { projectId: destinationProjectId, copiedFromProjectId: sourceProjectId },
    };
    await copyDocumentIfExists(
      ['projects', sourceProjectId, 'storyAdaptation', 'data'],
      ['projects', destinationProjectId, 'storyAdaptation', 'data'],
      sourcePrefix,
      destinationPrefix,
      adaptationCopyOptions
    );
    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'storyAdaptation', 'data', 'parts'],
      ['projects', destinationProjectId, 'storyAdaptation', 'data', 'parts'],
      sourcePrefix,
      destinationPrefix,
      undefined,
      adaptationCopyOptions
    );

    // Collections and nested collections
    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'characterSheet', 'settings', 'characters'],
      ['projects', destinationProjectId, 'characterSheet', 'settings', 'characters'],
      sourcePrefix,
      destinationPrefix,
      async (sourceCharacterPath, destinationCharacterPath) => {
        await copyCollectionWithNested(
          [...sourceCharacterPath, 'modes'],
          [...destinationCharacterPath, 'modes'],
          sourcePrefix,
          destinationPrefix
        );
      }
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'propDesigner', 'settings', 'props'],
      ['projects', destinationProjectId, 'propDesigner', 'settings', 'props'],
      sourcePrefix,
      destinationPrefix
    );
    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'propDesigner', 'settings', 'detectedIds'],
      ['projects', destinationProjectId, 'propDesigner', 'settings', 'detectedIds'],
      sourcePrefix,
      destinationPrefix
    );
    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'bgSheet', 'settings', 'backgrounds'],
      ['projects', destinationProjectId, 'bgSheet', 'settings', 'backgrounds'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'storyboard', 'data', 'scenes'],
      ['projects', destinationProjectId, 'storyboard', 'data', 'scenes'],
      sourcePrefix,
      destinationPrefix,
      async (sourceScenePath, destinationScenePath) => {
        await copyCollectionWithNested(
          [...sourceScenePath, 'clips'],
          [...destinationScenePath, 'clips'],
          sourcePrefix,
          destinationPrefix
        );
      }
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'storyboard', 'video', 'clips'],
      ['projects', destinationProjectId, 'storyboard', 'video', 'clips'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'imageGen', 'settings', 'frames'],
      ['projects', destinationProjectId, 'imageGen', 'settings', 'frames'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'imageSplitter', 'data', 'pages'],
      ['projects', destinationProjectId, 'imageSplitter', 'data', 'pages'],
      sourcePrefix,
      destinationPrefix,
      async (sourcePagePath, destinationPagePath) => {
        await copyCollectionWithNested(
          [...sourcePagePath, 'panels'],
          [...destinationPagePath, 'panels'],
          sourcePrefix,
          destinationPrefix
        );
      },
      { keepPageIds: isRc3ComicProjectType(sourceProject.projectType) }
    );

    // #1209: a comic's episodes, checked panels and panel lists sit beside the splitter's `data`.
    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'imageSplitter'],
      ['projects', destinationProjectId, 'imageSplitter'],
      sourcePrefix,
      destinationPrefix,
      async (sourceDocPath, destinationDocPath) => {
        if (sourceDocPath.at(-1) !== 'comic') return;
        await copyCollectionWithNested(
          [...sourceDocPath, 'pages'],
          [...destinationDocPath, 'pages'],
          sourcePrefix,
          destinationPrefix
        );
      }
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'panelEditor', 'data', 'panels'],
      ['projects', destinationProjectId, 'panelEditor', 'data', 'panels'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'i2vScript', 'data', 'scenes'],
      ['projects', destinationProjectId, 'i2vScript', 'data', 'scenes'],
      sourcePrefix,
      destinationPrefix,
      async (sourceScenePath, destinationScenePath) => {
        await copyCollectionWithNested(
          [...sourceScenePath, 'clips'],
          [...destinationScenePath, 'clips'],
          sourcePrefix,
          destinationPrefix
        );
      }
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'i2vStoryboard', 'data', 'assets'],
      ['projects', destinationProjectId, 'i2vStoryboard', 'data', 'assets'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'i2vStoryboard', 'data', 'scenes'],
      ['projects', destinationProjectId, 'i2vStoryboard', 'data', 'scenes'],
      sourcePrefix,
      destinationPrefix,
      async (sourceScenePath, destinationScenePath) => {
        await copyCollectionWithNested(
          [...sourceScenePath, 'clips'],
          [...destinationScenePath, 'clips'],
          sourcePrefix,
          destinationPrefix
        );
      }
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'i2vVideo', 'data', 'clips'],
      ['projects', destinationProjectId, 'i2vVideo', 'data', 'clips'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'csvVideo', 'data', 'clips'],
      ['projects', destinationProjectId, 'csvVideo', 'data', 'clips'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'nsfwVideo', 'data', 'clips'],
      ['projects', destinationProjectId, 'nsfwVideo', 'data', 'clips'],
      sourcePrefix,
      destinationPrefix
    );

    await copyCollectionWithNested(
      ['projects', sourceProjectId, 'styleConverter', 'data', 'panels'],
      ['projects', destinationProjectId, 'styleConverter', 'data', 'panels'],
      sourcePrefix,
      destinationPrefix
    );

    await updateDoc(doc(db, PROJECTS_COLLECTION, destinationProjectId), {
      updatedAt: Timestamp.now(),
    });

    const copiedProject = await getProject(destinationProjectId, user, { includeUnfinished: true });
    if (!copiedProject) {
      throw new Error('Failed to fetch copied project');
    }

    return copiedProject;
  } catch (error) {
    // Keep what was copied, hidden and marked; never delete it (D-4). If marking fails too, the copy stays
    // `copying`, which is hidden as well.
    await markProjectCopyFailed(destinationProjectId, error).catch(() => {});
    throw new ProjectCopyIncompleteError(destinationProjectId, error);
  }
}

/**
 * Helper to delete all documents in a collection
 */
async function deleteCollection(
  collectionRef: ReturnType<typeof collection>
): Promise<number> {
  const snapshot = await getDocs(collectionRef);
  const deletePromises = snapshot.docs.map((docSnapshot) => deleteDoc(docSnapshot.ref));
  await Promise.all(deletePromises);
  return snapshot.docs.length;
}

/**
 * Delete a project and all its data
 * Firestore doesn't automatically delete subcollections,
 * so we delete them manually in the correct order (deepest first)
 *
 * Structure:
 * projects/{projectId}/
 * ├── chapter/data
 * ├── settings/pipeline
 * ├── storySplits/data
 * ├── characterSheet/settings
 * ├── characterSheet/settings/characters/{charId}
 * ├── bgSheet/settings
 * ├── bgSheet/settings/backgrounds/{bgId}
 * ├── storyboard/data
 * ├── storyboard/voicePrompts
 * ├── storyboard/data/scenes/scene_{idx}
 * ├── storyboard/video
 * └── storyboard/video/clips/{clipId}
 *
 * @param projectId - The project ID
 * @param user - Optional user context for access control
 * @throws Error if user doesn't have access
 */
export async function deleteProject(projectId: string, user?: UserContext): Promise<void> {
  // D-4: nothing below may run while project deletion is unavailable (it would delete the child documents and
  // then be refused on the project document). See src/lib/projectDeletion.ts.
  assertProjectDeletionAvailable();

  // Check access if user context provided
  if (user) {
    const project = await getProject(projectId);
    if (!project) {
      throw new Error('Project not found');
    }
    if (!hasProjectAccess(project, user)) {
      throw new Error('Access denied');
    }
  }
  const projectRef = doc(db, PROJECTS_COLLECTION, projectId);

  // 1. Delete deepest nested collections first
  // Characters subcollection: characterSheet/settings/characters/*
  await deleteCollection(
    collection(db, PROJECTS_COLLECTION, projectId, 'characterSheet', 'settings', 'characters')
  ).catch(() => {});

  // Backgrounds subcollection: bgSheet/settings/backgrounds/*
  await deleteCollection(
    collection(db, PROJECTS_COLLECTION, projectId, 'bgSheet', 'settings', 'backgrounds')
  ).catch(() => {});

  // Storyboard scenes: storyboard/data/scenes/*
  await deleteCollection(
    collection(db, PROJECTS_COLLECTION, projectId, 'storyboard', 'data', 'scenes')
  ).catch(() => {});

  // Video clips: storyboard/video/clips/*
  await deleteCollection(
    collection(db, PROJECTS_COLLECTION, projectId, 'storyboard', 'video', 'clips')
  ).catch(() => {});

  // 2. Delete stage documents (with correct paths)
  const stageDocRefs = [
    doc(db, PROJECTS_COLLECTION, projectId, 'chapter', 'data'),
    doc(db, PROJECTS_COLLECTION, projectId, 'settings', 'pipeline'),
    doc(db, PROJECTS_COLLECTION, projectId, 'storySplits', 'data'),
    doc(db, PROJECTS_COLLECTION, projectId, 'characterSheet', 'settings'),
    doc(db, PROJECTS_COLLECTION, projectId, 'bgSheet', 'settings'),
    doc(db, PROJECTS_COLLECTION, projectId, 'storyboard', 'data'),
    doc(db, PROJECTS_COLLECTION, projectId, 'storyboard', 'voicePrompts'),
    doc(db, PROJECTS_COLLECTION, projectId, 'storyboard', 'video'),
  ];

  await Promise.all(
    stageDocRefs.map((docRef) =>
      deleteDoc(docRef).catch(() => {}) // Ignore errors if document doesn't exist
    )
  );

  // 3. Finally, delete the project document itself
  await deleteDoc(projectRef);
}
