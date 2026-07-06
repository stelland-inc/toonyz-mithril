import {
  doc,
  getDoc,
  setDoc,
  Timestamp,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type {
  SfxItem,
  SfxGradient,
  SfxOuterGlow,
  SfxMotionBlur,
  SfxExtrude,
  SfxWarp,
  SliceBoundary,
} from '../../ImageToVideo/WebtoonComposer/types';
import {
  DEFAULT_SFX_GRADIENT,
  DEFAULT_SFX_OUTER_GLOW,
  DEFAULT_SFX_MOTION_BLUR,
  DEFAULT_SFX_EXTRUDE,
  DEFAULT_SFX_WARP,
} from '../../ImageToVideo/WebtoonComposer/types';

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

/**
 * Per-bubble manual override. Position is panel-relative (`relX`/`relY`,
 * fraction of the owner panel's art rect) so a bubble follows its panel when the
 * panel is moved/scaled. `x`/`y` are legacy absolute strip px (pre-relative data
 * and SFX overlays, which reuse this map).
 */
export interface WebtoonBubbleOverride {
  x?: number;
  y?: number;
  relX?: number;
  relY?: number;
  /** Legacy uniform scale multiplier; fallback for scaleX/scaleY. */
  scale?: number;
  /** Horizontal scale multiplier of the auto width. */
  scaleX?: number;
  /** Vertical scale multiplier of the auto height. */
  scaleY?: number;
}

/** Per-panel manual transform: uniform scale + free offset (strip px) + optional border. */
export interface WebtoonPanelOverride {
  scale?: number;
  offsetX?: number;
  offsetY?: number;
  borderWidth?: number;
  borderColor?: string;
  borderSides?: 'all' | 'top-bottom';
  borderTarget?: 'art' | 'content';
}

/** Serialised layout for a single panel in a saved preview (plain numbers only). */
export interface SavedPreviewLayout {
  panelIndex: number;
  baselineTop: number;
  top: number;
  blockHeight: number;
  artX: number;
  artY: number;
  artWidth: number;
  artHeight: number;
  /** Page (0-based) this panel belongs to. Coordinates are page-local. */
  pageIndex: number;
}

/** Persisted preview cache — survives refresh if the source panels/settings match. */
export interface SavedPreview {
  /** Composite signature of panels + layout settings. Mismatch → ignore cache. */
  signature: string;
  /** Serialised panel layout (numbers only; re-joined with live panels on load). */
  layouts: SavedPreviewLayout[];
  /** Slice boundaries matching the saved page images. */
  slices: SliceBoundary[];
  /** Total composed strip height in px. */
  totalHeight: number;
  /** S3 keys for each rendered preview page (index matches slice index). */
  pageUrls: string[];
}

export interface WebtoonComposerData {
  panelOrder: number[];
  /**
   * Ordered positions in `panelOrder` at which a new page begins (position 0 is
   * implicit and never stored). Range-clamping against live panelOrder happens
   * client-side when consumed.
   */
  pageBreaks: number[];
  /**
   * READ-ONLY derived flag: `true` if the raw Firestore `pageBreaks` field
   * exists as an array at all (even `[]`), `false` only for docs saved before
   * #463 shipped. Never written/persisted directly — inferred on read. Used by
   * the #467 legacy-pagination migration to decide whether to seed breaks.
   */
  pageBreaksSeeded: boolean;
  /** True once user has explicitly added/removed a break; prevents auto-re-seed of intentional empty pageBreaks. */
  pageBreaksUserEdited: boolean;
  /**
   * One-shot flag: `true` once the #465 SFX page-scoped re-anchoring migration
   * has run for this doc. Absent/false on docs saved before #465 — the loader
   * migrates SFX position from absolute `bubbleOverrides` coords onto each
   * SfxItem's `posPage/posX/posY`, then sets this so it never runs again.
   */
  sfxPageScoped: boolean;
  gutterPx: number;
  backgroundColor: string;
  /** Per-section canvas colour overrides, keyed by section index (0-based). */
  canvasSectionColors: Record<number, string>;
  perPanelPadding: number;
  webtoonWidth: number;
  maxSliceHeight: number;
  /** Editorial soft target: max panels per exported slice/page (default 5). */
  panelsPerPage: number;
  /** Manual bubble position overrides keyed by bubble id. */
  bubbleOverrides: Record<string, WebtoonBubbleOverride>;
  /** Manual panel transforms (scale + horizontal nudge) keyed by panelIndex. */
  panelOverrides: Record<number, WebtoonPanelOverride>;
  /** Ids of bubbles the user hid (excluded from compose/export). */
  hiddenBubbleIds: string[];
  /** User-authored SFX text overlays. */
  sfxItems: SfxItem[];
  slices: WebtoonSliceManifestItem[];
  /** Persisted preview-page cache; restored on load if signature matches. */
  savedPreview?: SavedPreview;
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
    pageBreaks: sanitizePageBreaks(data.pageBreaks),
    pageBreaksSeeded: Array.isArray(data.pageBreaks),
    pageBreaksUserEdited: data.pageBreaksUserEdited === true,
    sfxPageScoped: data.sfxPageScoped === true,
    gutterPx: typeof data.gutterPx === 'number' ? data.gutterPx : 0,
    backgroundColor:
      typeof data.backgroundColor === 'string' ? data.backgroundColor : '#ffffff',
    canvasSectionColors: sanitizeCanvasSectionColors(data.canvasSectionColors),
    perPanelPadding:
      typeof data.perPanelPadding === 'number' ? data.perPanelPadding : 0,
    webtoonWidth: typeof data.webtoonWidth === 'number' ? data.webtoonWidth : 800,
    maxSliceHeight:
      typeof data.maxSliceHeight === 'number' ? data.maxSliceHeight : 8000,
    panelsPerPage:
      typeof data.panelsPerPage === 'number' ? data.panelsPerPage : 5,
    bubbleOverrides: sanitizeBubbleOverrides(data.bubbleOverrides),
    panelOverrides: sanitizePanelOverrides(data.panelOverrides),
    hiddenBubbleIds: Array.isArray(data.hiddenBubbleIds)
      ? data.hiddenBubbleIds.filter((id): id is string => typeof id === 'string')
      : [],
    sfxItems: Array.isArray(data.sfxItems) ? sanitizeSfxItems(data.sfxItems) : [],
    slices: Array.isArray(data.slices) ? data.slices : [],
    savedPreview: sanitizeSavedPreview(data.savedPreview),
  };
}

