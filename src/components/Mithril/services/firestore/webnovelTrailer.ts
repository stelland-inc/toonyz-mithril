import type { TrailerLipsync } from '../../shared/lipsyncBadge';
import {
  doc,
  getDoc,
  setDoc,
  deleteDoc,
  deleteField,
  updateDoc,
  collection,
  getDocs,
  writeBatch,
  Timestamp,
  query,
  where,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { AspectRatio, VideoPromptOrigin } from './types';

/** One previously-current video a regeneration replaced — see types.ts in
 *  WebnovelTrailer for the full rationale. Mirrored here as the Firestore
 *  document shape. */
export interface VideoHistoryEntry {
  url: string;
  s3FileName: string | null;
  createdAt: number;
}

// ============================================
// Webnovel Trailer Types
// ============================================

export interface WebnovelTrailerDocument {
  aspectRatio: AspectRatio;
  providerId?: string;
  createdAt: Timestamp;
}

export interface WebnovelTrailerClipDocument {
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  sceneTitle?: string;
  videoPrompt?: string;
  soraPrompt?: string | null;
  veoPromptOverride?: string | null;
  pixaiPrompt?: string | null;
  length?: string;
  videoApi?: string | null;
  // Legacy single image URL (kept for backward compat — equals imageUrlA on new clips)
  imageUrl?: string | null;
  // Per-variant image URLs from ImageGenerator Stage 7
  imageUrlA?: string | null;
  imageUrlB?: string | null;
  imageUrlC?: string | null;
  imageUrlD?: string | null;
  selectedVariant?: 'A' | 'B' | 'C' | 'D';
  // Shot group metadata
  shotGroup?: number;
  // Per-variant image prompts
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  // Per-variant video prompts
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  /** Who wrote the override in videoPromptX: the director or a CSV import (#987). Absent on an override = unknown. */
  videoPromptOriginA?: VideoPromptOrigin;
  videoPromptOriginB?: VideoPromptOrigin;
  videoPromptOriginC?: VideoPromptOrigin;
  videoPromptOriginD?: VideoPromptOrigin;
  // Per-variant background IDs
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  // Attention labels
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  // Video generation fields (single/legacy — tracks the last submitted job)
  videoRef?: string | null;
  jobId?: string | null;
  s3FileName?: string | null;
  status?: string;
  error?: string;
  providerId?: string;
  // Per-variant video output
  videoRefA?: string | null;
  videoRefB?: string | null;
  videoRefC?: string | null;
  videoRefD?: string | null;
  jobIdA?: string | null;
  jobIdB?: string | null;
  jobIdC?: string | null;
  jobIdD?: string | null;
  statusA?: string;
  statusB?: string;
  statusC?: string;
  statusD?: string;
  s3FileNameA?: string | null;
  s3FileNameB?: string | null;
  s3FileNameC?: string | null;
  s3FileNameD?: string | null;
  extraReferenceUrls?: string[];
  // Previous videos a regeneration replaced, most recent last.
  videoHistoryA?: VideoHistoryEntry[];
  videoHistoryB?: VideoHistoryEntry[];
  videoHistoryC?: VideoHistoryEntry[];
  videoHistoryD?: VideoHistoryEntry[];
  // Dialogue-audio embed fields (#801) — per-variant hash/audio-key cache +
  // silent-video backup so a mux rerun never destroys the original silent clip.
  dialogueAudioHashA?: string | null;
  dialogueAudioHashB?: string | null;
  dialogueAudioHashC?: string | null;
  dialogueAudioHashD?: string | null;
  dialogueAudioS3KeyA?: string | null;
  dialogueAudioS3KeyB?: string | null;
  dialogueAudioS3KeyC?: string | null;
  dialogueAudioS3KeyD?: string | null;
  silentS3FileNameA?: string | null;
  silentS3FileNameB?: string | null;
  silentS3FileNameC?: string | null;
  silentS3FileNameD?: string | null;
  // Korean source text for translate-on-save video prompt fields, keyed by
  // field name (#803).
  /** PD delivery tag for the spoken line, e.g. "[tearful]" (#1009 R6). Sent with each render. */
  dialogueDelivery?: string | null;
  /** Lip-sync outcome of each variant's last render (#1009 R3, R11). */
  lipsyncA?: TrailerLipsync | null;
  lipsyncB?: TrailerLipsync | null;
  lipsyncC?: TrailerLipsync | null;
  lipsyncD?: TrailerLipsync | null;
  promptSourceKo?: Record<string, string>;
}

/**
 * Resolves the completed, selected-variant video URL straight off a raw clip
 * document — pure/Node-safe (no browser APIs), so it works both client-side
 * (WebnovelTrailer's preview) and server-side (the trailer concat API route).
 */
export function resolveCompletedClipVideoUrl(clip: WebnovelTrailerClipDocument): string | null {
  const variant = clip.selectedVariant ?? 'A';
  const usesPerVariant = Boolean(clip.videoRefA || clip.videoRefB || clip.videoRefC || clip.videoRefD);
  const url = usesPerVariant
    ? { A: clip.videoRefA, B: clip.videoRefB, C: clip.videoRefC, D: clip.videoRefD }[variant]
    : clip.videoRef;
  const status = usesPerVariant
    ? ({ A: clip.statusA, B: clip.statusB, C: clip.statusC, D: clip.statusD }[variant] ?? clip.status)
    : clip.status;
  return status === 'completed' && url ? url : null;
}

export interface SaveWebnovelTrailerClipInput {
  clipIndex: number;
  sceneIndex: number;
  sceneTitle: string;
  videoPrompt: string;
  soraPrompt?: string | null;
  veoPromptOverride?: string | null;
  pixaiPrompt?: string | null;
  length: string;
  videoApi?: string | null;
  imageUrl?: string | null;
  imageUrlA?: string | null;
  imageUrlB?: string | null;
  imageUrlC?: string | null;
  imageUrlD?: string | null;
  selectedVariant?: 'A' | 'B' | 'C' | 'D';
  shotGroup?: number;
  partIndex?: number;
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  /** Who wrote the override in videoPromptX: the director or a CSV import (#987). Absent on an override = unknown. */
  videoPromptOriginA?: VideoPromptOrigin;
  videoPromptOriginB?: VideoPromptOrigin;
  videoPromptOriginC?: VideoPromptOrigin;
  videoPromptOriginD?: VideoPromptOrigin;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  /** PD delivery tag for the spoken line, e.g. "[tearful]" (#1009 R6). Sent with each render. */
  dialogueDelivery?: string | null;
  /** Lip-sync outcome of each variant's last render (#1009 R3, R11). */
  lipsyncA?: TrailerLipsync | null;
  lipsyncB?: TrailerLipsync | null;
  lipsyncC?: TrailerLipsync | null;
  lipsyncD?: TrailerLipsync | null;
  promptSourceKo?: Record<string, string>;
}

export interface UpdateWebnovelTrailerClipInput {
  sceneIndex?: number;
  clipIndex?: number;
  sceneTitle?: string;
  videoPrompt?: string;
  soraPrompt?: string | null;
  veoPromptOverride?: string | null;
  pixaiPrompt?: string | null;
  length?: string;
  videoApi?: string | null;
  imageUrl?: string | null;
  imageUrlA?: string | null;
  imageUrlB?: string | null;
  imageUrlC?: string | null;
  imageUrlD?: string | null;
  selectedVariant?: 'A' | 'B' | 'C' | 'D';
  shotGroup?: number;
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  /** Who wrote the override in videoPromptX: the director or a CSV import (#987). Absent on an override = unknown. */
  videoPromptOriginA?: VideoPromptOrigin;
  videoPromptOriginB?: VideoPromptOrigin;
  videoPromptOriginC?: VideoPromptOrigin;
  videoPromptOriginD?: VideoPromptOrigin;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  videoRef?: string | null;
  jobId?: string | null;
  s3FileName?: string | null;
  status?: string;
  error?: string | null;
  providerId?: string;
  // Per-variant video output
  videoRefA?: string | null;
  videoRefB?: string | null;
  videoRefC?: string | null;
  videoRefD?: string | null;
  jobIdA?: string | null;
  jobIdB?: string | null;
  jobIdC?: string | null;
  jobIdD?: string | null;
  statusA?: string;
  statusB?: string;
  statusC?: string;
  statusD?: string;
  s3FileNameA?: string | null;
  s3FileNameB?: string | null;
  s3FileNameC?: string | null;
  s3FileNameD?: string | null;
  extraReferenceUrls?: string[];
  videoHistoryA?: VideoHistoryEntry[];
  videoHistoryB?: VideoHistoryEntry[];
  videoHistoryC?: VideoHistoryEntry[];
  videoHistoryD?: VideoHistoryEntry[];
  dialogueAudioHashA?: string | null;
  dialogueAudioHashB?: string | null;
  dialogueAudioHashC?: string | null;
  dialogueAudioHashD?: string | null;
  dialogueAudioS3KeyA?: string | null;
  dialogueAudioS3KeyB?: string | null;
  dialogueAudioS3KeyC?: string | null;
  dialogueAudioS3KeyD?: string | null;
  silentS3FileNameA?: string | null;
  silentS3FileNameB?: string | null;
  silentS3FileNameC?: string | null;
  silentS3FileNameD?: string | null;
  /** PD delivery tag for the spoken line, e.g. "[tearful]" (#1009 R6). Sent with each render. */
  dialogueDelivery?: string | null;
  /** Lip-sync outcome of each variant's last render (#1009 R3, R11). */
  lipsyncA?: TrailerLipsync | null;
  lipsyncB?: TrailerLipsync | null;
  lipsyncC?: TrailerLipsync | null;
  lipsyncD?: TrailerLipsync | null;
  promptSourceKo?: Record<string, string>;
}

// ============================================
// Firestore References
// ============================================

const getWebnovelTrailerRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'webnovelTrailer', 'data');

const getWebnovelTrailerClipsCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'webnovelTrailer', 'data', 'clips');

const getWebnovelTrailerClipRef = (projectId: string, clipId: string) =>
  doc(db, 'projects', projectId, 'webnovelTrailer', 'data', 'clips', clipId);

// ============================================
// Webnovel Trailer Functions
// ============================================

export async function getWebnovelTrailerMeta(
  projectId: string
): Promise<WebnovelTrailerDocument | null> {
  const docRef = getWebnovelTrailerRef(projectId);
  const docSnap = await getDoc(docRef);
  if (!docSnap.exists()) return null;
  return docSnap.data() as WebnovelTrailerDocument;
}

export async function saveWebnovelTrailerMeta(
  projectId: string,
  aspectRatio: AspectRatio,
  providerId?: string
): Promise<void> {
  const docRef = getWebnovelTrailerRef(projectId);
  await setDoc(docRef, {
    aspectRatio,
    providerId: providerId || 'veo3',
    createdAt: Timestamp.now(),
  });

  const projectRef = doc(db, 'projects', projectId);
  await setDoc(projectRef, { updatedAt: Timestamp.now() }, { merge: true });
}

export async function getWebnovelTrailerClips(projectId: string): Promise<WebnovelTrailerClipDocument[]> {
  const collectionRef = getWebnovelTrailerClipsCollection(projectId);
  const snapshot = await getDocs(collectionRef);

  const clips = snapshot.docs.map((docSnapshot) => {
    const data = docSnapshot.data();
    const [sceneIndexStr, clipIndexStr] = docSnapshot.id.split('_');
    return {
      ...data,
      sceneIndex: data.sceneIndex ?? parseInt(sceneIndexStr, 10),
      clipIndex:  data.clipIndex  ?? parseInt(clipIndexStr,  10),
    };
  }) as WebnovelTrailerClipDocument[];

  return clips.sort((a, b) => {
    if (a.sceneIndex !== b.sceneIndex) return a.sceneIndex - b.sceneIndex;
    return a.clipIndex - b.clipIndex;
  });
}

