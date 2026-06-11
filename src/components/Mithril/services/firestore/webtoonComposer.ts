import {
  doc,
  getDoc,
  setDoc,
  Timestamp,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { SfxItem } from '../../ImageToVideo/WebtoonComposer/types';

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
  /** User-authored SFX text overlays. */
  sfxItems: SfxItem[];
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
    sfxItems: Array.isArray(data.sfxItems) ? sanitizeSfxItems(data.sfxItems) : [],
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
 * Coerce a raw Firestore array into a valid SfxItem array, dropping entries
 * that are missing required fields or have wrong types.
 */
function sanitizeSfxItems(raw: unknown[]): SfxItem[] {
  const result: SfxItem[] = [];
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue;
    const e = entry as Record<string, unknown>;
    if (
      typeof e.id === 'string' &&
      typeof e.text === 'string' &&
      typeof e.fontFamily === 'string' &&
      typeof e.ownerPanelIndex === 'number' &&
      typeof e.fontSize === 'number' &&
      typeof e.strokeWidth === 'number' &&
      typeof e.color === 'string' &&
      typeof e.strokeColor === 'string' &&
      typeof e.rotation === 'number' &&
      typeof e.skewX === 'number'
    ) {
      result.push({
        id: e.id,
        text: e.text,
        fontFamily: e.fontFamily,
        ownerPanelIndex: e.ownerPanelIndex,
        fontSize: e.fontSize,
        strokeWidth: e.strokeWidth,
        color: e.color,
        strokeColor: e.strokeColor,
        rotation: e.rotation,
        skewX: e.skewX,
      });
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