function sanitizeSavedPreview(raw: unknown): SavedPreview | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const r = raw as Record<string, unknown>;
  if (typeof r.signature !== 'string' || !r.signature) return undefined;
  if (!Array.isArray(r.layouts) || !Array.isArray(r.slices) || !Array.isArray(r.pageUrls)) return undefined;
  if (typeof r.totalHeight !== 'number' || !Number.isFinite(r.totalHeight)) return undefined;
  const fin = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
  const layouts: SavedPreviewLayout[] = [];
  for (const item of r.layouts) {
    if (!item || typeof item !== 'object') return undefined;
    const l = item as Record<string, unknown>;
    if (!fin(l.panelIndex) || !fin(l.baselineTop) || !fin(l.top) || !fin(l.blockHeight) ||
        !fin(l.artX) || !fin(l.artY) || !fin(l.artWidth) || !fin(l.artHeight)) return undefined;
    layouts.push({
      panelIndex: l.panelIndex as number,
      baselineTop: l.baselineTop as number,
      top: l.top as number,
      blockHeight: l.blockHeight as number,
      artX: l.artX as number,
      artY: l.artY as number,
      artWidth: l.artWidth as number,
      artHeight: l.artHeight as number,
      pageIndex: fin(l.pageIndex) ? (l.pageIndex as number) : 0,
    });
  }
  const slices: SliceBoundary[] = [];
  for (const item of r.slices) {
    if (!item || typeof item !== 'object') return undefined;
    const s = item as Record<string, unknown>;
    if (!fin(s.index) || !fin(s.startY) || !fin(s.height) || !fin(s.baselineBottom) ||
        !fin(s.startPanel) || !fin(s.endPanel) || !fin(s.panelCount)) return undefined;
    slices.push({
      index: s.index as number,
      startY: s.startY as number,
      height: s.height as number,
      baselineBottom: s.baselineBottom as number,
      startPanel: s.startPanel as number,
      endPanel: s.endPanel as number,
      panelCount: s.panelCount as number,
      heightCapped: typeof s.heightCapped === 'boolean' ? s.heightCapped : false,
    });
  }
  const pageUrls: string[] = [];
  for (const u of r.pageUrls) {
    if (typeof u !== 'string' || !u) return undefined;
    pageUrls.push(u);
  }
  return { signature: r.signature, layouts, slices, totalHeight: r.totalHeight as number, pageUrls };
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
    const v = value as {
      x?: unknown; y?: unknown; relX?: unknown; relY?: unknown;
      scale?: unknown; scaleX?: unknown; scaleY?: unknown;
    };
    const fin = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);
    const hasAbs = fin(v.x) && fin(v.y);
    const hasRel = fin(v.relX) && fin(v.relY);
    // Keep entries that carry either an absolute or a relative position.
    if (hasAbs || hasRel) {
      const entry: WebtoonBubbleOverride = {};
      if (hasAbs) { entry.x = v.x as number; entry.y = v.y as number; }
      if (hasRel) { entry.relX = v.relX as number; entry.relY = v.relY as number; }
      if (fin(v.scale)) entry.scale = v.scale as number;
      if (fin(v.scaleX)) entry.scaleX = v.scaleX as number;
      if (fin(v.scaleY)) entry.scaleY = v.scaleY as number;
      result[id] = entry;
    }
  }
  return result;
}

