import {
  doc,
  getDoc,
  setDoc,
  deleteDoc,
  collection,
  getDocs,
  updateDoc,
  writeBatch,
  runTransaction,
  Timestamp,
  UpdateData,
  DocumentData,
  type Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import {
  BgSheetDocument,
  BackgroundDocument,
  BackgroundAngleImage,
  BackgroundReferenceAnalysis,
  SaveBgSheetSettingsInput,
  SaveBackgroundInput,
  UpdateBackgroundInput,
} from './types';
import { listenToList, type ListCallback } from './liveList';

const getSettingsRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'bgSheet', 'settings');

const getBackgroundsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'bgSheet', 'settings', 'backgrounds');

const getBackgroundRef = (projectId: string, bgId: string) =>
  doc(db, 'projects', projectId, 'bgSheet', 'settings', 'backgrounds', bgId);

/**
 * Get background sheet settings
 */
export async function getBgSheetSettings(
  projectId: string
): Promise<BgSheetDocument | null> {
  const docRef = getSettingsRef(projectId);
  const docSnap = await getDoc(docRef);

  if (!docSnap.exists()) {
    return null;
  }

  return docSnap.data() as BgSheetDocument;
}

/**
 * Save background sheet settings
 */
export async function saveBgSheetSettings(
  projectId: string,
  input: SaveBgSheetSettingsInput
): Promise<void> {
  const docRef = getSettingsRef(projectId);

  await setDoc(docRef, {
    styleKeyword: input.styleKeyword,
    backgroundBasePrompt: input.backgroundBasePrompt,
    generatedAt: Timestamp.now(),
  });

  // Update project metadata timestamp
  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

/**
 * Get all backgrounds
 */
export async function getBackgrounds(projectId: string): Promise<BackgroundDocument[]> {
  const collectionRef = getBackgroundsCollection(projectId);
  const snapshot = await getDocs(collectionRef);

  return snapshot.docs.map((doc) => ({
    id: doc.id,
    ...doc.data(),
  })) as BackgroundDocument[];
}

/**
 * Live, read-only view of a project's backgrounds (#1000): the RC3 pages compare these to a
 * direction's `sheetPin`. Calls `onError` and leaves the last list in place if the listener dies.
 */
export function subscribeToBackgrounds(
  projectId: string,
  callback: ListCallback<BackgroundDocument>,
  onError?: (error: Error) => void
): Unsubscribe {
  return listenToList(
    getBackgroundsCollection(projectId),
    (snapshot, answered) => {
      callback(snapshot.docs.map((d) => ({ id: d.id, ...d.data() })) as BackgroundDocument[], answered);
    },
    onError
  );
}

/**
 * Reverse lookup: matchedLocationId -> reusable BackgroundDocument.
 * A doc qualifies only if it has an L_ id AND at least one generated angle —
 * an analyzed-but-never-generated sheet is not a reuse candidate. On duplicate
 * L_ id, keeps the sheet with the most filled angles (most complete).
 */
export async function getBackgroundsByLocationId(
  projectId: string
): Promise<Map<string, BackgroundDocument>> {
  const backgrounds = await getBackgrounds(projectId);
  const result = new Map<string, BackgroundDocument>();

  const filledAngleCount = (bg: BackgroundDocument) =>
    (bg.angles || []).filter((a) => a.imageRef).length;

  for (const bg of backgrounds) {
    if (!bg.matchedLocationId) continue;
    if (filledAngleCount(bg) === 0) continue;

    const existing = result.get(bg.matchedLocationId);
    if (!existing || filledAngleCount(bg) > filledAngleCount(existing)) {
      result.set(bg.matchedLocationId, bg);
    }
  }

  return result;
}

/**
 * Save a new background
 * Returns the auto-generated Firestore document ID
 */
export async function saveBackground(
  projectId: string,
  input: SaveBackgroundInput
): Promise<string> {
  const collectionRef = getBackgroundsCollection(projectId);
  const newDocRef = doc(collectionRef);

  const docData: Record<string, unknown> = {
    name: input.name,
    description: input.description,
    angles: input.angles || [],
  };

  if (input.matchedLocationId !== undefined) {
    docData.matchedLocationId = input.matchedLocationId;
  }
  if (input.locationNumber !== undefined) {
    docData.locationNumber = input.locationNumber;
  }
  if (input.glossaryVersion !== undefined) {
    docData.glossaryVersion = input.glossaryVersion;
  }

  await setDoc(newDocRef, docData);

  return newDocRef.id;
}

/**
 * Save a background with a specific ID (for imported backgrounds)
 * Creates or overwrites the document with the given ID
 */
export async function saveBackgroundWithId(
  projectId: string,
  bgId: string,
  input: SaveBackgroundInput
): Promise<void> {
  const docRef = getBackgroundRef(projectId, bgId);

  // Build document data, only including defined fields
  const docData: Record<string, unknown> = {
    name: input.name,
    description: input.description,
    angles: input.angles || [],
  };

  // Add optional reference data fields if provided
  if (input.referenceImageRef !== undefined) {
    docData.referenceImageRef = input.referenceImageRef;
  }
  if (input.referenceAnalysis !== undefined) {
    docData.referenceAnalysis = input.referenceAnalysis;
  }
  if (input.plannedPrompts !== undefined) {
    docData.plannedPrompts = input.plannedPrompts;
  }
  if (input.partIndex !== undefined) {
    docData.partIndex = input.partIndex;
  }
  if (input.matchedLocationId !== undefined) {
    docData.matchedLocationId = input.matchedLocationId;
  }
  if (input.locationNumber !== undefined) {
    docData.locationNumber = input.locationNumber;
  }
  if (input.glossaryVersion !== undefined) {
    docData.glossaryVersion = input.glossaryVersion;
  }

  await setDoc(docRef, docData);
}

/**
 * Update a background
 */
export async function updateBackground(
  projectId: string,
  bgId: string,
  updates: UpdateBackgroundInput
): Promise<void> {
  const docRef = getBackgroundRef(projectId, bgId);
  await updateDoc(docRef, updates as UpdateData<DocumentData>);
}

/**
 * Name/description fields for an angle write. These writes merge into a document
 * that usually already exists, so an omitted (or empty) name or description must
 * leave the stored one alone — writing the placeholder over it erased the visual
 * description of every background the guided flow generated. The placeholders only
 * apply when the write is what creates the document.
 */
function identityPatch(
  exists: boolean,
  bgId: string,
  bgName?: string,
  bgDescription?: string
): Record<string, string> {
  const patch: Record<string, string> = {};
  if (bgName) patch.name = bgName;
  else if (!exists) patch.name = `Background ${bgId}`;
  if (bgDescription) patch.description = bgDescription;
  else if (!exists) patch.description = '';
  return patch;
}

/**
 * Update a specific angle's image
 * Creates the background document if it doesn't exist (upsert behavior)
 *
 * Runs in a transaction because `angles` is a single array field: the update is a
 * read-modify-write of the whole array, and every angle of a background shares one
 * document. Batch generation completes several angles at once, so an unguarded
 * read-modify-write loses whichever entries were written between another caller's read
 * and its write — dropping generated images from the sheet on the next load. The
 * transaction re-runs on contention instead.
 */
export async function updateBackgroundAngleImage(
  projectId: string,
  bgId: string,
  angle: string,
  imageRef: string,
  prompt: string,
  bgName?: string,
  bgDescription?: string,
  matchedLocationId?: string | null,
  glossaryVersion?: number,
  extra?: { sheetDrawnAt?: number }
): Promise<void> {
  const docRef = getBackgroundRef(projectId, bgId);

  await runTransaction(db, async (transaction) => {
    const docSnap = await transaction.get(docRef);

    let angles: BackgroundAngleImage[] = [];
    if (docSnap.exists()) {
      const data = docSnap.data() as BackgroundDocument;
      angles = data.angles || [];
    }

    // Find and update or add the angle
    const existingIndex = angles.findIndex((a) => a.angle === angle);
    const previous = existingIndex >= 0 ? angles[existingIndex] : undefined;
    const newAngle: BackgroundAngleImage = {
      angle: angle as BackgroundAngleImage['angle'],
      imageRef,
      prompt,
    };
    // #1000: an RC3 prompt edit (basis, Korean source) and the draw stamp live on this entry
    // and must survive a redraw. The Korean source only describes the prompt it was typed for.
    if (previous?.promptBasis !== undefined) newAngle.promptBasis = previous.promptBasis;
    if (previous?.promptSourceKo !== undefined && previous.prompt === prompt) {
      newAngle.promptSourceKo = previous.promptSourceKo;
    }
    const drawnAt = extra?.sheetDrawnAt ?? previous?.sheetDrawnAt;
    if (drawnAt !== undefined) newAngle.sheetDrawnAt = drawnAt;

    if (existingIndex >= 0) {
      angles[existingIndex] = newAngle;
    } else {
      angles.push(newAngle);
    }

    const docData: Record<string, unknown> = {
      ...identityPatch(docSnap.exists(), bgId, bgName, bgDescription),
      angles,
    };
    // Undefined = "couldn't resolve yet" — leave whatever's already stored alone.
    // Only an explicit value (including null, #770 B5-d flag) overwrites it.
    if (matchedLocationId !== undefined) {
      docData.matchedLocationId = matchedLocationId;
    }
    if (glossaryVersion !== undefined) {
      docData.glossaryVersion = glossaryVersion;
    }

    // merge so the transaction creates the document when it does not exist yet
    transaction.set(docRef, docData, { merge: true });
  });
}

/**
 * Persist prompts for one or more angles without touching their images.
 *
 * `updateBackgroundAngleImage` only writes a prompt alongside an `imageRef`, so a slot
 * whose prompt was edited but never generated had no way to reach Firestore and was
 * lost on reload. This writes the prompt alone: an existing entry keeps its `imageRef`,
 * and a missing one is created with an empty `imageRef` so the prompt survives until
 * the image is generated.
 *
 * Transactional for the same reason as `updateBackgroundAngleImage` — `angles` is one
 * array field shared by every angle of the background.
 */
export async function updateBackgroundAnglePrompts(
  projectId: string,
  bgId: string,
  entries: Array<{
    angle: string;
    prompt: string;
    promptSourceKo?: string | null;
    /** #1000: description the edit was made against. `null` clears it; `undefined` leaves it. */
    promptBasis?: string | null;
  }>,
  bgName?: string,
  bgDescription?: string,
  matchedLocationId?: string | null,
  glossaryVersion?: number
): Promise<void> {
  if (entries.length === 0) return;

  const docRef = getBackgroundRef(projectId, bgId);

  await runTransaction(db, async (transaction) => {
    const docSnap = await transaction.get(docRef);

    let angles: BackgroundAngleImage[] = [];
    if (docSnap.exists()) {
      const data = docSnap.data() as BackgroundDocument;
      angles = data.angles || [];
    }

    for (const { angle, prompt, promptSourceKo, promptBasis } of entries) {
      const existingIndex = angles.findIndex((a) => a.angle === angle);
      // `undefined` is not writable to Firestore, and an explicit `null` has to
      // clear a source left by an earlier translated edit.
      const sourcePatch =
        promptSourceKo === undefined ? {} : { promptSourceKo: promptSourceKo ?? '' };
      const basisPatch =
        promptBasis === undefined || promptBasis === null ? {} : { promptBasis };
      if (existingIndex >= 0) {
        // Spread rather than replace — the generated imageRef must survive a prompt edit
        const next: BackgroundAngleImage = {
          ...angles[existingIndex],
          prompt,
          ...sourcePatch,
          ...basisPatch,
        };
        // Firestore rejects undefined, so a cleared basis is dropped from the entry.
        if (promptBasis === null) delete next.promptBasis;
        angles[existingIndex] = next;
      } else {
        angles.push({ angle, imageRef: '', prompt, ...sourcePatch, ...basisPatch });
      }
    }

    const docData: Record<string, unknown> = {
      ...identityPatch(docSnap.exists(), bgId, bgName, bgDescription),
      angles,
    };
    if (matchedLocationId !== undefined) {
      docData.matchedLocationId = matchedLocationId;
    }
    if (glossaryVersion !== undefined) {
      docData.glossaryVersion = glossaryVersion;
    }

    transaction.set(docRef, docData, { merge: true });
  });
}

/**
 * Clear all generated angle images for a background (sets angles to empty array)
 */
export async function clearBackgroundAngles(
  projectId: string,
  bgId: string
): Promise<void> {
  const docRef = getBackgroundRef(projectId, bgId);
  await updateDoc(docRef, { angles: [] });
}

/**
 * Update background reference data (master reference image, analysis, and planned prompts)
 * Creates the background document if it doesn't exist (upsert behavior)
 */
export async function updateBackgroundReferenceData(
  projectId: string,
  bgId: string,
  data: {
    referenceImageRef?: string | null;
    referenceAnalysis?: BackgroundReferenceAnalysis | null;
    plannedPrompts?: string[] | null;
  },
  bgName?: string,
  bgDescription?: string
): Promise<void> {
  const docRef = getBackgroundRef(projectId, bgId);
  const docSnap = await getDoc(docRef);

  // Build update object
  const updates: Record<string, unknown> = {};

  // Handle reference image URL
  if (data.referenceImageRef !== undefined) {
    if (data.referenceImageRef === null) {
      // To delete a field in Firestore, we need to use deleteField()
      // But with setDoc merge, we can just set it to undefined
      updates.referenceImageRef = null;
    } else {
      updates.referenceImageRef = data.referenceImageRef;
    }
  }

  // Handle reference analysis
  if (data.referenceAnalysis !== undefined) {
    if (data.referenceAnalysis === null) {
      updates.referenceAnalysis = null;
    } else {
      updates.referenceAnalysis = data.referenceAnalysis;
    }
  }

  // Handle planned prompts
  if (data.plannedPrompts !== undefined) {
    if (data.plannedPrompts === null) {
      updates.plannedPrompts = null;
    } else {
      updates.plannedPrompts = data.plannedPrompts;
    }
  }

  if (docSnap.exists()) {
    // Document exists, just update the reference data
    await setDoc(docRef, updates, { merge: true });
  } else {
    // Document doesn't exist, create it with basic info and reference data
    await setDoc(docRef, {
      name: bgName || `Background ${bgId}`,
      description: bgDescription || '',
      angles: [],
      ...updates,
    });
  }
}

/**
 * Delete a background
 */
export async function deleteBackground(
  projectId: string,
  bgId: string
): Promise<void> {
  const docRef = getBackgroundRef(projectId, bgId);
  await deleteDoc(docRef);
}

/**
 * Mark all backgrounds with at least one generated image in the given part as pushed to assets.
 * Uses a writeBatch for atomicity.
 */
export async function pushBgsToAssets(projectId: string, partIndex: number): Promise<void> {
  const bgs = await getBackgrounds(projectId);
  const toUpdate = bgs.filter(
    bg => (bg.partIndex ?? 0) === partIndex && (bg.angles.some(a => !!a.imageRef) || !!bg.referenceImageRef)
  );
  if (toUpdate.length === 0) return;

  const batch = writeBatch(db);
  for (const bg of toUpdate) {
    const docRef = getBackgroundRef(projectId, bg.id);
    // Master-only background: push the master as a single asset ("master").
    const angleImages = bg.angles.filter(a => !!a.imageRef).map(a => a.angle);
    const pushedAngles = angleImages.length > 0 ? angleImages : ["master"];
    batch.set(docRef, { pushedToAssets: true, pushedAngles }, { merge: true });
  }
  await batch.commit();
}

/**
 * Clear all background sheet data (settings + all backgrounds)
 */
export async function clearBgSheet(projectId: string): Promise<void> {
  const batch = writeBatch(db);

  // Delete all backgrounds
  const backgrounds = await getBackgrounds(projectId);
  for (const bg of backgrounds) {
    const bgRef = getBackgroundRef(projectId, bg.id);
    batch.delete(bgRef);
  }

  // Delete settings
  const settingsRef = getSettingsRef(projectId);
  batch.delete(settingsRef);

  await batch.commit();
}