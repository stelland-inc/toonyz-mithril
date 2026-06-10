import {
  doc,
  getDoc,
  setDoc,
  Timestamp,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';

// Composer settings + slice manifest are persisted to:
//   projects/{projectId}/webtoonComposer/composer

const COMPOSER_DOC_ID = 'composer';

const getWebtoonComposerDocRef = (projectId: string) =>
  doc(db, 'projects', projectId, 'webtoonComposer', COMPOSER_DOC_ID);

export interface WebtoonSliceManifestItem {
  index: number;
  url: string;
  key: string;
  width: number;
  height: number;
  startPanel: number;
  endPanel: number;
}

/** Per-bubble manual position override in absolute composed-strip pixels. */
export interface WebtoonBubbleOverride {
  x: number;
  y: number;
}

export interface WebtoonComposerData {
  panelOrder: number[];
  gutterPx: number;
  backgroundColor: string;
  perPanelPadding: number;
  webtoonWidth: number;
  maxSliceHeight: number;
  /** Manual bubble position overrides keyed by bubble id. */
  bubbleOverrides: Record<string, WebtoonBubbleOverride>;
  /** Ids of bubbles the user hid (excluded from compose/export). */
  hiddenBubbleIds: string[];
  slices: WebtoonSliceManifestItem[];
}

export interface WebtoonComposerDocument extends WebtoonComposerData {
  updatedAt: Timestamp;
}

/**
 * Fetch the composer settings + slice manifest for a project.
 * Returns null when nothing has been saved yet.
 */
export async function getWebtoonComposer(
  projectId: string
): Promise<WebtoonComposerData | null> {
  const snap = await getDoc(getWebtoonComposerDocRef(projectId));
  if (!snap.exists()) return null;
  const data = snap.data() as Partial<WebtoonComposerDocument>;
  return {
    panelOrder: Array.isArray(data.panelOrder) ? data.panelOrder : [],
    gutterPx: typeof data.gutterPx === 'number' ? data.gutterPx : 0,
    backgroundColor:
      typeof data.backgroundColor === 'string' ? data.backgroundColor : '#ffffff',
    perPanelPadding:
      typeof data.perPanelPadding === 'number' ? data.perPanelPadding : 0,
    webtoonWidth: typeof data.webtoonWidth === 'number' ? data.webtoonWidth : 800,
    maxSliceHeight:
      typeof data.maxSliceHeight === 'number' ? data.maxSliceHeight : 1280,
    bubbleOverrides: sanitizeBubbleOverrides(data.bubbleOverrides),
    hiddenBubbleIds: Array.isArray(data.hiddenBubbleIds)
      ? data.hiddenBubbleIds.filter((id): id is string => typeof id === 'string')
      : [],
    slices: Array.isArray(data.slices) ? data.slices : [],
  };
}

/**
 * Coerce a raw Firestore value into a valid bubbleOverrides record, dropping
 * any entries with non-finite/undefined coordinates.
 */
function sanitizeBubbleOverrides(
  raw: unknown
): Record<string, WebtoonBubbleOverride> {
  const result: Record<string, WebtoonBubbleOverride> = {};
  if (!raw || typeof raw !== 'object') return result;
  for (const [id, value] of Object.entries(raw as Record<string, unknown>)) {
    if (!value || typeof value !== 'object') continue;
    const v = value as { x?: unknown; y?: unknown };
    if (
      typeof v.x === 'number' &&
      Number.isFinite(v.x) &&
      typeof v.y === 'number' &&
      Number.isFinite(v.y)
    ) {
      result[id] = { x: v.x, y: v.y };
    }
  }
  return result;
}

/**
 * Persist composer settings + slice manifest for a project.
 */
export async function saveWebtoonComposer(
  projectId: string,
  data: Partial<WebtoonComposerData>
): Promise<void> {
  await setDoc(
    getWebtoonComposerDocRef(projectId),
    {
      ...data,
      updatedAt: Timestamp.now(),
    },
    { merge: true }
  );
}
