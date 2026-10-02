import { collection, deleteDoc, doc, getDocs, setDoc } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * "IP -> Video" workspace data: one document per video card, under
 * `projects/{projectId}/ipVideoClips/{clipId}`. A card keeps its own prompt, model settings,
 * characters and reference images, plus the history of videos generated from it.
 */

export type IpVideoStatus = 'pending' | 'generating' | 'completed' | 'failed';

export interface IpVideoHistoryEntry {
  jobId: string;
  status: IpVideoStatus;
  videoUrl: string | null;
  error?: string | null;
  createdAt: number;
  /** What this run was generated with (the card's settings change between runs). */
  prompt: string;
  providerId: string;
  duration: number;
  aspectRatio: '16:9' | '9:16';
}

export interface IpVideoClipDocument {
  id: string;
  /**
   * Stable number that addresses this card's jobs in the job queue (`clipIndex` of every job
   * submitted from it). Never reused or renumbered, unlike `order`.
   */
  seq: number;
  /** Position in the list (cards can be reordered / deleted). */
  order: number;
  prompt: string;
  providerId: string;
  duration: number | null;
  aspectRatio: '16:9' | '9:16';
  /** Characters picked from the dropdown (the prompt's `@Name` mentions are resolved separately). */
  characterIds: string[];
  /** Uploaded reference images (S3 URLs). */
  referenceImageUrls: string[];
  history: IpVideoHistoryEntry[];
  /** Which history entry the player shows; null = the latest. */
  selectedJobId: string | null;
  createdAt: number;
  updatedAt: number;
}

const clipsCollection = (projectId: string) => collection(db, 'projects', projectId, 'ipVideoClips');
const clipRef = (projectId: string, clipId: string) => doc(db, 'projects', projectId, 'ipVideoClips', clipId);

export async function listIpVideoClips(projectId: string): Promise<IpVideoClipDocument[]> {
  const snapshot = await getDocs(clipsCollection(projectId));
  return snapshot.docs
    .map((d) => ({ id: d.id, ...(d.data() as Omit<IpVideoClipDocument, 'id'>) }))
    .sort((a, b) => a.order - b.order || a.seq - b.seq);
}

export async function saveIpVideoClip(projectId: string, clip: IpVideoClipDocument): Promise<void> {
  // Firestore rejects `undefined` field values; the JSON round trip drops them.
  const data = JSON.parse(JSON.stringify({ ...clip, updatedAt: Date.now() })) as IpVideoClipDocument;
  await setDoc(clipRef(projectId, clip.id), data, { merge: false });
}

export async function deleteIpVideoClip(projectId: string, clipId: string): Promise<void> {
  await deleteDoc(clipRef(projectId, clipId));
}
