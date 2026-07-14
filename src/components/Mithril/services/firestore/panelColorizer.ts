import {
  doc,
  getDoc,
  setDoc,
  deleteDoc,
  collection,
  getDocs,
  writeBatch,
  Timestamp,
} from 'firebase/firestore';

export interface CharacterRosterEntry {
  id: string;
  name: string;
  description?: string;
  referenceS3Url?: string;
  sheetS3Url?: string;
  // Transient UI state — derived from sheetS3Url presence, never persisted.
  sheetStatus?: 'idle' | 'generating' | 'ready' | 'error';
  colors?: { role: string; hex: string }[];
  // Manually added by the user (AI detection missed them). Exempt from orphan
  // pruning and preserved across re-extraction.
  custom?: boolean;
}
import { db } from '@/lib/firestore';

export interface PanelColorizerDocument {
  sessionId: string;
  targetAspectRatio: string;
  provider: string;
  globalPrompt: string;
  referenceImageRefs: string[]; // S3 URLs for reference (character sheet) images
  totalPanels: number;
  updatedAt: Timestamp;
  characterPalettes?: {
    id: string;
    name: string;
    description?: string;
    referenceS3Url?: string;
    sheetS3Url?: string;
    referenceMimeType?: string;
    colors: { role: string; hex: string }[];
    custom?: boolean;
  }[];
}

export interface PanelColorizerPanelDocument {
  id: string;
  panelIndex: number;
  fileName: string;
  originalImageRef: string;
  resultImageRef?: string;
  status: string;
  error?: string;
  timeOfDay?: string;
  characterIds?: string[]; // opt-in per-panel cast filter; never sent to backend
}

const getPanelColorizerRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'panelColorizer', 'data');

const getPanelsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'panelColorizer', 'data', 'panels');

const getPanelRef = (projectId: string, panelId: string) =>
  doc(db, 'projects', projectId, 'panelColorizer', 'data', 'panels', panelId);

export async function getPanelColorizerMeta(
  projectId: string
): Promise<PanelColorizerDocument | null> {
  const snap = await getDoc(getPanelColorizerRef(projectId));
  if (!snap.exists()) return null;
  return snap.data() as PanelColorizerDocument;
}

export async function savePanelColorizerMeta(
  projectId: string,
  data: Omit<PanelColorizerDocument, 'updatedAt'>
): Promise<void> {
  const { characterPalettes, ...rest } = data;
  // Merge-write so we never clobber sibling fields, and only write
  // characterPalettes when non-empty. The roster is co-owned with
  // CharacterDesigner (saveCharacterRoster); an early/stale save here with an
  // empty characters array must not wipe a roster written by that stage.
  await setDoc(
    getPanelColorizerRef(projectId),
    {
      ...rest,
      ...(characterPalettes && characterPalettes.length > 0 ? { characterPalettes } : {}),
      updatedAt: Timestamp.now(),
    },
    { merge: true }
  );
}

/**
 * Merge-write the character roster into panelColorizerMeta without touching other fields.
 * Safe to call from ImageSplitter before PanelColorizer is configured.
 */
export async function saveCharacterRoster(
  projectId: string,
  roster: CharacterRosterEntry[]
): Promise<void> {
  const palettes = roster.map((r) => ({
    id: r.id,
    name: r.name,
    description: r.description ?? null,
    referenceS3Url: r.referenceS3Url ?? null,
    sheetS3Url: r.sheetS3Url ?? null,
    colors: r.colors ?? [],
    custom: r.custom ?? false,
  }));
  await setDoc(
    getPanelColorizerRef(projectId),
    { characterPalettes: palettes, updatedAt: Timestamp.now() },
    { merge: true }
  );
}

export async function updateCharacterPaletteColors(
  projectId: string,
  updates: Array<{ id: string; colors: { role: string; hex: string }[] }>
): Promise<void> {
  const ref = getPanelColorizerRef(projectId);
  const snap = await getDoc(ref);
  const existing = snap.exists() ? (snap.data() as PanelColorizerDocument) : null;
  if (!existing) return;
  const updated = (existing.characterPalettes ?? []).map((p) => {
    const patch = updates.find((u) => u.id === p.id);
    return patch ? { ...p, colors: patch.colors } : p;
  });
  await setDoc(ref, { characterPalettes: updated }, { merge: true });
}

export async function updateCharacterSheetUrl(
  projectId: string,
  characterId: string,
  url: string
): Promise<void> {
  const ref = getPanelColorizerRef(projectId);
  const snap = await getDoc(ref);
  const existing = snap.exists() ? (snap.data() as PanelColorizerDocument) : null;
  if (!existing) return;
  const updated = (existing.characterPalettes ?? []).map((p) =>
    p.id === characterId ? { ...p, sheetS3Url: url } : p
  );
  await setDoc(ref, { characterPalettes: updated }, { merge: true });
}

export async function getPanelColorizerPanels(
  projectId: string
): Promise<PanelColorizerPanelDocument[]> {
  const snap = await getDocs(getPanelsCollection(projectId));
  return snap.docs
    .map((d) => ({ ...d.data(), id: d.id }) as PanelColorizerPanelDocument)
    // Order by the persisted panelIndex — the user's intended arrangement
    // (appended panels get the highest index). fileName is only a tiebreak for
    // legacy docs missing panelIndex; sorting by it alone puts newly-added
    // panels out of order (they natural-sort by their custom names).
    .sort((a, b) => {
      const ai = Number.isFinite(a.panelIndex) ? a.panelIndex : Number.MAX_SAFE_INTEGER;
      const bi = Number.isFinite(b.panelIndex) ? b.panelIndex : Number.MAX_SAFE_INTEGER;
      if (ai !== bi) return ai - bi;
      return (a.fileName ?? '').localeCompare(b.fileName ?? '', undefined, {
        numeric: true,
        sensitivity: 'base',
      });
    });
}

export async function savePanelColorizerPanel(
  projectId: string,
  panelId: string,
  data: Omit<PanelColorizerPanelDocument, 'id'>
): Promise<void> {
  await setDoc(getPanelRef(projectId, panelId), { id: panelId, ...data });
}

export async function updatePanelColorizerPanelResult(
  projectId: string,
  panelId: string,
  resultImageRef: string,
  status: string
): Promise<void> {
  await setDoc(getPanelRef(projectId, panelId), { resultImageRef, status }, { merge: true });
}

export async function updatePanelColorizerPanelStatus(
  projectId: string,
  panelId: string,
  status: string,
  error?: string
): Promise<void> {
  await setDoc(
    getPanelRef(projectId, panelId),
    { status, ...(error !== undefined ? { error } : {}) },
    { merge: true }
  );
}

export async function updatePanelColorizerPanelTags(
  projectId: string,
  panelId: string,
  characterIds: string[]
): Promise<void> {
  await setDoc(getPanelRef(projectId, panelId), { characterIds }, { merge: true });
}

export async function deletePanelColorizerPanel(
  projectId: string,
  panelId: string
): Promise<void> {
  await deleteDoc(getPanelRef(projectId, panelId));
}

export async function clearPanelColorizerData(projectId: string): Promise<void> {
  const batch = writeBatch(db);
  const panels = await getPanelColorizerPanels(projectId);
  for (const panel of panels) {
    batch.delete(getPanelRef(projectId, panel.id));
  }
  batch.delete(getPanelColorizerRef(projectId));
  await batch.commit();
}