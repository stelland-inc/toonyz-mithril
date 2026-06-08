import {
  doc,
  setDoc,
  collection,
  getDocs,
  Timestamp,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { WebtoonPanelState } from '../../ImageToVideo/WebtoonReframe/types';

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

export interface WebtoonReframeDocument {
  panelIndex: number;
  pageIndex: number;
  sourceImageRef: string;
  reframeJobId?: string;
  reframeStatus?: string;
  reframedImageRef?: string;
  imageUrl?: string;
  updatedAt: Timestamp;
}

/**
 * Fetch all panel reframe documents for a project.
 * Returns an array of WebtoonPanelState.
 */
export async function getWebtoonReframe(
  projectId: string
): Promise<WebtoonPanelState[]> {
  const snap = await getDocs(getWebtoonReframeCollection(projectId));
  return snap.docs.map((d) => {
    const data = d.data() as WebtoonReframeDocument;
    return {
      panelIndex: data.panelIndex,
      pageIndex: data.pageIndex,
      sourceImageRef: data.sourceImageRef,
      reframeJobId: data.reframeJobId,
      reframeStatus: data.reframeStatus,
      reframedImageRef: data.reframedImageRef,
      imageUrl: data.imageUrl,
    } satisfies WebtoonPanelState;
  });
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
