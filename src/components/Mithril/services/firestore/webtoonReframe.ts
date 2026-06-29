import {
  doc,
  setDoc,
  collection,
  getDocs,
  deleteDoc,
  Timestamp,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { WebtoonPanelState, WebtoonPlacement } from '../../ImageToVideo/WebtoonReframe/types';

// Backend writes reframe results to:
//   projects/{project_id}/webtoonReframe/panel_{page_index}_{panel_index}

const getWebtoonReframeCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'webtoonReframe');

const getWebtoonReframeDocRef = (
  projectId: string,
  pageIndex: number,
  panelIndex: number
) =>
  doc(
    db,
    'projects',
    projectId,
    'webtoonReframe',
    `panel_${pageIndex}_${panelIndex}`
  );

// Re-export so callers can import WebtoonPlacement from either location.
export type { WebtoonPlacement };

export interface WebtoonReframeDocument {
  panelIndex: number;
  pageIndex: number;
  sourceImageRef: string;
  reframeJobId?: string;
  reframeStatus?: string;
  reframedImageRef?: string;
  imageUrl?: string;
  placement?: WebtoonPlacement;
  imageW?: number;
  imageH?: number;
  /**
   * Immutable canonical scale=1.0 reframe ref + placement; re-bake source.
   * `null` is written to clear a stale snapshot when a panel is re-reframed.
   */
  baseImageRef?: string | null;
  basePlacement?: WebtoonPlacement | null;
  /** Manual art size as a fraction (0–1) of the frame width / height. */
  containScaleX?: number | null;
  containScaleY?: number | null;
  updatedAt: Timestamp;
}

/**
 * Raw shape of a reframe doc as it can exist in Firestore. The frontend writes
 * camelCase at submit time, while the backend's completion write has used
 * snake_case (`reframed_image_ref`, `image_url`, `panel_index`, ...). Read both
 * so completed panels resolve regardless of which writer last touched the doc.
 */
type WebtoonReframeRawDocument = Partial<WebtoonReframeDocument> & {
  panel_index?: number;
  page_index?: number;
  source_image_ref?: string;
  reframe_job_id?: string;
  reframe_status?: string;
  reframed_image_ref?: string;
  image_url?: string;
  // `placement` is always written camelCase by the backend; include here for clarity.
  placement?: WebtoonPlacement;
};

/**
 * Fetch all panel reframe documents for a project.
 * Returns an array of WebtoonPanelState.
 */
export async function getWebtoonReframe(
  projectId: string
): Promise<WebtoonPanelState[]> {
  const snap = await getDocs(getWebtoonReframeCollection(projectId));
  return snap.docs.map((d) => {
    const data = d.data() as WebtoonReframeRawDocument;
    const panelIndex = data.panelIndex ?? data.panel_index ?? 0;
    const pageIndex = data.pageIndex ?? data.page_index ?? 0;
    const reframedImageRef = data.reframedImageRef ?? data.reframed_image_ref;
    const imageUrl = data.imageUrl ?? data.image_url;
    // The backend only writes this doc once the reframe completes (and may omit
    // a status field), so treat the presence of a reframed result as completed
    // unless an explicit non-pending status says otherwise.
    const rawStatus = data.reframeStatus ?? data.reframe_status;
    const reframeStatus =
      reframedImageRef || imageUrl ? 'completed' : rawStatus;
    return {
      panelIndex,
      pageIndex,
      sourceImageRef: data.sourceImageRef ?? data.source_image_ref ?? '',
      reframeJobId: data.reframeJobId ?? data.reframe_job_id,
      reframeStatus,
      reframedImageRef,
      imageUrl,
      placement: data.placement,
      imageW: typeof data.imageW === 'number' ? data.imageW : undefined,
      imageH: typeof data.imageH === 'number' ? data.imageH : undefined,
      baseImageRef: data.baseImageRef ?? undefined,
      basePlacement: data.basePlacement ?? undefined,
      containScaleX:
        typeof data.containScaleX === 'number' ? data.containScaleX : undefined,
      containScaleY:
        typeof data.containScaleY === 'number' ? data.containScaleY : undefined,
    } satisfies WebtoonPanelState;
  });
}

/**
 * Delete all reframe docs for a project (used when refreshing sources).
 */
export async function deleteAllWebtoonReframes(projectId: string): Promise<void> {
  const snap = await getDocs(getWebtoonReframeCollection(projectId));
  await Promise.all(snap.docs.map((d) => deleteDoc(d.ref)));
}

/**
 * Delete a single panel's reframe doc.
 */
export async function deleteWebtoonReframe(
  projectId: string,
  pageIndex: number,
  panelIndex: number
): Promise<void> {
  const ref = getWebtoonReframeDocRef(projectId, pageIndex, panelIndex);
  await deleteDoc(ref);
}

/**
 * Persist the measured native pixel dims for a single panel, so future loads
 * can compute layout without decoding the image (measure-once write-back).
 */
export async function persistWebtoonPanelDims(
  projectId: string,
  pageIndex: number,
  panelIndex: number,
  imageW: number,
  imageH: number
): Promise<void> {
  const ref = getWebtoonReframeDocRef(projectId, pageIndex, panelIndex);
  await setDoc(ref, { imageW, imageH, updatedAt: Timestamp.now() }, { merge: true });
}

/**
 * Write a panel reframe result to Firestore.
 */
export async function saveWebtoonReframe(
  projectId: string,
  pageIndex: number,
  panelIndex: number,
  data: Partial<WebtoonReframeDocument>
): Promise<void> {
  const ref = getWebtoonReframeDocRef(projectId, pageIndex, panelIndex);
  await setDoc(
    ref,
    {
      ...data,
      pageIndex,
      panelIndex,
      updatedAt: Timestamp.now(),
    },
    { merge: true }
  );
}
