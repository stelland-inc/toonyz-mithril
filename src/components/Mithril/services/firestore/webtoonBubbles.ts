import {
  doc,
  getDoc,
  setDoc,
  collection,
  getDocs,
  Timestamp,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { BubbleItem } from '../../ImageToVideo/WebtoonReframe/types';

// Backend writes bubble metadata to:
//   projects/{project_id}/webtoon/bubbles/pages/page_{page_index}

const getBubblePagesCollection = (projectId: string) =>
  collection(db, 'projects', projectId, 'webtoon', 'bubbles', 'pages');

const getBubblePageRef = (projectId: string, pageIndex: number) =>
  doc(db, 'projects', projectId, 'webtoon', 'bubbles', 'pages', `page_${pageIndex}`);

export interface WebtoonBubblePageDocument {
  pageIndex: number;
  bubbles: BubbleItem[];
  updatedAt: Timestamp;
}

/**
 * Get all page bubble documents for a project.
 * Returns a record keyed by page index.
 */
export async function getWebtoonBubbles(
  projectId: string
): Promise<Record<number, BubbleItem[]>> {
  const snap = await getDocs(getBubblePagesCollection(projectId));
  const result: Record<number, BubbleItem[]> = {};
  snap.docs.forEach((d) => {
    const data = d.data() as WebtoonBubblePageDocument;
    if (typeof data.pageIndex === 'number' && Array.isArray(data.bubbles)) {
      result[data.pageIndex] = data.bubbles;
    }
  });
  return result;
}

/**
 * Write a page's bubbles to Firestore.
 */
export async function saveWebtoonBubbles(
  projectId: string,
  pageIndex: number,
  bubbles: BubbleItem[]
): Promise<void> {
  await setDoc(getBubblePageRef(projectId, pageIndex), {
    pageIndex,
    bubbles,
    updatedAt: Timestamp.now(),
  });
}

/**
 * Get bubbles for a single page.
 */
export async function getWebtoonBubblesForPage(
  projectId: string,
  pageIndex: number
): Promise<BubbleItem[]> {
  const snap = await getDoc(getBubblePageRef(projectId, pageIndex));
  if (!snap.exists()) return [];
  const data = snap.data() as WebtoonBubblePageDocument;
  return data.bubbles ?? [];
}