/**
 * Coerce a raw Firestore value into a valid panelOverrides record. Keys are
 * panelIndex numbers (stored as Firestore map string keys); entries keep only
 * finite `scale`/`offsetX` fields. Entries with neither are dropped.
 */
function sanitizePanelOverrides(
  raw: unknown
): Record<number, WebtoonPanelOverride> {
  const result: Record<number, WebtoonPanelOverride> = {};
  if (!raw || typeof raw !== 'object') return result;
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    const idx = Number(key);
    if (!Number.isFinite(idx)) continue;
    if (!value || typeof value !== 'object') continue;
    const v = value as { scale?: unknown; offsetX?: unknown; offsetY?: unknown; borderWidth?: unknown; borderColor?: unknown; borderSides?: unknown; borderTarget?: unknown };
    const entry: WebtoonPanelOverride = {};
    if (typeof v.scale === 'number' && Number.isFinite(v.scale)) entry.scale = v.scale;
    if (typeof v.offsetX === 'number' && Number.isFinite(v.offsetX)) entry.offsetX = v.offsetX;
    if (typeof v.offsetY === 'number' && Number.isFinite(v.offsetY)) entry.offsetY = v.offsetY;
    if (typeof v.borderWidth === 'number' && Number.isFinite(v.borderWidth)) entry.borderWidth = v.borderWidth;
    if (typeof v.borderColor === 'string' && v.borderColor) entry.borderColor = v.borderColor;
    if (v.borderSides === 'all' || v.borderSides === 'top-bottom') entry.borderSides = v.borderSides;
    if (v.borderTarget === 'art' || v.borderTarget === 'content') entry.borderTarget = v.borderTarget;
    if (entry.scale !== undefined || entry.offsetX !== undefined || entry.offsetY !== undefined ||
        entry.borderWidth !== undefined || entry.borderColor !== undefined) {
      result[idx] = entry;
    }
  }
  return result;
}

/**
 * Coerce a raw Firestore value into a valid canvasSectionColors record. Keys are
 * section indices (Firestore map string keys); values must be hex/colour
 * strings. Entries with non-numeric keys or non-string colours are dropped.
 */
function sanitizeCanvasSectionColors(raw: unknown): Record<number, string> {
  const result: Record<number, string> = {};
  if (!raw || typeof raw !== 'object') return result;
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    const idx = Number(key);
    if (!Number.isFinite(idx)) continue;
    if (typeof value === 'string' && value) result[idx] = value;
  }
  return result;
}

function sanitizePageBreaks(raw: unknown): number[] {
  if (!Array.isArray(raw)) return [];
  return Array.from(
    new Set(raw.filter((v): v is number => typeof v === 'number' && Number.isInteger(v)))
  ).sort((a, b) => a - b);
}