export async function getWebnovelTrailerClipsByPart(
  projectId: string,
  partIndex: number
): Promise<WebnovelTrailerClipDocument[]> {
  const collectionRef = getWebnovelTrailerClipsCollection(projectId);
  const clipsQuery = query(collectionRef, where('partIndex', '==', partIndex));
  const snapshot = await getDocs(clipsQuery);

  const clips = snapshot.docs.map((docSnapshot) => {
    const data = docSnapshot.data();
    const idParts = docSnapshot.id.split('_');
    return {
      ...data,
      sceneIndex: data.sceneIndex ?? 0,
      clipIndex: data.clipIndex ?? parseInt(idParts[idParts.length - 1], 10),
      partIndex: data.partIndex ?? partIndex,
    };
  }) as WebnovelTrailerClipDocument[];

  return clips.sort((a, b) => {
    if (a.sceneIndex !== b.sceneIndex) return a.sceneIndex - b.sceneIndex;
    return a.clipIndex - b.clipIndex;
  });
}

export async function saveWebnovelTrailerClip(
  projectId: string,
  clipId: string,
  input: SaveWebnovelTrailerClipInput
): Promise<void> {
  const docRef = getWebnovelTrailerClipRef(projectId, clipId);
  await setDoc(docRef, {
    clipIndex:           input.clipIndex,
    sceneIndex:          input.sceneIndex,
    sceneTitle:          input.sceneTitle,
    videoPrompt:         input.videoPrompt,
    soraPrompt:          input.soraPrompt ?? null,
    veoPromptOverride:   input.veoPromptOverride ?? null,
    pixaiPrompt:         input.pixaiPrompt ?? null,
    length:              input.length,
    videoApi:            input.videoApi ?? null,
    imageUrl:            input.imageUrl ?? null,
    imageUrlA:           input.imageUrlA ?? null,
    imageUrlB:           input.imageUrlB ?? null,
    imageUrlC:           input.imageUrlC ?? null,
    imageUrlD:           input.imageUrlD ?? null,
    selectedVariant:     input.selectedVariant ?? 'A',
    shotGroup:           input.shotGroup ?? null,
    imagePromptA:        input.imagePromptA ?? null,
    imagePromptB:        input.imagePromptB ?? null,
    imagePromptC:        input.imagePromptC ?? null,
    imagePromptD:        input.imagePromptD ?? null,
    videoPromptA:        input.videoPromptA ?? null,
    videoPromptB:        input.videoPromptB ?? null,
    videoPromptC:        input.videoPromptC ?? null,
    videoPromptD:        input.videoPromptD ?? null,
    videoPromptOriginA: input.videoPromptOriginA ?? null,
    videoPromptOriginB: input.videoPromptOriginB ?? null,
    videoPromptOriginC: input.videoPromptOriginC ?? null,
    videoPromptOriginD: input.videoPromptOriginD ?? null,
    backgroundIdA:       input.backgroundIdA ?? null,
    backgroundIdB:       input.backgroundIdB ?? null,
    backgroundIdC:       input.backgroundIdC ?? null,
    backgroundIdD:       input.backgroundIdD ?? null,
    attentionDevice:     input.attentionDevice ?? null,
    attentionAction:     input.attentionAction ?? null,
    attentionExpression: input.attentionExpression ?? null,
    attentionMood:       input.attentionMood ?? null,
    videoRef:            null,
    jobId:               null,
    s3FileName:          null,
    status:              'idle',
    partIndex:           input.partIndex ?? 0,
  });
}

