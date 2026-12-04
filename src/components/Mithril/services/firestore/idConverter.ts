import { doc, getDoc, setDoc, deleteDoc, Timestamp } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import {
  BackgroundDocument,
  IdConverterDocument,
  IdConverterEntity,
  IdConverterChunk,
  LocationGlossaryDiff,
  SaveIdConverterInput,
  UpdateIdConverterInput,
} from './types';

const getIdConverterRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'idConverter', 'data');

/**
 * Get IdConverter document
 */
export async function getIdConverter(projectId: string): Promise<IdConverterDocument | null> {
  const docRef = getIdConverterRef(projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  const data = docSnap.data() as IdConverterDocument;
  return data;
}

/**
 * Save IdConverter document (creates or overwrites)
 */
export async function saveIdConverter(
  projectId: string,
  input: SaveIdConverterInput
): Promise<void> {
  const docRef = getIdConverterRef(projectId);

  const data: Record<string, unknown> = {
    fileName: input.fileName,
    // Note: originalFullText is no longer stored in Firestore (too large)
    // Text is stored in S3 and referenced via textFileUrl
    textFileUrl: input.textFileUrl || null,
    fileUri: input.fileUri || null,
    glossary: input.glossary || [],
    chunks: input.chunks || [],
    currentStep: input.currentStep || 'upload',
    uploadType: input.uploadType || null,
    generatedAt: Timestamp.now(),
  };
  if (input.glossaryJobId !== undefined) data.glossaryJobId = input.glossaryJobId;
  if (input.batchJobId !== undefined) data.batchJobId = input.batchJobId;
  if (input.sourceRevision !== undefined) {
    data.sourceRevision = input.sourceRevision;
    data.sourceAppliedAt = Timestamp.now();
  }
  if (input.previousSourceRevision !== undefined) data.previousSourceRevision = input.previousSourceRevision;
  if (input.glossaryVersion !== undefined) data.glossaryVersion = input.glossaryVersion;
  if (input.chapters !== undefined) data.chapters = input.chapters;
  // Audit N6: a loaded project file's prepared text (otherwise only the worker records it).
  if (input.convertedTextUrl !== undefined) data.convertedTextUrl = input.convertedTextUrl;
  if (input.convertedTextKey !== undefined) data.convertedTextKey = input.convertedTextKey;

  await setDoc(docRef, data);

  // Update project metadata timestamp
  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

/**
 * Update IdConverter document (partial update)
 */
export async function updateIdConverter(
  projectId: string,
  input: UpdateIdConverterInput
): Promise<void> {
  const docRef = getIdConverterRef(projectId);

  // Build update object with only defined fields
  // Note: originalFullText is no longer stored in Firestore (too large)
  // Text is stored in S3 and referenced via textFileUrl
  const updateData: Record<string, unknown> = {};
  if (input.fileName !== undefined) updateData.fileName = input.fileName;
  if (input.textFileUrl !== undefined) updateData.textFileUrl = input.textFileUrl;
  if (input.fileUri !== undefined) updateData.fileUri = input.fileUri;
  if (input.glossary !== undefined) updateData.glossary = input.glossary;
  if (input.chunks !== undefined) updateData.chunks = input.chunks;
  if (input.convertedTextUrl !== undefined) updateData.convertedTextUrl = input.convertedTextUrl;
  if (input.convertedTextKey !== undefined) updateData.convertedTextKey = input.convertedTextKey;
  if (input.currentStep !== undefined) updateData.currentStep = input.currentStep;
  if (input.uploadType !== undefined) updateData.uploadType = input.uploadType;
  if (input.glossaryJobId !== undefined) updateData.glossaryJobId = input.glossaryJobId;
  if (input.batchJobId !== undefined) updateData.batchJobId = input.batchJobId;
  if (input.batchRetryCount !== undefined) updateData.batchRetryCount = input.batchRetryCount;
  if (input.glossaryVersion !== undefined) updateData.glossaryVersion = input.glossaryVersion;
  if (input.glossaryUpdatedAt !== undefined) updateData.glossaryUpdatedAt = input.glossaryUpdatedAt;
  if (input.glossaryPrevious !== undefined) updateData.glossaryPrevious = input.glossaryPrevious;
  if (input.glossaryDiff !== undefined) updateData.glossaryDiff = input.glossaryDiff;
  if (input.chapters !== undefined) updateData.chapters = input.chapters;
  if (input.analyzedChapterIds !== undefined) updateData.analyzedChapterIds = input.analyzedChapterIds;
  if (input.analyzedUploadType !== undefined) updateData.analyzedUploadType = input.analyzedUploadType;
  if (input.convertedChapters !== undefined) updateData.convertedChapters = input.convertedChapters;
  if (input.sourceRevision !== undefined) {
    updateData.sourceRevision = input.sourceRevision;
    updateData.sourceAppliedAt = Timestamp.now();
  }
  if (input.previousSourceRevision !== undefined) updateData.previousSourceRevision = input.previousSourceRevision;
  updateData.generatedAt = Timestamp.now();


  await setDoc(docRef, updateData, { merge: true });

  // Update project metadata timestamp
  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

export interface DetectedLocation {
  id: string;
  name: string;
  description: string;
}

export type LocationLoad =
  | { status: 'ok'; locations: DetectedLocation[] }
  | { status: 'empty' }
  | { status: 'unavailable'; error: unknown };

/**
 * Single loader for the LOCATION entries a storyboard job needs from the
 * IdConverter glossary (#768 / B3-a). Previously four call sites hand-copied
 * this read with an empty `catch {}` that collapsed "no LOCATION entries" and
 * "the read threw" into the same `undefined` — indistinguishable to the job
 * that used it. Retries once on throw before reporting `unavailable`, since
 * most failures are transient blips.
 */
export async function loadDetectedLocations(projectId: string): Promise<LocationLoad> {
  const read = async (): Promise<LocationLoad> => {
    const doc = await getIdConverter(projectId);
    const locations = (doc?.glossary || [])
      .filter((entity) => entity.type === 'LOCATION')
      .flatMap((entity) =>
        entity.variants.map((variant) => ({
          id: variant.id,
          name: entity.name,
          description: variant.description,
        }))
      );
    return locations.length > 0 ? { status: 'ok', locations } : { status: 'empty' };
  };

  try {
    return await read();
  } catch {
    try {
      return await read();
    } catch (error) {
      return { status: 'unavailable', error };
    }
  }
}

const locationVariantNames = (glossary: IdConverterEntity[]): Map<string, string> => {
  const map = new Map<string, string>();
  for (const entity of glossary) {
    if (entity.type !== 'LOCATION') continue;
    for (const variant of entity.variants) {
      map.set(variant.id, entity.name);
    }
  }
  return map;
};

/**
 * LOCATION-only variant-id churn between two glossary revisions (#771 B2-b).
 *
 * A rename is inferred from the entity name alone: an id that disappeared and
 * an id that appeared under the same name are paired in array order. The
 * backend also runs a description-similarity fallback for the unpaired
 * remainder; this path only serves the revert flow, where the incoming
 * glossary is a previously-stored one, so name matching is sufficient.
 */
export function diffLocationGlossary(
  oldGlossary: IdConverterEntity[],
  newGlossary: IdConverterEntity[]
): LocationGlossaryDiff {
  const oldNames = locationVariantNames(oldGlossary);
  const newNames = locationVariantNames(newGlossary);

  const removed = [...oldNames.keys()].filter((id) => !newNames.has(id));
  const added = [...newNames.keys()].filter((id) => !oldNames.has(id));

  const addedByName = new Map<string, string[]>();
  for (const id of added) {
    const name = newNames.get(id)!;
    const bucket = addedByName.get(name);
    if (bucket) bucket.push(id);
    else addedByName.set(name, [id]);
  }

  const renamed: { from: string; to: string }[] = [];
  const pairedRemoved = new Set<string>();
  const pairedAdded = new Set<string>();
  for (const from of removed) {
    const bucket = addedByName.get(oldNames.get(from)!);
    const to = bucket?.shift();
    if (!to) continue;
    renamed.push({ from, to });
    pairedRemoved.add(from);
    pairedAdded.add(to);
  }

  return {
    added: added.filter((id) => !pairedAdded.has(id)),
    removed: removed.filter((id) => !pairedRemoved.has(id)),
    renamed,
  };
}

/**
 * Update glossary only.
 *
 * Mirrors the version/diff/history stamping the backend applies on the glossary
 * job path (#771 B2-b) so a frontend-driven glossary write — today only the
 * revert-on-regression flow — leaves downstream staleness detection intact.
 */
export async function updateIdConverterGlossary(
  projectId: string,
  glossary: IdConverterEntity[]
): Promise<void> {
  const current = await getIdConverter(projectId);
  const previous = current?.glossary || [];
  const diff = diffLocationGlossary(previous, glossary);
  const hasChurn =
    diff.added.length > 0 || diff.removed.length > 0 || diff.renamed.length > 0;

  await updateIdConverter(projectId, {
    glossary,
    glossaryVersion: (current?.glossaryVersion || 0) + 1,
    glossaryUpdatedAt: Timestamp.now(),
    ...(previous.length > 0 ? { glossaryPrevious: previous } : {}),
    ...(hasChurn ? { glossaryDiff: diff } : {}),
  });
}

/**
 * Whether a background was generated against a glossary revision that has since
 * dropped the location it was matched to (#771 B2-c). Advisory only — a stale
 * background still renders, it just gets a badge.
 */
export function isBackgroundGlossaryStale(
  glossaryDoc: Pick<IdConverterDocument, 'glossaryVersion' | 'glossaryDiff'> | null | undefined,
  background: Pick<BackgroundDocument, 'glossaryVersion' | 'matchedLocationId'>
): boolean {
  if (!glossaryDoc?.glossaryVersion || !glossaryDoc.glossaryDiff) return false;
  if (!background.matchedLocationId) return false;
  if ((background.glossaryVersion ?? 0) >= glossaryDoc.glossaryVersion) return false;
  return glossaryDoc.glossaryDiff.removed.includes(background.matchedLocationId);
}

/**
 * Update chunks only
 */
export async function updateIdConverterChunks(
  projectId: string,
  chunks: IdConverterChunk[]
): Promise<void> {
  await updateIdConverter(projectId, { chunks });
}

/**
 * Update current step
 */
export async function updateIdConverterStep(
  projectId: string,
  currentStep: IdConverterDocument['currentStep']
): Promise<void> {
  await updateIdConverter(projectId, { currentStep });
}

/**
 * Delete IdConverter document
 */
export async function deleteIdConverter(projectId: string): Promise<void> {
  const docRef = getIdConverterRef(projectId);
  await deleteDoc(docRef);
}
