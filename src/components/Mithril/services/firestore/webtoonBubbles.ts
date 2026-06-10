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
 * The backend emits bubbles in snake_case (`owner_panel_index`, `bbox_on_panel`,
 * `image_ref`, ...) while the frontend `BubbleItem` contract is camelCase. Older
 * saved docs may hold either shape, so normalize on read (and before write) so
 * consumers — notably the WebtoonComposer — always get camelCase fields.
 */
type RawBubble = Partial<BubbleItem> & {
  owner_panel_index?: number;
  bbox_on_page?: BubbleItem['bboxOnPage'];
  bbox_on_panel?: BubbleItem['bboxOnPanel'];
  image_ref?: string;
  // `kind` is identical in camel/snake — the backend emits it as-is.
  kind?: BubbleItem['kind'];
};

export function normalizeBubble(raw: RawBubble): BubbleItem {
  return {
    id: raw.id ?? '',
    ownerPanelIndex: raw.ownerPanelIndex ?? raw.owner_panel_index ?? 0,
    bboxOnPage: raw.bboxOnPage ?? raw.bbox_on_page ?? { x: 0, y: 0, w: 0, h: 0 },
    bboxOnPanel: raw.bboxOnPanel ?? raw.bbox_on_panel ?? { x: 0, y: 0, w: 0, h: 0 },
    text: raw.text ?? '',
    imageRef: raw.imageRef ?? raw.image_ref ?? '',
    kind: raw.kind ?? 'speech',
  };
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
    const data = d.data() as WebtoonBubblePageDocument & { page_index?: number };
    // The backend writes `page_index` (snake_case); the frontend writes
    // `pageIndex`. Fall back to the doc id (`page_{n}`) so either shape is read.
    let pageIndex = data.pageIndex ?? data.page_index;
    if (typeof pageIndex !== 'number') {
      const m = /^page_(\d+)$/.exec(d.id);
      if (m) pageIndex = Number(m[1]);
    }
    if (typeof pageIndex === 'number' && Array.isArray(data.bubbles)) {
      result[pageIndex] = data.bubbles.map(normalizeBubble);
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
  await setDoc(
    getBubblePageRef(projectId, pageIndex),
    {
      pageIndex,
      bubbles,
      updatedAt: Timestamp.now(),
    },
    // Merge so we don't strip backend-written fields (job_id, page_index).
    { merge: true }
  );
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
  return (data.bubbles ?? []).map(normalizeBubble);
}