export async function saveWebnovelTrailerClipsBatch(
  projectId: string,
  clips: Array<{ clipId: string; input: SaveWebnovelTrailerClipInput }>
): Promise<void> {
  const MAX_WRITES_PER_BATCH = 450;

  for (let start = 0; start < clips.length; start += MAX_WRITES_PER_BATCH) {
    const batch = writeBatch(db);
    const slice = clips.slice(start, start + MAX_WRITES_PER_BATCH);

    for (const { clipId, input } of slice) {
      const docRef = getWebnovelTrailerClipRef(projectId, clipId);
      batch.set(docRef, {
        clipIndex:           input.clipIndex,
        sceneIndex:          input.sceneIndex,
        sceneTitle:          input.sceneTitle,
        videoPrompt:         input.videoPrompt,
        soraPrompt:          input.soraPrompt ?? null,
        veoPromptOverride:   input.veoPromptOverride ?? null,
        pixaiPrompt:         input.pixaiPrompt ?? null,
        length:              input.length,
        videoApi:            input.videoApi ?? null,
        imageUrl:            input.imageUrl ?? null,
        imageUrlA:           input.imageUrlA ?? null,
        imageUrlB:           input.imageUrlB ?? null,
        imageUrlC:           input.imageUrlC ?? null,
        imageUrlD:           input.imageUrlD ?? null,
        selectedVariant:     input.selectedVariant ?? 'A',
        shotGroup:           input.shotGroup ?? null,
        imagePromptA:        input.imagePromptA ?? null,
        imagePromptB:        input.imagePromptB ?? null,
        imagePromptC:        input.imagePromptC ?? null,
        imagePromptD:        input.imagePromptD ?? null,
        videoPromptA:        input.videoPromptA ?? null,
        videoPromptB:        input.videoPromptB ?? null,
        videoPromptC:        input.videoPromptC ?? null,
        videoPromptD:        input.videoPromptD ?? null,
        videoPromptOriginA: input.videoPromptOriginA ?? null,
        videoPromptOriginB: input.videoPromptOriginB ?? null,
        videoPromptOriginC: input.videoPromptOriginC ?? null,
        videoPromptOriginD: input.videoPromptOriginD ?? null,
        backgroundIdA:       input.backgroundIdA ?? null,
        backgroundIdB:       input.backgroundIdB ?? null,
        backgroundIdC:       input.backgroundIdC ?? null,
        backgroundIdD:       input.backgroundIdD ?? null,
        attentionDevice:     input.attentionDevice ?? null,
        attentionAction:     input.attentionAction ?? null,
        attentionExpression: input.attentionExpression ?? null,
        attentionMood:       input.attentionMood ?? null,
        videoRef:            null,
        jobId:               null,
        s3FileName:          null,
        status:              'idle',
        partIndex:           input.partIndex ?? 0,
      });
    }

    await batch.commit();
  }
}

