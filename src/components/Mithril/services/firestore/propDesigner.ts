import {
  doc,
  getDoc,
  setDoc,
  deleteDoc,
  collection,
  getDocs,
  onSnapshot,
  writeBatch,
  deleteField,
  Timestamp,
  type Unsubscribe,
  runTransaction
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import {
  PropDesignerDocument,
  PropDocument,
  PropContextDocument,
  DetectedIdDocument,
  SavePropDesignerSettingsInput,
  SavePropInput,
  UpdatePropInput,
  StyleProfile,
} from './types';
import { listenToList, type ListCallback } from './liveList';
import { deletePropImages } from '../s3';

// ============================================
// Document References
// ============================================

const getSettingsRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'propDesigner', 'settings');

const getPropsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'propDesigner', 'settings', 'props');

const getPropRef = (projectId: string, propId: string) =>
  doc(db, 'projects', projectId, 'propDesigner', 'settings', 'props', propId);

const getDetectedIdsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'propDesigner', 'settings', 'detectedIds');

const getDetectedIdRef = (projectId: string, detectedIdId: string) =>
  doc(db, 'projects', projectId, 'propDesigner', 'settings', 'detectedIds', detectedIdId);

// ============================================
// Settings Functions
// ============================================

/**
 * Get prop designer settings
 */