const num = (v: unknown, f: number) => (typeof v === 'number' && Number.isFinite(v) ? v : f);
const bool = (v: unknown, f: boolean) => (typeof v === 'boolean' ? v : f);
const str = (v: unknown, f: string) => (typeof v === 'string' ? v : f);

function sanitizeGradient(raw: unknown): SfxGradient {
  const e = (raw ?? {}) as Record<string, unknown>;
  return { enabled: bool(e.enabled, DEFAULT_SFX_GRADIENT.enabled), from: str(e.from, DEFAULT_SFX_GRADIENT.from), to: str(e.to, DEFAULT_SFX_GRADIENT.to), angle: num(e.angle, DEFAULT_SFX_GRADIENT.angle) };
}
function sanitizeOuterGlow(raw: unknown): SfxOuterGlow {
  const e = (raw ?? {}) as Record<string, unknown>;
  return { enabled: bool(e.enabled, DEFAULT_SFX_OUTER_GLOW.enabled), color: str(e.color, DEFAULT_SFX_OUTER_GLOW.color), blur: num(e.blur, DEFAULT_SFX_OUTER_GLOW.blur), opacity: num(e.opacity, DEFAULT_SFX_OUTER_GLOW.opacity) };
}
function sanitizeMotionBlur(raw: unknown): SfxMotionBlur {
  const e = (raw ?? {}) as Record<string, unknown>;
  return { enabled: bool(e.enabled, DEFAULT_SFX_MOTION_BLUR.enabled), angle: num(e.angle, DEFAULT_SFX_MOTION_BLUR.angle), distance: num(e.distance, DEFAULT_SFX_MOTION_BLUR.distance), opacity: num(e.opacity, DEFAULT_SFX_MOTION_BLUR.opacity) };
}
function sanitizeExtrude(raw: unknown): SfxExtrude {
  const e = (raw ?? {}) as Record<string, unknown>;
  return { enabled: bool(e.enabled, DEFAULT_SFX_EXTRUDE.enabled), color: str(e.color, DEFAULT_SFX_EXTRUDE.color), depth: num(e.depth, DEFAULT_SFX_EXTRUDE.depth), angle: num(e.angle, DEFAULT_SFX_EXTRUDE.angle) };
}
function sanitizeWarp(raw: unknown): SfxWarp {
  const e = (raw ?? {}) as Record<string, unknown>;
  const allowed: SfxWarp['type'][] = ['none', 'arc', 'bulge', 'wave', 'ripple'];
  const type = allowed.includes(e.type as SfxWarp['type']) ? (e.type as SfxWarp['type']) : DEFAULT_SFX_WARP.type;
  const w: SfxWarp = { type, amount: num(e.amount, DEFAULT_SFX_WARP.amount) };
  if (typeof e.frequency === 'number' && Number.isFinite(e.frequency)) w.frequency = e.frequency;
  return w;
}

/**
 * Coerce a raw Firestore array into a valid SfxItem array, dropping entries
 * that are missing required fields or have wrong types. Legacy items (without
 * effect configs) load with fully-defaulted effects.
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
      const warp = sanitizeWarp(e.warp);
      const item: SfxItem = {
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
        gradient: sanitizeGradient(e.gradient),
        outerGlow: sanitizeOuterGlow(e.outerGlow),
        motionBlur: sanitizeMotionBlur(e.motionBlur),
        warp,
        extrude: sanitizeExtrude(e.extrude),
      };
      if (typeof e.width === 'number' && Number.isFinite(e.width)) item.width = e.width;
      if (typeof e.height === 'number' && Number.isFinite(e.height)) item.height = e.height;
      // Page-scoped position anchor (#465). All three must be present + finite
      // to be usable; otherwise fall back to the owner-panel-center default.
      if (
        typeof e.posPage === 'number' && Number.isFinite(e.posPage) &&
        typeof e.posX === 'number' && Number.isFinite(e.posX) &&
        typeof e.posY === 'number' && Number.isFinite(e.posY)
      ) {
        item.posPage = e.posPage;
        item.posX = e.posX;
        item.posY = e.posY;
      }
      result.push(item);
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