export async function updateWebnovelTrailerClipStatus(
  projectId: string,
  clipId: string,
  updates: UpdateWebnovelTrailerClipInput
): Promise<void> {
  const cleanUpdates = Object.fromEntries(
    Object.entries(updates).filter(([, value]) => value !== undefined)
  );
  const docRef = getWebnovelTrailerClipRef(projectId, clipId);
  await setDoc(docRef, cleanUpdates, { merge: true });
}

/**
 * Set or clear the Korean source text for one video prompt field on a
 * webnovel trailer clip (#803). `value === null` clears the field via
 * `deleteField()` — writing `undefined` or `""` would not remove the key
 * from the `promptSourceKo` map.
 */
export async function updateWebnovelTrailerClipPromptSourceKo(
  projectId: string,
  clipId: string,
  field: string,
  value: string | null
): Promise<void> {
  const docRef = getWebnovelTrailerClipRef(projectId, clipId);
  await updateDoc(docRef, {
    [`promptSourceKo.${field}`]: value === null ? deleteField() : value,
  });
}

export async function deleteWebnovelTrailerClip(projectId: string, clipId: string): Promise<void> {
  const docRef = getWebnovelTrailerClipRef(projectId, clipId);
  await deleteDoc(docRef);
}

export async function clearWebnovelTrailer(projectId: string): Promise<void> {
  const batch = writeBatch(db);

  const clips = await getWebnovelTrailerClips(projectId);
  for (const clip of clips) {
    const clipRef = getWebnovelTrailerClipRef(projectId, `${clip.sceneIndex}_${clip.clipIndex}`);
    batch.delete(clipRef);
  }

  const metaRef = getWebnovelTrailerRef(projectId);
  batch.delete(metaRef);

  await batch.commit();
}

export async function clearWebnovelTrailerPart(
  projectId: string,
  partIndex: number
): Promise<void> {
  const batch = writeBatch(db);
  const clips = await getWebnovelTrailerClipsByPart(projectId, partIndex);

  for (const clip of clips) {
    const clipRef = getWebnovelTrailerClipRef(projectId, `${partIndex}_${clip.clipIndex}`);
    batch.delete(clipRef);
  }

  await batch.commit();
}