export async function getPropDesignerSettings(
  projectId: string
): Promise<PropDesignerDocument | null> {
  const docRef = getSettingsRef(projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  return docSnap.data() as PropDesignerDocument;
}

/**
 * Save prop designer settings
 */
export async function savePropDesignerSettings(
  projectId: string,
  input: SavePropDesignerSettingsInput
): Promise<void> {
  const docRef = getSettingsRef(projectId);

  const data: Record<string, unknown> = {
    styleKeyword: input.styleKeyword,
    propBasePrompt: input.propBasePrompt,
    generatedAt: Timestamp.now(),
  };

  if (input.genre !== undefined) {
    data.genre = input.genre;
  }

  await setDoc(docRef, data, { merge: true });

  // Update project metadata timestamp
  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

export async function saveStyleProfile(
  projectId: string,
  profile: Omit<StyleProfile, 'version' | 'updatedAt'>
): Promise<void> {
  const docRef = getSettingsRef(projectId);
  const existing = await getDoc(docRef);
  const currentVersion = (existing.data() as PropDesignerDocument | undefined)?.styleProfile?.version ?? 0;
  await setDoc(docRef, {
    styleProfile: {
      ...profile,
      version: currentVersion + 1,
      updatedAt: Timestamp.now(),
    }
  }, { merge: true });
}

/** #1209 E10: whether the webtoon's style was already handled, and whether the project has style images. */
export async function getComicStyleState(projectId: string): Promise<{ done: boolean; hasImages: boolean }> {
  const data = (await getDoc(getSettingsRef(projectId))).data() as PropDesignerDocument | undefined;
  return { done: Boolean(data?.comicStyleSet), hasImages: Boolean(data?.styleProfile?.anchors?.length) };
}

/**
 * #1209 E10: marks the webtoon's style as handled and, when `anchors` are given, saves them as the style images. Without
 * `force` they are saved once only, and never over images the project has, also with two tabs open. True when saved.
 */
export async function saveComicStyle(
  projectId: string,
  anchors: string[],
  styleKeyword: string,
  force: boolean
): Promise<boolean> {
  const docRef = getSettingsRef(projectId);
  return runTransaction(db, async (transaction) => {
    const data = (await transaction.get(docRef)).data() as PropDesignerDocument | undefined;
    const profile = data?.styleProfile;
    const save = anchors.length > 0 && (force || (!data?.comicStyleSet && !profile?.anchors?.length));
    transaction.set(
      docRef,
      {
        comicStyleSet: true,
        ...(save && {
          styleProfile: {
            anchors,
            styleRules: profile?.styleRules ?? '',
            styleKeyword,
            version: (profile?.version ?? 0) + 1,
            updatedAt: Timestamp.now(),
          },
        }),
      },
      { merge: true }
    );
    return save;
  });
}

export async function getStyleProfile(projectId: string): Promise<StyleProfile | null> {
  const docRef = getSettingsRef(projectId);
  const docSnap = await getDoc(docRef);
  if (!docSnap.exists()) return null;
  return (docSnap.data() as PropDesignerDocument).styleProfile ?? null;
}

// ============================================
// Prop Functions
// ============================================

/**
 * Get all props
 */
export async function getProps(projectId: string): Promise<PropDocument[]> {
  const collectionRef = getPropsCollection(projectId);
  const snapshot = await getDocs(collectionRef);

  return snapshot.docs.map((doc) => ({
    id: doc.id,
    ...doc.data(),
  })) as PropDocument[];
}

/**
 * Live view of the PD's RC3 voice picks (#1033): variant ID -> voice ID, `{}` when none. Calls
 * `onError` and leaves the last map in place if the listener dies.
 */
export function subscribeRc3Voices(
  projectId: string,
  callback: (picks: Record<string, string>) => void,
  onError?: (error: Error) => void
): Unsubscribe {
  return onSnapshot(
    getSettingsRef(projectId),
    (snapshot) => {
      const raw = snapshot.exists() ? (snapshot.data() as PropDesignerDocument).rc3Voices : undefined;
      const picks: Record<string, string> = {};
      for (const [variantId, voiceId] of Object.entries(raw ?? {})) {
        if (typeof voiceId === 'string' && voiceId) picks[variantId] = voiceId;
      }
      callback(picks);
    },
    onError
  );
}

/**
 * Pick a voice for one character variant, or go back to automatic with `null` (#1033 R2). Only
 * that variant's key is written; the other picks and the settings doc are left as they are.
 */
export async function saveRc3Voice(
  projectId: string,
  variantId: string,
  voiceId: string | null
): Promise<void> {
  await setDoc(
    getSettingsRef(projectId),
    { rc3Voices: { [variantId]: voiceId ?? deleteField() } },
    { merge: true }
  );
}

/**
 * Live, read-only view of a project's props, characters and objects alike (#1000): the RC3
 * pages compare these to a direction's `sheetPin`. Calls `onError` and leaves the last list in
 * place if the listener dies.
 */
export function subscribeToProps(
  projectId: string,
  callback: ListCallback<PropDocument>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    getPropsCollection(projectId),
    (snapshot, answered) => {
      callback(snapshot.docs.map((d) => ({ id: d.id, ...d.data() })) as PropDocument[], answered);
    },
    onError
  );
}

/**
 * Get a single prop by ID
 */
export async function getProp(
  projectId: string,
  propId: string
): Promise<PropDocument | null> {
  const docRef = getPropRef(projectId, propId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  return {
    id: docSnap.id,
    ...docSnap.data(),
  } as PropDocument;
}

/**
 * Save a new prop
 * If input.id is provided, uses that as the document ID
 * Otherwise, auto-generates a Firestore document ID
 * Returns the document ID used
 */
export async function saveProp(
  projectId: string,
  input: SavePropInput
): Promise<string> {
  const collectionRef = getPropsCollection(projectId);
  // Use provided ID or auto-generate
  const docRef = input.id
    ? doc(collectionRef, input.id)
    : doc(collectionRef);

  // Build the document data with all fields
  const data: Record<string, unknown> = {
    name: input.name,
    category: input.category,
    description: input.description || '',
    descriptionKo: input.descriptionKo || '',
    csvDescription: input.csvDescription || null,
    appearingClips: input.appearingClips || [],
    contextPrompts: input.contextPrompts || [],
    designSheetPrompt: input.designSheetPrompt || '',
    // Written unconditionally (as '' when absent) so a snapshot save clears a
    // Korean source that no longer matches the prompt, rather than leaving a
    // stale one merged in from an earlier write.
    designSheetPromptSourceKo: input.designSheetPromptSourceKo || '',
    designSheetImageRef: input.designSheetImageRef || '',
    referenceImageRef: input.referenceImageRef || '',
  };

  // Add multiple reference images if provided
  if (input.referenceImageRefs) {
    data.referenceImageRefs = input.referenceImageRefs;
  }

  // Add character metadata (Easy Mode fields)
  if (input.age !== undefined) data.age = input.age;
  if (input.gender !== undefined) data.gender = input.gender;
  if (input.genderSource !== undefined) data.genderSource = input.genderSource;
  if (input.genderEvidence !== undefined) data.genderEvidence = input.genderEvidence;
  if (input.hairColor !== undefined) data.hairColor = input.hairColor;
  if (input.hairStyle !== undefined) data.hairStyle = input.hairStyle;
  if (input.eyeColor !== undefined) data.eyeColor = input.eyeColor;
  if (input.dominantOutfitColor !== undefined) data.dominantOutfitColor = input.dominantOutfitColor;
  if (input.expression !== undefined) data.expression = input.expression;
  if (input.personality !== undefined) data.personality = input.personality;
  if (input.role !== undefined) data.role = input.role;

  // Add variant detection fields
  if (input.isVariant !== undefined) data.isVariant = input.isVariant;
  if (input.variantDetails !== undefined) data.variantDetails = input.variantDetails;
  if (input.variantVisuals !== undefined) data.variantVisuals = input.variantVisuals;

  if (input.masterCharacterId !== undefined) data.masterCharacterId = input.masterCharacterId;
  if (input.identitySheetSource !== undefined) data.identitySheetSource = input.identitySheetSource;
  if (input.descriptionBeforeMaster !== undefined) data.descriptionBeforeMaster = input.descriptionBeforeMaster;

  await setDoc(docRef, data);

  return docRef.id;
}

/**
 * Update a prop
 * Uses setDoc with merge to create the document if it doesn't exist
 */
export async function updateProp(
  projectId: string,
  propId: string,
  updates: UpdatePropInput
): Promise<void> {
  const docRef = getPropRef(projectId, propId);
  // Strip undefined values — Firestore rejects them
  const sanitized: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(updates)) {
    if (value !== undefined) {
      sanitized[key] = value;
    }
  }
  await setDoc(docRef, sanitized, { merge: true });
}

/**
 * Mark all props with a generated design sheet as pushed to assets.
 * Uses a writeBatch for atomicity.
 */
export async function pushPropsToAssets(projectId: string): Promise<void> {
  const props = await getProps(projectId);
  const toUpdate = props.filter(p => !!p.designSheetImageRef);
  if (toUpdate.length === 0) return;

  const batch = writeBatch(db);
  for (const prop of toUpdate) {
    const docRef = getPropRef(projectId, prop.id);
    batch.set(docRef, { pushedToAssets: true }, { merge: true });
  }
  await batch.commit();
}

/**
 * Update prop design sheet image.
 * Auto-pushes to the asset sidebar (pushedToAssets) since a generated sheet
 * is always an asset — no separate manual push step required.
 */
export async function updatePropDesignSheetImage(
  projectId: string,
  propId: string,
  designSheetImageRef: string,
  designSheetPrompt: string
): Promise<void> {
  await updateProp(projectId, propId, {
    designSheetImageRef,
    designSheetPrompt,
    pushedToAssets: true,
    identitySheetSource: "local",
  });
}

/**
 * Persist a settled design-sheet prompt edit together with the Korean it was
 * translated from (#803). `designSheetPromptSourceKo` is written as `''` — not
 * omitted — when the edit had no Korean source, so an earlier source is cleared
 * instead of surviving the merge and mislabelling the new prompt.
 *
 * Deliberately separate from `updatePropDesignSheetImage`: that one runs on job
 * completion and must not touch the Korean source, which the director owns.
 */
export async function updatePropDesignSheetPrompt(
  projectId: string,
  propId: string,
  designSheetPrompt: string,
  designSheetPromptSourceKo: string | null
): Promise<void> {
  await updateProp(projectId, propId, {
    designSheetPrompt,
    designSheetPromptSourceKo: designSheetPromptSourceKo ?? '',
  });
}

/**
 * Update prop reference image
 */
export async function updatePropReferenceImage(
  projectId: string,
  propId: string,
  referenceImageRef: string
): Promise<void> {
  await updateProp(projectId, propId, { referenceImageRef });
}

/**
 * Delete a prop
 */
export async function deleteProp(
  projectId: string,
  propId: string
): Promise<void> {
  const docRef = getPropRef(projectId, propId);
  await deleteDoc(docRef);
}

/**
 * Rename a prop: copies old document to new ID, deletes old document.
 * If newName is provided, updates the name field in the new document.
 */
export async function renameProp(
  projectId: string,
  oldId: string,
  newId: string,
  newName?: string
): Promise<void> {
  const oldRef = getPropRef(projectId, oldId);
  const oldSnap = await getDoc(oldRef);

  const newRef = getPropRef(projectId, newId);
  if (oldSnap.exists()) {
    const data = { ...oldSnap.data() };
    if (newName !== undefined) data.name = newName;
    await setDoc(newRef, data);
    await deleteDoc(oldRef);
  } else {
    // No Firestore doc yet — just create a stub for the new ID if a name is provided
    if (newName !== undefined) {
      await setDoc(newRef, { name: newName }, { merge: true });
    }
  }
}

// ============================================
// Detected IDs Functions
// ============================================

/**
 * Get all detected IDs
 */
export async function getDetectedIds(projectId: string): Promise<DetectedIdDocument[]> {
  const collectionRef = getDetectedIdsCollection(projectId);
  const snapshot = await getDocs(collectionRef);

  return snapshot.docs.map((doc) => ({
    id: doc.id,
    ...doc.data(),
  })) as DetectedIdDocument[];
}

/**
 * Save detected IDs (replaces all)
 */
export async function saveDetectedIds(
  projectId: string,
  detectedIds: DetectedIdDocument[]
): Promise<void> {
  const batch = writeBatch(db);

  // Delete existing detected IDs
  const existing = await getDetectedIds(projectId);
  for (const existingId of existing) {
    const docRef = getDetectedIdRef(projectId, existingId.id);
    batch.delete(docRef);
  }

  // Add new detected IDs
  for (const detectedId of detectedIds) {
    const docRef = getDetectedIdRef(projectId, detectedId.id);
    batch.set(docRef, {
      category: detectedId.category,
      clipIds: detectedId.clipIds,
      contexts: detectedId.contexts,
      occurrences: detectedId.occurrences,
    });
  }

  await batch.commit();
}

/**
 * Update a single detected ID's category
 */
export async function updateDetectedIdCategory(
  projectId: string,
  detectedIdId: string,
  category: 'character' | 'object'
): Promise<void> {
  const docRef = getDetectedIdRef(projectId, detectedIdId);
  await setDoc(docRef, { category }, { merge: true });
}

// ============================================
// Clear Functions
// ============================================

/**
 * Clear all prop designer data (settings + all props + detected IDs)
 * Also deletes all prop images from S3
 */
export async function clearPropDesigner(projectId: string): Promise<void> {
  if (process.env.NODE_ENV !== "production") {
    console.log("[clearPropDesigner] start", { projectId });
  }
  // Step 1: Delete all prop images from S3 first
  try {
    const props = await getProps(projectId);
    if (process.env.NODE_ENV !== "production") {
      console.log("[clearPropDesigner] props_to_delete", { count: props.length });
    }
    
    for (const prop of props) {
      try {
        await deletePropImages(projectId, prop.id);
      } catch (error) {
        console.warn(`[clearPropDesigner] Failed to delete S3 images for prop ${prop.id}:`, error);
      }
    }
  } catch (error) {
    console.warn("[clearPropDesigner] Error deleting prop images from S3:", error);
  }

  // Step 2: Delete Firestore documents
  const batch = writeBatch(db);
  let hasDeletes = false;

  // Delete all props - wrap in try-catch to handle BloomFilter errors on empty collections
  try {
    const props = await getProps(projectId);
    if (process.env.NODE_ENV !== "production") {
      console.log("[clearPropDesigner] firestore_props_delete", { count: props.length });
    }
    for (const prop of props) {
      const propRef = getPropRef(projectId, prop.id);
      batch.delete(propRef);
      hasDeletes = true;
    }
  } catch (error) {
    // BloomFilter errors can occur on empty/new collections - safe to ignore
    console.warn("[clearPropDesigner] Error fetching props for deletion (may be empty):", error);
  }

  // Delete all detected IDs - wrap in try-catch to handle BloomFilter errors
  try {
    const detectedIds = await getDetectedIds(projectId);
    for (const detectedId of detectedIds) {
      const detectedIdRef = getDetectedIdRef(projectId, detectedId.id);
      batch.delete(detectedIdRef);
      hasDeletes = true;
    }
  } catch (error) {
    // BloomFilter errors can occur on empty/new collections - safe to ignore
    console.warn("[clearPropDesigner] Error fetching detected IDs for deletion (may be empty):", error);
  }

  // Delete settings - always try to delete
  const settingsRef = getSettingsRef(projectId);
  batch.delete(settingsRef);
  hasDeletes = true;

  // Only commit if there are deletes to perform
  if (hasDeletes) {
    try {
      await batch.commit();
    } catch (error) {
      // If batch commit fails (e.g., no documents exist), log and continue
      console.warn("Batch commit warning:", error);
    }
  }
}
