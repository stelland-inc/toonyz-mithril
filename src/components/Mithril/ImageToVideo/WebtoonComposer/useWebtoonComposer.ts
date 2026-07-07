import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import JSZip from 'jszip';
import { useWebtoonComposerHistory } from './historyReducer';
import { normalizePageBreaks, initialState } from './reducer';
import type {
  BubbleOverlay,
  BubblePositionOverride,
  BubbleRect,
  ComposerPanel,
  OriginalPageReference,
  PanelOverlay,
  PanelTransformOverride,
  SfxItem,
  SliceBoundary,
  WebtoonSliceManifestItem,
} from './types';
import type { BubbleItem, WebtoonPanelState, WebtoonPlacement } from '../WebtoonReframe/types';
import {
  getWebtoonReframe,
  persistWebtoonPanelDims,
} from '../../services/firestore/webtoonReframe';
import { getWebtoonBubbles, saveWebtoonBubbles } from '../../services/firestore/webtoonBubbles';
import { getMangaPages, getMangaPanels } from '../../services/firestore/imageSplitter';
import { getPanelColorizerPanels } from '../../services/firestore/panelColorizer';
import type { MangaPanelDocument } from '../../services/firestore/types';
import {
  getWebtoonComposer,
  saveWebtoonComposer,
} from '../../services/firestore/webtoonComposer';
import type { SavedPreviewLayout } from '../../services/firestore/webtoonComposer';
import {
  uploadWebtoonSliceImage,
  uploadWebtoonPreviewPageImage,
  deleteWebtoonPreviewPageImage,
  resolveS3Url,
} from '../../services/s3/images';
import {
  applySfxTransform,
  getSfxRaster,
  resolveWarpedSfxBox,
  invalidateSfxRaster,
  clearSfxRasterCache,
} from './sfxRenderer';

interface UseWebtoonComposerOptions {
  projectId: string;
}

/** Browser canvas dimension cap; keep a safety margin below 32k. */
const MAX_CANVAS_DIMENSION = 16000;

/**
 * Fixed empty (background-filled) band appended to the bottom of every page so
 * pages don't feel tightly packed. Baked into each slice's rendered height, so
 * it flows through the canvas size, the preview container, and the saved slices
 * without affecting page membership (which is keyed off baseline geometry).
 */
const PAGE_BOTTOM_PADDING_PX = 200;

/**
 * Resolve a stored image reference (raw S3 key OR absolute URL) to a CORS-safe
 * proxy URL suitable for loading into a canvas without tainting it.
 * Raw keys are first promoted to an absolute CDN URL via resolveS3Url, then
 * routed through the S3 proxy (which sets permissive CORS headers).
 */
function toProxyUrl(ref: string): string {
  const absolute = resolveS3Url(ref);
  return absolute.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(absolute)}`
    : absolute;
}

/**
 * Reduce an image reference to its stable S3 key (path), so refs that point at
 * the same object compare equal regardless of host. The same panel image is
 * stored on manga panels as an S3-host URL but on colorizer panels as a
 * CloudFront-host URL; both share the same `/{key}` pathname. Raw keys (no
 * host) are returned with any leading slash stripped.
 */
function canonicalizeImageRef(ref: string): string {
  if (!ref) return ref;
  try {
    const u = new URL(ref);
    return decodeURIComponent(u.pathname.replace(/^\/+/, ''));
  } catch {
    return ref.replace(/^\/+/, '');
  }
}

/**
 * Stable per-panel join key shared by a manga-panel ref and its colorizer
 * `originalImageRef`, which point at the same panel image but differ by host AND
 * by a content-hash suffix the colorizer appends on re-upload, e.g.
 *   manga:     mithril/{proj}/i2v/panels/0_0.webp
 *   colorizer: mithril/{proj}/i2v/panels/0_0_f87dee12.webp
 * Canonicalize to the host-less key, drop the extension, then strip a trailing
 * `_<hex>` hash segment so both collapse to `mithril/{proj}/i2v/panels/0_0`.
 */
function panelJoinKey(ref: string): string {
  return canonicalizeImageRef(ref)
    .replace(/\.[^./]+$/, '')
    .replace(/_[0-9a-f]{6,}$/i, '');
}

/** Trigger a browser download of a blob, always revoking the object URL. */
function triggerBlobDownload(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob);
  try {
    const a = document.createElement('a');
    a.href = objectUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

/** Load an image with crossOrigin set so the canvas does not become tainted. */
function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load image: ${src}`));
    img.src = src;
  });
}

// ── Content-aware border trim ────────────────────────────────────────────────
// Tunables for `computeContentBounds`. Not exposed in the UI by design — adjust
// the constants here. `CONTENT_TRIM_WHITE_LUMA`: a pixel at/above this luminance
// (0–255) counts as trimmable white background. `CONTENT_TRIM_MIN_COVERAGE`: a
// row/column must carry at least this FRACTION of content pixels to count as an
// edge, so stray specks / scan-dust in the margin can't inflate the box.
const CONTENT_TRIM_WHITE_LUMA = 245;
const CONTENT_TRIM_MIN_COVERAGE = 0.02;

/**
 * Bounding box (natural px) of the non-white, non-transparent content inside an
 * image, trimming uniform white margins. Returns the FULL image rect when no
 * white margin is found (dark / full-bleed art) or on any failure — so the
 * 'content' border degrades to the 'art' border instead of vanishing.
 * Deterministic per image; callers memoize by imageRef.
 */
function computeContentBounds(
  img: HTMLImageElement
): { x: number; y: number; w: number; h: number } {
  const w = img.naturalWidth || img.width;
  const h = img.naturalHeight || img.height;
  const full = { x: 0, y: 0, w, h };
  if (w <= 0 || h <= 0) return full;
  try {
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    if (!ctx) return full;
    ctx.drawImage(img, 0, 0, w, h);
    const { data } = ctx.getImageData(0, 0, w, h);
    // Count content pixels per row/column, then trim from each edge inward until
    // a row/column carries enough content to be a real boundary.
    const rowCount = new Int32Array(h);
    const colCount = new Int32Array(w);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const i = (y * w + x) * 4;
        if (data[i + 3] === 0) continue; // transparent → background
        const luma = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
        if (luma >= CONTENT_TRIM_WHITE_LUMA) continue; // white → background
        rowCount[y]++;
        colCount[x]++;
      }
    }
    const minRow = Math.max(1, Math.floor(w * CONTENT_TRIM_MIN_COVERAGE));
    const minCol = Math.max(1, Math.floor(h * CONTENT_TRIM_MIN_COVERAGE));
    let top = 0;
    while (top < h && rowCount[top] < minRow) top++;
    let bottom = h - 1;
    while (bottom > top && rowCount[bottom] < minRow) bottom--;
    let left = 0;
    while (left < w && colCount[left] < minCol) left++;
    let right = w - 1;
    while (right > left && colCount[right] < minCol) right--;
    // No content found (e.g. a blank panel) → keep the full rect.
    if (right <= left || bottom <= top) return full;
    return { x: left, y: top, w: right - left + 1, h: bottom - top + 1 };
  } catch {
    return full;
  }
}

/** Preload SFX fonts so canvas text renders correctly. */
async function preloadSfxFonts(sfxItems: SfxItem[]): Promise<void> {
  const needed = [...new Set(sfxItems.map((s) => `${s.fontSize}px ${s.fontFamily}`))];
  await Promise.all(needed.map((spec) => document.fonts.load(spec).catch(() => {})));
}

/**
 * Build the set of image refs (panels + visible bubbles) belonging to a single
 * slice. Used by the lazy-decode path so `ensureImages` only fetches what the
 * current page needs before first paint.
 */
function refsForSlice(
  layouts: PanelLayout[],
  boundary: SliceBoundary,
  hidden: Set<string>
): Set<string> {
  const refs = new Set<string>();
  let collecting = false;
  for (const layout of layouts) {
    if (layout.panel.panelIndex === boundary.startPanel) collecting = true;
    if (collecting) {
      refs.add(layout.panel.imageRef);
      for (const bubble of layout.panel.bubbles) {
        if (!hidden.has(bubble.id) && bubble.imageRef) refs.add(bubble.imageRef);
      }
      if (layout.panel.panelIndex === boundary.endPanel) break;
    }
  }
  return refs;
}

/**
 * Map a bubble's `bboxOnPanel` (original-panel-local pixels) into the
 * reframed output image coordinate space using the backend-provided placement.
 *
 * The reframed image is `targetWidth × targetHeight`. The original panel art
 * was placed at `(offsetX, offsetY)` scaled to `scaledWidth × scaledHeight`.
 * `origWidth/origHeight` is the source panel's native pixel size.
 *
 * Returns the bubble rect in reframed-output pixels (not strip pixels).
 */
export function mapBboxToOutput(
  bbox: { x: number; y: number; w: number; h: number },
  placement: WebtoonPlacement
): { x: number; y: number; w: number; h: number } {
  const { offsetX, offsetY, scaledWidth, scaledHeight, origWidth, origHeight } = placement;
  const scaleX = scaledWidth / Math.max(1, origWidth);
  const scaleY = scaledHeight / Math.max(1, origHeight);
  return {
    x: offsetX + bbox.x * scaleX,
    y: offsetY + bbox.y * scaleY,
    w: bbox.w * scaleX,
    h: bbox.h * scaleY,
  };
}

/**
 * The drawn rectangle of one panel inside the composed strip.
 * x/contentWidth describe the art region inside the padding.
 */
interface PanelLayout {
  panel: ComposerPanel;
  /** Stacked baseline top (ignoring manual offsetY) in strip px. Page slicing
   *  keys off this so dragging a panel never reflows page geometry. */
  baselineTop: number;
  /** Top Y of the panel block (including top padding) in strip px. */
  top: number;
  /** Total height of the panel block (padding + drawn art) in strip px. */
  blockHeight: number;
  /** Drawn art rect within the strip. */
  artX: number;
  artY: number;
  artWidth: number;
  artHeight: number;
  /** Which page (0-based) this panel belongs to. baselineTop/top/artY are
   *  page-local: origin 0 at the start of this page. */
  pageIndex: number;
}

/**
 * Pure page-local layout computation. Takes explicit inputs (rather than reading
 * from a hook ref) so it can be run mid-`load()` — before the loaded state has
 * committed — for the #467 legacy-pagination migration. `computeLayout` (below)
 * is a thin wrapper that feeds it `stateRef.current`.
 *
 * Each panel is scaled to fit (webtoonWidth - 2*padding), preserving aspect. A
 * gutter is inserted between panels. `pageBreaks` positions reset the vertical
 * cursor so each page's geometry is page-local (origin 0).
 */
function buildLayouts(
  panels: ComposerPanel[],
  panelOrder: number[],
  opts: {
    webtoonWidth: number;
    perPanelPadding: number;
    gutterPx: number;
    panelOverrides: Record<number, PanelTransformOverride>;
    pageBreaks: number[];
  },
  imageCache: Map<string, HTMLImageElement>
): { layouts: PanelLayout[]; totalHeight: number } {
  const { webtoonWidth, perPanelPadding, gutterPx, panelOverrides, pageBreaks } = opts;

  const ordered = panelOrder
    .map((idx) => panels.find((p) => p.panelIndex === idx))
    .filter((p): p is ComposerPanel => p !== undefined);

  // Page boundaries are positions in the ordered-panel index space. A break at
  // position k means ordered[k] starts a new page. Normalize defensively so a
  // stale/corrupt pageBreaks value can't produce out-of-range cuts.
  const breakSet = new Set(normalizePageBreaks(pageBreaks, ordered.length));

  const layouts: PanelLayout[] = [];
  let cursorY = 0;
  // Per-page moved bottom (page-local) and the global max across pages.
  let pageMaxBottom = 0;
  let globalMaxPageHeight = 0;
  let currentPageIndex = 0;
  const contentWidth = Math.max(1, webtoonWidth - perPanelPadding * 2);

  ordered.forEach((panel, i) => {
    // At each page boundary reset the vertical cursor to 0 so page-local
    // geometry never depends on other pages, and roll the finished page's
    // max-bottom into the global max.
    if (i !== 0 && breakSet.has(i)) {
      globalMaxPageHeight = Math.max(globalMaxPageHeight, pageMaxBottom);
      cursorY = 0;
      pageMaxBottom = 0;
      currentPageIndex++;
    }
    // Prefer dims persisted in Firestore so layout is pure math (no decode);
    // fall back to the decoded image (older data) then a default aspect.
    const img = imageCache.get(panel.imageRef);
    // Decoded pixels are ground truth. Persisted dims exist ONLY to avoid a
    // decode, so when the image IS already decoded prefer its real size — this
    // self-heals stale persisted dims (e.g. left over from a re-reframe whose
    // new image has a different aspect). Fall back to persisted dims (off-screen
    // pages, not yet decoded), then a default aspect.
    const naturalW = img?.naturalWidth ?? panel.naturalW ?? webtoonWidth;
    const naturalH =
      img?.naturalHeight ?? panel.naturalH ?? Math.round(webtoonWidth * 0.75);
    const fitScale = contentWidth / naturalW;
    // Per-panel manual transform: uniform scale (aspect preserved) + free move.
    const override = panelOverrides[panel.panelIndex];
    const userScale = override?.scale ?? 1;
    const artWidth = Math.max(1, Math.round(contentWidth * userScale));
    const artHeight = Math.max(1, Math.round(naturalH * fitScale * userScale));
    const blockHeight = artHeight + perPanelPadding * 2;
    // Horizontal: default left = padding; offsetX nudges within the strip,
    // clamped so the panel stays fully inside [0, webtoonWidth].
    const maxX = Math.max(0, webtoonWidth - artWidth);
    const artX = Math.min(Math.max(0, perPanelPadding + (override?.offsetX ?? 0)), maxX);
    // Vertical: stacked baseline + free offsetY, clamped so a panel never
    // moves above the strip top (avoids negative-coordinate clipping). The
    // baseline (pre-offset) is recorded so page slicing stays fixed while the
    // panel is dragged — only the dragged panel moves, pages don't reflow.
    const baselineTop = cursorY;
    const top = Math.max(0, cursorY + (override?.offsetY ?? 0));

    layouts.push({
      panel,
      baselineTop,
      top,
      blockHeight,
      artX,
      artY: top + perPanelPadding,
      artWidth,
      artHeight,
      pageIndex: currentPageIndex,
    });

    pageMaxBottom = Math.max(pageMaxBottom, top + blockHeight, cursorY + blockHeight);
    cursorY += blockHeight;
    // Gutter after every panel except the last, and never across a page
    // boundary (the next panel opening a new page resets the cursor anyway).
    if (i < ordered.length - 1 && !breakSet.has(i + 1)) cursorY += gutterPx;
  });

  // Fold in the final page and return the tallest page height. Pages have
  // independent origins, so a single whole-strip height is no longer
  // meaningful; the max page height is what canvas/cache sizing needs.
  globalMaxPageHeight = Math.max(globalMaxPageHeight, pageMaxBottom);
  return { layouts, totalHeight: globalMaxPageHeight };
}

/**
 * Reproduce the OLD (pre-#464) threshold-cutting pagination against a CONTINUOUS
 * layout (built with `pageBreaks: []`), returning only the break POSITIONS
 * (indices in panelOrder/layouts space) where the old algorithm would have
 * started a new page. A value `i` means "break before position i", matching the
 * `pageBreaks` position-space contract from #463 (valid range > 0 && < count).
 * Used once by the #467 migration to seed breaks for pre-#463 docs so they open
 * with their historical pagination preserved.
 */
function deriveLegacyPageBreaks(
  layouts: PanelLayout[],
  maxSliceHeight: number,
  panelsPerPage: number
): number[] {
  if (layouts.length === 0) return [];
  const baseBottom = (l: PanelLayout) => l.baselineTop + l.blockHeight;
  const breaks: number[] = [];
  let sliceStartY = layouts[0].baselineTop;
  let sliceStartIdx = 0;
  for (let i = 0; i < layouts.length; i++) {
    const layout = layouts[i];
    const projectedHeight = baseBottom(layout) - sliceStartY;
    const projectedCount = i - sliceStartIdx + 1;
    const heightExceeded = projectedHeight > maxSliceHeight && i > sliceStartIdx;
    const countExceeded = projectedCount > panelsPerPage && i > sliceStartIdx;
    if (heightExceeded || countExceeded) {
      breaks.push(i);
      sliceStartY = layout.baselineTop;
      sliceStartIdx = i;
    }
  }
  return breaks;
}

/**
 * One project's last fresh stitch, kept in a module-level (in-session) cache so
 * navigating away from the composer and back rehydrates the preview instantly
 * instead of re-decoding panels and re-rendering. Pages are rendered lazily
 * (one at a time, as the user views them) and memoized here keyed by page index,
 * so flipping back to a page already seen is instant.
 *
 * The entry OWNS its page object URLs: they are only revoked when the entry is
 * evicted or replaced (never on unmount), so they stay valid for the lifetime of
 * the document and survive the composer unmounting/remounting.
 */
interface ComposerRenderCacheEntry {
  scale: number;
  layouts: PanelLayout[];
  slices: SliceBoundary[];
  totalHeight: number;
  /** Rendered page blobs as object URLs, keyed by page (== slice) index. */
  pages: Map<number, string>;
  /** The page the user was last viewing, restored on rehydrate. */
  currentPage: number;
  /** Scroll offset (px) within the preview column, restored on rehydrate. */
  scrollTop?: number;
  /** Decoded panel/bubble images, snapshotted so a rehydrate skips re-fetching. */
  images: Map<string, HTMLImageElement>;
  /**
   * Fingerprint of the source panels/bubbles the render was built from. The
   * composer's own setting changes already evict the cache via the invalidation
   * effect, but bubbles/panels can change in OTHER stages without notifying the
   * composer; on reload we recompute this and only rehydrate if it still matches,
   * so an external edit busts the cache and forces a fresh stitch.
   */
  signature: string;
}

const composerRenderCache = new Map<string, ComposerRenderCacheEntry>();

/**
 * Compact fingerprint of the inputs that affect the composed render + overlays:
 * each panel's identity/image/placement/dims plus its bubbles' image/box/kind.
 * Layout settings (order, gutter, width, …) are excluded — changing those already
 * evicts the cache through the invalidation effect.
 *
 * `placement` and `naturalW/H` are included because a WebtoonReframe edit can
 * change a panel's reframe metadata WITHOUT changing its `imageRef` (e.g. a
 * re-crop/placement tweak that reuses the same image). If they were omitted, the
 * signature would still match and the composer would rehydrate a STALE render,
 * so reframe edits wouldn't show up on revisit.
 */
function composerPanelsSignature(panels: ComposerPanel[]): string {
  return panels
    .map((p) => {
      const bubbles = p.bubbles
        .map((b) => {
          const { x, y, w, h } = b.bboxOnPanel;
          return `${b.id}:${b.imageRef ?? ''}:${x},${y},${w},${h}:${b.kind ?? ''}`;
        })
        .join('|');
      const pl = p.placement;
      const place = pl
        ? `${pl.offsetX},${pl.offsetY},${pl.scaledWidth},${pl.scaledHeight},${pl.targetWidth},${pl.targetHeight},${pl.origWidth},${pl.origHeight}`
        : '';
      return `${p.panelIndex}@${p.pageIndex}#${p.imageRef}~${p.naturalW ?? ''}x${p.naturalH ?? ''}[${place}]{${bubbles}}`;
    })
    .join(';');
}

/**
 * Combined signature covering all inputs that affect the BAKED preview canvas
 * (panel art, borders, background). Bubbles/SFX overlays are not baked into
 * the preview (bakeOverlays=false), so they are excluded.
 */
function buildPreviewSignature(
  panels: ComposerPanel[],
  panelOrder: number[],
  gutterPx: number,
  backgroundColor: string,
  canvasSectionColors: Record<number, string>,
  perPanelPadding: number,
  webtoonWidth: number,
  maxSliceHeight: number,
  panelsPerPage: number,
  panelOverrides: Record<number, PanelTransformOverride>,
  pageBreaks: number[]
): string {
  return [
    composerPanelsSignature(panels),
    panelOrder.join(','),
    gutterPx,
    backgroundColor,
    JSON.stringify(canvasSectionColors),
    perPanelPadding,
    webtoonWidth,
    maxSliceHeight,
    panelsPerPage,
    JSON.stringify(panelOverrides),
    pageBreaks.join(','),
  ].join('|');
}

/** Drop a project's cached render, revoking all its page object URLs. */
function evictComposerRender(projectId: string): void {
  const entry = composerRenderCache.get(projectId);
  if (!entry) return;
  entry.pages.forEach((url) => URL.revokeObjectURL(url));
  composerRenderCache.delete(projectId);
}

/**
 * Auto-computed bubble draw rect (absolute composed-strip px) derived from
 * bboxOnPanel scaled into the panel's drawn art rect. This is the default
 * position used when no manual override exists.
 *
 * When the panel carries a `placement` (backend reframe metadata), `bboxOnPanel`
 * is first mapped to the reframed-output image coordinate space via
 * `mapBboxToOutput`, and THEN scaled from that output size into the drawn art
 * rect. This correctly handles panels where the original art does not fill the
 * full reframed canvas (e.g. letterboxed/padded output).
 *
 * For panels without `placement` (older data), the legacy behaviour is kept:
 * `bboxOnPanel` is scaled directly against the image's natural pixel size.
 */
function getBubbleAutoRect(
  layout: PanelLayout,
  bubble: BubbleItem,
  naturalW: number,
  naturalH: number
): BubbleRect {
  const { placement } = layout.panel;
  if (placement) {
    // Map bbox from original-panel-local pixels → reframed-output pixels.
    const outRect = mapBboxToOutput(bubble.bboxOnPanel, placement);
    // Scale from reframed-output pixels → composed-strip drawn-art pixels.
    const sx = layout.artWidth / Math.max(1, placement.targetWidth);
    const sy = layout.artHeight / Math.max(1, placement.targetHeight);
    return {
      x: layout.artX + outRect.x * sx,
      y: layout.artY + outRect.y * sy,
      w: outRect.w * sx,
      h: outRect.h * sy,
    };
  }
  // Legacy path: scale bboxOnPanel directly against the image's natural size.
  const sx = layout.artWidth / naturalW;
  const sy = layout.artHeight / naturalH;
  return {
    x: layout.artX + bubble.bboxOnPanel.x * sx,
    y: layout.artY + bubble.bboxOnPanel.y * sy,
    w: bubble.bboxOnPanel.w * sx,
    h: bubble.bboxOnPanel.h * sy,
  };
}

/**
 * Resolve an override's absolute top-left (strip px) against its owner panel,
 * preferring the panel-relative position (so the bubble follows panel moves),
 * then legacy absolute coords, then the auto position. `relX`/`relY` are
 * fractions of the panel's current art rect.
 */
function resolveOverridePos(
  override: BubblePositionOverride,
  layout: PanelLayout,
  autoX: number,
  autoY: number
): { x: number; y: number } {
  if (override.relX !== undefined && override.relY !== undefined) {
    return {
      x: layout.artX + override.relX * layout.artWidth,
      y: layout.artY + override.relY * layout.artHeight,
    };
  }
  if (override.x !== undefined && override.y !== undefined) {
    return { x: override.x, y: override.y };
  }
  return { x: autoX, y: autoY };
}

/** Convert an absolute strip-space top-left to panel-relative fractions. */
function toRelPos(
  x: number,
  y: number,
  layout: PanelLayout
): { relX: number; relY: number } {
  return {
    relX: (x - layout.artX) / Math.max(1, layout.artWidth),
    relY: (y - layout.artY) / Math.max(1, layout.artHeight),
  };
}

/**
 * Resolve a bubble's final draw rect (absolute composed-strip px), preferring a
 * manual override for the top-left position and a uniform `scale`. The base size
 * comes from the auto rect; `override.scale` (default 1) multiplies w/h while
 * preserving aspect ratio. The position is clamped to keep the bubble inside the
 * strip width but is allowed to extend beyond the owner panel vertically
 * (bubbles legitimately sit near edges/gutters).
 */
function getBubbleRect(
  layout: PanelLayout,
  bubble: BubbleItem,
  naturalW: number,
  naturalH: number,
  override: BubblePositionOverride | undefined,
  webtoonWidth: number
): BubbleRect {
  const auto = getBubbleAutoRect(layout, bubble, naturalW, naturalH);
  if (!override) return auto;
  const sx = override.scaleX ?? override.scale ?? 1;
  const sy = override.scaleY ?? override.scale ?? 1;
  const w = auto.w * sx;
  const h = auto.h * sy;
  const pos = resolveOverridePos(override, layout, auto.x, auto.y);
  const maxX = Math.max(0, webtoonWidth - w);
  const x = Math.min(Math.max(0, pos.x), maxX);
  return { x, y: pos.y, w, h };
}

export function useWebtoonComposer({ projectId }: UseWebtoonComposerOptions) {
  const {
    state,
    dispatch,
    beginGesture,
    commitGesture,
    undo: historyUndo,
    redo: historyRedo,
    canUndo,
    canRedo,
  } = useWebtoonComposerHistory();
  const stateRef = useRef(state);
  stateRef.current = state;

  // Cache decoded panel images so layout + render reuse them.
  const imageCacheRef = useRef<Map<string, HTMLImageElement>>(new Map());
  // Memoized non-white content bounds (natural px) per panel imageRef, used by
  // the 'content' border target. The scan is O(w·h) but deterministic per image,
  // so it runs once per ref. A new imageRef (re-crop/reframe) is a new key, so a
  // stale entry is naturally bypassed.
  const contentBoundsCacheRef = useRef<Map<string, { x: number; y: number; w: number; h: number }>>(
    new Map()
  );
  const getContentBounds = useCallback(
    (imageRef: string): { x: number; y: number; w: number; h: number } | null => {
      const cached = contentBoundsCacheRef.current.get(imageRef);
      if (cached) return cached;
      const img = imageCacheRef.current.get(imageRef);
      if (!img) return null; // not decoded yet → caller falls back to art rect
      const bounds = computeContentBounds(img);
      contentBoundsCacheRef.current.set(imageRef, bounds);
      return bounds;
    },
    []
  );

  const [previewDataUrl, setPreviewDataUrl] = useState<string | null>(null);
  // Bumped by `reloadFromReframe` to force the load effect to re-pull reframe
  // data on demand (the composer only reads reframe once per mount, with no live
  // subscription — so a manual refresh is needed to pick up reframe edits made
  // since the composer was opened).
  const [reloadNonce, setReloadNonce] = useState(0);
  // Monotonic token bumped on every render/invalidation so a slower async page
  // render (toBlob) can detect it has been superseded and discard its output.
  const renderTokenRef = useRef(0);
  // Bumped whenever a decode reveals that a panel's persisted dims were stale
  // (wrong aspect vs the real image — e.g. after a re-reframe). stitchPreview
  // watches this across its ensureImages call to know it must recompute the
  // layout from the now-corrected dims before rendering.
  const dimsRepairTokenRef = useRef(0);
  // Original (pre-reframe) manga page image refs, loaded once for the read-only
  // placement-reference column. Bubbles are joined in from state.bubblesByPage.
  const [originalPageRefs, setOriginalPageRefs] = useState<
    { pageIndex: number; imageRef: string }[]
  >([]);
  const [sliceBoundaries, setSliceBoundaries] = useState<SliceBoundary[]>([]);
  // Display scale of the last-rendered preview (strip px → preview px). With
  // pagination the page canvas is rendered at full resolution (scale 1); this
  // is purely the fit-to-container-width DISPLAY scale (downscale-only).
  const [previewScale, setPreviewScale] = useState(1);
  // Which slice (== page) the preview currently shows, 0-based. Pages share the
  // same boundaries as the exported slices, so a preview page is WYSIWYG.
  const [currentPage, setCurrentPage] = useState(0);
  // Scroll offset (px) to restore when the preview is rehydrated from cache.
  // Reset to 0 after consumption so it only fires once.
  const [restoredScrollTop, setRestoredScrollTop] = useState(0);
  // The strip-space top (startY) of the currently-rendered page, so overlay
  // memos and drag/resize math can convert preview↔strip in page space
  // (localY = stripY − pageStartY). Mirrors currentPage's slice boundary.
  const pageStartYRef = useRef(0);
  // The pageIndex of the currently-rendered page. Mirrors `currentPage` state so
  // stable-deps callbacks (e.g. moveBubble) can read the live page without a
  // reactive dependency. Kept in sync wherever the page is rendered/restored.
  const currentPageRef = useRef(0);
  // Measured width (CSS px) of the preview container, so the display scale can
  // be derived as min(1, containerWidth / webtoonWidth) — downscale to fit only.
  const previewContainerWidthRef = useRef(0);
  // Layout of the last successful stitch, kept so bubble overlays can be
  // recomputed reactively as overrides change (without re-running stitch).
  const previewLayoutsRef = useRef<PanelLayout[]>([]);
  // Slice boundaries of the last successful stitch, kept in a ref so page
  // changes can re-render the right page without recomputing layout.
  const previewSlicesRef = useRef<SliceBoundary[]>([]);
  // Total strip height of the last successful stitch (for section fills).
  const previewTotalHeightRef = useRef(0);
  // Object URL of the transient panel-drag preview (current page rendered with
  // the dragged panel omitted). Owned here; revoked when a real render replaces
  // it. Kept out of the page cache so it never persists past the drag.
  const dragPreviewUrlRef = useRef<string | null>(null);
  // Object URL of the baked "export preview": the current page rendered exactly
  // as it will be written out (panel art + borders + baked bubbles/SFX, no
  // draggable overlays). Distinct from previewDataUrl, which omits the bake so
  // overlays stay draggable. Owned here; revoked when replaced or on unmount.
  const [exportPreviewDataUrl, setExportPreviewDataUrl] = useState<string | null>(
    null
  );
  const exportPreviewUrlRef = useRef<string | null>(null);
  // Guards async export-preview encodes so a superseded run can't clobber a newer one.
  const exportRenderTokenRef = useRef(0);
  // Whether the export popup is open. The baked export render only runs while
  // this is true, so a full-res PNG encode isn't paid on every edit when the
  // popup is closed. Consumer flips it via `setExportPreviewActive`.
  const exportPreviewActiveRef = useRef(false);
  // Bump to force overlay recomputation after a stitch.
  const [previewVersion, setPreviewVersion] = useState(0);
  // True once a preview/slice plan reflects the current settings + order.
  // Reset whenever layout-affecting inputs change, so the UI can prompt a
  // re-stitch and the Export button stays disabled until it is fresh.
  const [previewFresh, setPreviewFresh] = useState(false);
  // Guards the initial-load effect from being flagged as a user edit.
  const previewInvalidationSeed = useRef(true);
  // Debounce timer for persisting bubble overrides on drag-end.
  const overrideSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting hidden-bubble toggles.
  const hiddenSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting SFX items.
  const sfxSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting panel transforms on drag-end.
  const panelSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [isSavingPreview, setIsSavingPreview] = useState(false);
  // Number of preview pages persisted to S3 by the last successful save (or on
  // load). Used to delete now-orphaned page_<i> objects when a later save
  // produces fewer pages than the previous one.
  const savedPageCountRef = useRef(0);
  // Debounce timer for persisting per-section canvas colours.
  const sectionColorSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting the full undo/redo-affected slice set after
  // UNDO/REDO (see scheduleHistorySave below).
  const historySaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Latest projectId, so the unmount flush targets the correct project.
  const projectIdRef = useRef(projectId);
  projectIdRef.current = projectId;

  // ── Load reframed panels + bubbles + saved settings on mount/projectId ──
  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    clearSfxRasterCache();
    renderTokenRef.current++;
    // Reset the preview; if a still-valid cached render exists it is rehydrated
    // below, after the Firestore load confirms the source data is unchanged.
    imageCacheRef.current.clear();
    previewLayoutsRef.current = [];
    setPreviewDataUrl(null);
    setSliceBoundaries([]);
    setPreviewFresh(false);
    dispatch({ type: 'SET_LOADING', isLoading: true });

    const load = async () => {
      try {
        const [reframed, bubblesByPage, saved, mangaPages, colorizerPanels] =
          await Promise.all([
            getWebtoonReframe(projectId),
            getWebtoonBubbles(projectId),
            getWebtoonComposer(projectId),
            getMangaPages(projectId),
            getPanelColorizerPanels(projectId),
          ]);
        if (cancelled) return;

        // Load manga panels per page so we can recover the manga panel's
        // `imageRef` from a bubble's PAGE-LOCAL `ownerPanelIndex`. Keep the
        // service return order (no re-sort) so it matches the `panel_bboxes`
        // order that bubble detection indexed against (getPagePanelBboxes in
        // useWebtoonReframe).
        const panelsByPage = new Map<number, MangaPanelDocument[]>();
        await Promise.all(
          mangaPages.map(async (mp) => {
            const pagePanels = await getMangaPanels(projectId, mp.pageIndex);
            panelsByPage.set(mp.pageIndex, pagePanels);
          })
        );
        if (cancelled) return;

        // Keep the original full-page images for the placement-reference column.
        setOriginalPageRefs(
          mangaPages
            .filter((p) => !!p.imageRef)
            .map((p) => ({ pageIndex: p.pageIndex, imageRef: p.imageRef }))
        );

        // Only panels with a reframed result are composable.
        const usable = reframed.filter(
          (p: WebtoonPanelState) =>
            p.reframeStatus === 'completed' &&
            !!(p.imageUrl || p.reframedImageRef)
        );

        // Bubbles carry a PAGE-LOCAL `ownerPanelIndex` (0,1,2… within each page,
        // matching the backend's `panelBboxes` order for that page). Resolving
        // them to the composer's GLOBAL `panelIndex` differs by project type:
        //
        //  • Colorizer projects: every reframe doc carries `pageIndex 0` (the
        //    panel set is the flat, fileName-sorted colorizer list — see
        //    useWebtoonReframe), so the page-ordinal lookup below can't find
        //    panels on pages 1+. Instead we recover the link through the manga
        //    panel's `imageRef`: a colorizer panel's `originalImageRef` equals
        //    the manga panel's `imageRef`, and the composer panelIndex equals
        //    that colorizer panel's index within the fileName-sorted, ref-having
        //    list. So map ownerPanelIndex → manga panel → imageRef → global idx.
        //
        //  • Non-colorizer multi-page projects: reframe docs carry the correct
        //    per-page `pageIndex`, so the per-page ordered global-index list
        //    resolves owners directly (the original, correct behaviour).
        const refColorizerPanels = colorizerPanels.filter(
          (cp) => !!cp.originalImageRef
        );
        const isColorizerProject = refColorizerPanels.length > 0;
        const resolution: 'colorizer-ref' | 'page-ordinal' = isColorizerProject
          ? 'colorizer-ref'
          : 'page-ordinal';

        // Replicates box2dToPanelBBox's null predicate AND getPagePanelBboxes's
        // order/filter so `validMangaPanels[ownerPanelIndex]` aligns with the
        // `panel_bboxes` array bubble detection indexed against.
        const validMangaPanelsForPage = (pageIndex: number): MangaPanelDocument[] =>
          (panelsByPage.get(pageIndex) ?? []).filter(
            (mp) =>
              Array.isArray(mp.box_2d) &&
              mp.box_2d.length === 4 &&
              mp.box_2d.every((v) => Number.isFinite(v))
          );

        // (Colorizer path) originalImageRef → composer global panelIndex. Keyed
        // by the canonical S3 key so an S3-host manga ref matches a CDN-host
        // colorizer ref for the same underlying image.
        const refToGlobalIdx = new Map<string, number>();
        refColorizerPanels.forEach((cp, idx) => {
          refToGlobalIdx.set(panelJoinKey(cp.originalImageRef), idx);
        });

        // (Non-colorizer path) per-page ordered list of global panel indices.
        const globalByPage = new Map<number, number[]>();
        usable.forEach((p) => {
          const arr = globalByPage.get(p.pageIndex) ?? [];
          arr.push(p.panelIndex);
          globalByPage.set(p.pageIndex, arr);
        });
        globalByPage.forEach((arr) => arr.sort((a, b) => a - b));

        // Group bubbles by their resolved GLOBAL owner panel index. Iterate by
        // page so each bubble's page-local ownerPanelIndex maps to the right page.
        const bubblesByOwner = new Map<number, BubbleItem[]>();
        let unmatchedBubbles = 0;
        // Why each unmatched bubble failed to resolve, so the UI/console can tell
        // the user what to fix (re-detect vs colorize/reframe the missing panel).
        const unmatchedReasons: Record<string, number> = {};
        const note = (reason: string) => {
          unmatchedBubbles += 1;
          unmatchedReasons[reason] = (unmatchedReasons[reason] ?? 0) + 1;
        };

        // ── Ordinal (reading-order) fallback join ────────────────────────────
        // Direct-upload colorizer projects store `originalImageRef` as a
        // panel-colorizer upload key (i2v/panel-colorizer/{uuid}), which shares
        // NO key with the ImageSplitter manga panels (i2v/panels/{page}_{panel})
        // that bubble detection indexed against — so the imageRef join resolves
        // nothing. When the valid manga-panel count matches the colorizer panel
        // count 1:1, fall back to POSITION: the Nth manga panel in reading order
        // (pageIndex asc, then page-local order) is the Nth colorizer panel, whose
        // composer panelIndex equals that ordinal. Only used per-bubble when the
        // imageRef lookup misses, so ImageSplitter-imported projects are unaffected.
        const totalValidMangaPanels = mangaPages.reduce(
          (n, mp) => n + validMangaPanelsForPage(mp.pageIndex).length,
          0
        );
        const ordinalJoinViable =
          isColorizerProject &&
          refColorizerPanels.length > 0 &&
          totalValidMangaPanels === refColorizerPanels.length;
        const pageOrdinalOffset = new Map<number, number>();
        if (ordinalJoinViable) {
          let running = 0;
          for (const mp of [...mangaPages].sort((a, b) => a.pageIndex - b.pageIndex)) {
            pageOrdinalOffset.set(mp.pageIndex, running);
            running += validMangaPanelsForPage(mp.pageIndex).length;
          }
        }

        Object.entries(bubblesByPage).forEach(([pageKey, list]) => {
          const pageIndex = Number(pageKey);
          if (isColorizerProject) {
            const validMangaPanels = validMangaPanelsForPage(pageIndex);
            list.forEach((b) => {
              const mp = validMangaPanels[b.ownerPanelIndex];
              if (!mp) {
                // ownerPanelIndex points past this page's detected panels — the
                // manga panel set changed since detection ran (ordinal drift).
                note('ownerIndexOutOfRange');
                return;
              }
              // Primary: link via the manga panel's imageRef (panels imported from
              // ImageSplitter carry it as their colorizer originalImageRef).
              let globalIdx = mp.imageRef
                ? refToGlobalIdx.get(panelJoinKey(mp.imageRef))
                : undefined;
              // Fallback: reading-order ordinal for direct-upload colorizer
              // projects whose originalImageRef shares no key with the manga panel.
              if (globalIdx === undefined && ordinalJoinViable) {
                const ord = (pageOrdinalOffset.get(pageIndex) ?? 0) + b.ownerPanelIndex;
                if (ord >= 0 && ord < refColorizerPanels.length) globalIdx = ord;
              }
              if (globalIdx === undefined) {
                // Owner panel couldn't be resolved to a composer panel.
                note(mp.imageRef ? 'panelNotColorized' : 'mangaPanelNoImageRef');
                return;
              }
              const arr = bubblesByOwner.get(globalIdx) ?? [];
              arr.push(b);
              bubblesByOwner.set(globalIdx, arr);
            });
            return;
          }
          const pageGlobals = globalByPage.get(pageIndex) ?? [];
          list.forEach((b) => {
            const globalIdx = pageGlobals[b.ownerPanelIndex];
            if (globalIdx === undefined) {
              note('ownerIndexOutOfRange');
              return;
            }
            const arr = bubblesByOwner.get(globalIdx) ?? [];
            arr.push(b);
            bubblesByOwner.set(globalIdx, arr);
          });
        });

        // Bubbles whose owner panel resolved but is NOT a usable (reframe-
        // completed) panel get silently dropped by the `usable.map` below. Count
        // them so the console can flag "owner panel not reframed yet".
        const usablePanelIndices = new Set(usable.map((p) => p.panelIndex));
        let droppedToNonReframedPanel = 0;
        bubblesByOwner.forEach((arr, globalIdx) => {
          if (!usablePanelIndices.has(globalIdx)) {
            droppedToNonReframedPanel += arr.length;
          }
        });

        const panels: ComposerPanel[] = usable.map((p) => ({
          panelIndex: p.panelIndex,
          pageIndex: p.pageIndex,
          imageRef: (p.imageUrl || p.reframedImageRef) as string,
          bubbles: bubblesByOwner.get(p.panelIndex) ?? [],
          placement: p.placement,
          naturalW: p.imageW,
          naturalH: p.imageH,
        }));

        // ── Debug: one-line bubble match summary ─────────────────────────
        const totalBubbles = Object.values(bubblesByPage).reduce(
          (n, list) => n + list.length,
          0
        );
        const matchedBubbles = panels.reduce((n, p) => n + p.bubbles.length, 0);
        console.debug(
          `[WebtoonComposer] bubbles ${matchedBubbles}/${totalBubbles} matched ` +
            `(${resolution}, ${usable.length} panels)`
        );
        // Only warn — with actionable reasons — when some bubbles won't render.
        if (unmatchedBubbles > 0 || droppedToNonReframedPanel > 0) {
          console.warn(
            `[WebtoonComposer] ${unmatchedBubbles}/${totalBubbles} bubble(s) ` +
              `unmatched, ${droppedToNonReframedPanel} on a not-yet-reframed ` +
              `panel. Reasons: ${JSON.stringify(unmatchedReasons)} ` +
              '(ownerIndexOutOfRange → re-run bubble detection; panelNotColorized ' +
              '/ not-reframed → colorize & reframe the missing panel).'
          );
        }

        // Default reading order = panelIndex ascending.
        const defaultOrder = [...panels]
          .sort((a, b) => a.panelIndex - b.panelIndex)
          .map((p) => p.panelIndex);

        // Re-arm the freshness seed RIGHT BEFORE the load's own dispatches. These
        // change layout-affecting state (panelOrder/settings), which fires the
        // invalidation effect; without this guard that run would evict + revoke
        // the cache entry we rehydrate just below, making the restored preview
        // flash and vanish. The mount/projectId-change invalidation run consumed
        // the effect-top seed, so it must be re-armed here for this run.
        previewInvalidationSeed.current = true;
        dispatch({
          type: 'SET_DATA',
          panels,
          panelOrder: defaultOrder,
          bubblesByPage,
        });

        // Compute the effective panel order once (used by RESTORE_SETTINGS and
        // the savedPreview signature check below).
        let effectivePanelOrder = defaultOrder;
        // ── #467 legacy-pagination migration state ───────────────────────
        // Docs saved before #463 have no `pageBreaks` field at all
        // (pageBreaksSeeded === false). We seed their breaks ONCE from the OLD
        // count/height pagination so they open with their historical pagination
        // preserved. Declared here so the savedPreview guard below can see them.
        let didMigrate = false;
        let seededBreaks: number[] = [];
        if (saved) {
          const valid = new Set(defaultOrder);
          const restoredOrder = saved.panelOrder.filter((i) => valid.has(i));
          for (const i of defaultOrder) {
            if (!restoredOrder.includes(i)) restoredOrder.push(i);
          }
          effectivePanelOrder = restoredOrder;

          // Derive the seeded breaks BEFORE dispatching RESTORE_SETTINGS so the
          // migrated value can be folded into that action's own `pageBreaks`.
          // RESTORE_SETTINGS is classified 'reset' (clears history), so folding
          // the seed in means NO separate checkpoint is created — history starts
          // clean with the migrated pagination already in place, so a legacy
          // project doesn't open with `canUndo` true / Undo wiping the seed.
          // Runs against PERSISTED naturalW/H dims (buildLayouts falls back
          // gracefully); no image decode is awaited here. A brand-new project
          // (no saved doc) has nothing to migrate — its pageBreaks starts at [].
          // Seed explicit page breaks whenever the doc has no usable set yet.
          // Two cases are covered:
          //  1. Pre-#463 docs (no `pageBreaks` field → `pageBreaksSeeded` false).
          //  2. Docs LOCKED with an empty `pageBreaks` array. `pageBreaksSeeded`
          //     is derived from `Array.isArray`, so an empty array counts as
          //     "already seeded" — which pins the whole strip to a single page
          //     and hides the pager. If the legacy algorithm WOULD split this
          //     doc, re-seed so pagination isn't silently missing. A genuinely
          //     single-page doc derives [] and is left alone (no re-seed loop).
          if (effectivePanelOrder.length > 0) {
            const { layouts: legacyLayouts } = buildLayouts(
              panels,
              effectivePanelOrder,
              {
                webtoonWidth: saved.webtoonWidth,
                perPanelPadding: saved.perPanelPadding,
                gutterPx: saved.gutterPx,
                panelOverrides: saved.panelOverrides ?? {},
                pageBreaks: [],
              },
              imageCacheRef.current
            );
            const derived = deriveLegacyPageBreaks(
              legacyLayouts,
              saved.maxSliceHeight,
              saved.panelsPerPage
            );
            const lockedEmpty = saved.pageBreaks.length === 0 && derived.length > 0 && !saved.pageBreaksUserEdited;
            if (!saved.pageBreaksSeeded || lockedEmpty) {
              didMigrate = true;
              seededBreaks = derived;
            }
          }

          // ── #465 SFX page-scoped re-anchoring migration ──────────────────
          // SFX position used to be stored as an ABSOLUTE whole-strip center in
          // bubbleOverrides[sfx.id]. Under page-local layout (#464) that absolute
          // Y drifts when a page's origin changes. Migrate ONCE (gated on the
          // persisted `sfxPageScoped` flag): recover the OLD absolute coords from
          // a CONTINUOUS layout, find each SFX's owning page + that page's
          // absolute origin, and move its position onto the SfxItem as
          // posPage/posX/posY (posY = absolute Y − page origin). Folded into the
          // RESTORE_SETTINGS 'reset' below so NO undo checkpoint is created.
          // Visual position is unchanged, so no re-stitch is forced.
          let migratedSfxItems = saved.sfxItems ?? [];
          const willMigrateSfx =
            !saved.sfxPageScoped && effectivePanelOrder.length > 0;
          if (willMigrateSfx && migratedSfxItems.length > 0) {
            const layoutOpts = {
              webtoonWidth: saved.webtoonWidth,
              perPanelPadding: saved.perPanelPadding,
              gutterPx: saved.gutterPx,
              panelOverrides: saved.panelOverrides ?? {},
            };
            const finalBreaks = didMigrate ? seededBreaks : saved.pageBreaks;
            // Continuous layout recovers pre-pagination absolute strip coords.
            const { layouts: continuousLayouts } = buildLayouts(
              panels,
              effectivePanelOrder,
              { ...layoutOpts, pageBreaks: [] },
              imageCacheRef.current
            );
            // Paginated layout tells us each panel's page.
            const { layouts: paginatedLayouts } = buildLayouts(
              panels,
              effectivePanelOrder,
              { ...layoutOpts, pageBreaks: finalBreaks },
              imageCacheRef.current
            );
            const absTopByPanel = new Map<number, number>();
            for (const l of continuousLayouts) {
              absTopByPanel.set(l.panel.panelIndex, l.baselineTop);
            }
            const pageByPanel = new Map<number, number>();
            const pageOrigin = new Map<number, number>();
            for (const l of paginatedLayouts) {
              pageByPanel.set(l.panel.panelIndex, l.pageIndex);
              // A page's absolute origin is the continuous baselineTop of its
              // first (top-most) panel.
              const abs = absTopByPanel.get(l.panel.panelIndex);
              if (abs === undefined) continue;
              const cur = pageOrigin.get(l.pageIndex);
              if (cur === undefined || abs < cur) pageOrigin.set(l.pageIndex, abs);
            }
            // Sorted origins for the Y-band containment fallback (used when an
            // SFX's owner panel can't be located in the paginated layout).
            const sortedOrigins = [...pageOrigin.entries()].sort(
              (a, b) => a[1] - b[1]
            );
            const pageForY = (y: number): number => {
              let page = sortedOrigins.length > 0 ? sortedOrigins[0][0] : 0;
              for (const [p, origin] of sortedOrigins) {
                if (y >= origin) page = p;
                else break;
              }
              return page;
            };
            migratedSfxItems = migratedSfxItems.map((sfx) => {
              // Already anchored (e.g. a partial prior migration) — leave as-is.
              if (
                sfx.posPage !== undefined &&
                sfx.posX !== undefined &&
                sfx.posY !== undefined
              ) {
                return sfx;
              }
              const ov = saved.bubbleOverrides[sfx.id];
              if (!ov || !Number.isFinite(ov.x) || !Number.isFinite(ov.y)) {
                return sfx;
              }
              const absX = ov.x as number;
              const absY = ov.y as number;
              const page = pageByPanel.get(sfx.ownerPanelIndex) ?? pageForY(absY);
              const origin = pageOrigin.get(page) ?? 0;
              return { ...sfx, posPage: page, posX: absX, posY: absY - origin };
            });
          }

          dispatch({
            type: 'RESTORE_SETTINGS',
            gutterPx: saved.gutterPx,
            backgroundColor: saved.backgroundColor,
            canvasSectionColors: saved.canvasSectionColors ?? {},
            perPanelPadding: saved.perPanelPadding,
            webtoonWidth: saved.webtoonWidth,
            maxSliceHeight: saved.maxSliceHeight,
            panelsPerPage: saved.panelsPerPage,
            panelOrder: restoredOrder,
            pageBreaks: didMigrate ? seededBreaks : saved.pageBreaks,
            pageBreaksUserEdited: saved.pageBreaksUserEdited,
            bubbleOverrides: saved.bubbleOverrides,
            panelOverrides: saved.panelOverrides ?? {},
            hiddenBubbleIds: saved.hiddenBubbleIds,
            sfxItems: migratedSfxItems,
            slices: saved.slices,
          });

          // Persist the migrated anchors + the one-shot flag so this never runs
          // again (mirrors #467's seededBreaks persistence). Only persistence
          // happens here; state was already set via the RESTORE_SETTINGS reset.
          if (willMigrateSfx) {
            saveWebtoonComposer(projectId, {
              sfxItems: migratedSfxItems,
              sfxPageScoped: true,
            }).catch(console.error);
          }

          // Persist the seeded breaks (even an empty result) so `pageBreaksSeeded`
          // becomes true next load — marks the doc migrated, so this never runs
          // again. Only the persistence happens here; the STATE was already set
          // via RESTORE_SETTINGS above (no separate checkpoint dispatch).
          if (didMigrate) {
            saveWebtoonComposer(projectId, { pageBreaks: seededBreaks }).catch(
              console.error
            );
          }
        } else if (defaultOrder.length > 0) {
          // Brand-new project (no saved settings doc). Without seeding, its
          // `pageBreaks` stays [] and the whole strip collapses onto a single
          // page (no pager). Seed from the default pagination so a multi-page
          // strip shows correctly. RESTORE_SETTINGS is classified 'reset', so
          // this creates no undo entry; persist so it's stable next load.
          const { layouts: freshLayouts } = buildLayouts(
            panels,
            defaultOrder,
            {
              webtoonWidth: initialState.webtoonWidth,
              perPanelPadding: initialState.perPanelPadding,
              gutterPx: initialState.gutterPx,
              panelOverrides: {},
              pageBreaks: [],
            },
            imageCacheRef.current
          );
          const freshBreaks = deriveLegacyPageBreaks(
            freshLayouts,
            initialState.maxSliceHeight,
            initialState.panelsPerPage
          );
          if (freshBreaks.length > 0) {
            dispatch({
              type: 'RESTORE_SETTINGS',
              gutterPx: initialState.gutterPx,
              backgroundColor: initialState.backgroundColor,
              canvasSectionColors: {},
              perPanelPadding: initialState.perPanelPadding,
              webtoonWidth: initialState.webtoonWidth,
              maxSliceHeight: initialState.maxSliceHeight,
              panelsPerPage: initialState.panelsPerPage,
              panelOrder: defaultOrder,
              pageBreaks: freshBreaks,
              pageBreaksUserEdited: false,
              bubbleOverrides: {},
              panelOverrides: {},
              hiddenBubbleIds: [],
              sfxItems: [],
              slices: [],
            });
            saveWebtoonComposer(projectId, { pageBreaks: freshBreaks }).catch(
              console.error
            );
          }
        }

        // Seed the persisted page count so the next save can clean up any pages
        // that become orphaned when the page count shrinks.
        savedPageCountRef.current = saved?.savedPreview?.pageUrls?.length ?? 0;

        // If there is no in-memory render cache (fresh page load / first visit)
        // but a saved preview exists in Firestore, seed the cache from it so the
        // existing rehydration check below picks it up and restores the preview
        // instantly — without requiring a re-stitch.
        // Skip rehydration when this load just migrated the doc to non-empty
        // breaks: `saved.pageBreaks` here is the STALE pre-migration value ([]),
        // so `currentSig` would be built from the old single-page layout and
        // could wrongly rehydrate that stale preview. Leaving `previewFresh`
        // false forces a re-stitch under the new page-local layout.
        if (
          !composerRenderCache.has(projectId) &&
          saved?.savedPreview &&
          !(didMigrate && seededBreaks.length > 0)
        ) {
          const sp = saved.savedPreview;
          const currentSig = buildPreviewSignature(
            panels,
            effectivePanelOrder,
            saved.gutterPx,
            saved.backgroundColor,
            saved.canvasSectionColors ?? {},
            saved.perPanelPadding,
            saved.webtoonWidth,
            saved.maxSliceHeight,
            saved.panelsPerPage,
            saved.panelOverrides ?? {},
            saved.pageBreaks
          );
          if (sp.signature === currentSig && sp.pageUrls.length > 0 && sp.layouts.length > 0) {
            const restoredLayouts: PanelLayout[] = sp.layouts
              .map((sl) => {
                const panel = panels.find((p) => p.panelIndex === sl.panelIndex);
                if (!panel) return null;
                return {
                  panel,
                  baselineTop: sl.baselineTop,
                  top: sl.top,
                  blockHeight: sl.blockHeight,
                  artX: sl.artX,
                  artY: sl.artY,
                  artWidth: sl.artWidth,
                  artHeight: sl.artHeight,
                  pageIndex: sl.pageIndex ?? 0,
                };
              })
              .filter((l): l is PanelLayout => l !== null);

            if (restoredLayouts.length === sp.layouts.length) {
              const pages = new Map<number, string>();
              sp.pageUrls.forEach((key, i) => pages.set(i, toProxyUrl(key)));
              composerRenderCache.set(projectId, {
                scale: 1,
                layouts: restoredLayouts,
                slices: sp.slices,
                totalHeight: sp.totalHeight,
                pages,
                currentPage: 0,
                images: new Map(),
                signature: composerPanelsSignature(panels),
              });
            }
          }
        }

        // Rehydrate the cached render iff the freshly-loaded panels/bubbles still
        // match what it was built from. Restores the decoded images + layout +
        // the page blob the user was viewing, so the strip reappears without a
        // re-decode/re-render. A stale cache (external edits, or the viewed page
        // somehow not rendered) is evicted, leaving previewFresh false so the
        // user re-stitches.
        if (!cancelled) {
          const cached = composerRenderCache.get(projectId);
          const page = cached
            ? Math.min(Math.max(0, cached.currentPage), Math.max(0, cached.slices.length - 1))
            : 0;
          const url = cached?.pages.get(page);
          if (cached && url && cached.signature === composerPanelsSignature(panels)) {
            imageCacheRef.current = new Map(cached.images);
            previewLayoutsRef.current = cached.layouts;
            previewSlicesRef.current = cached.slices;
            previewTotalHeightRef.current = cached.totalHeight;
            pageStartYRef.current = cached.slices[page]?.startY ?? 0;
            currentPageRef.current = page;
            setSliceBoundaries(cached.slices);
            setCurrentPage(page);
            setPreviewDataUrl(url);
            setPreviewScale(cached.scale);
            setPreviewFresh(true);
            setPreviewVersion((v) => v + 1);
            if (cached.scrollTop) setRestoredScrollTop(cached.scrollTop);
          } else if (cached) {
            evictComposerRender(projectId);
          }
        }
      } catch (err) {
        console.error('Failed to load WebtoonComposer data:', err);
      } finally {
        if (!cancelled) dispatch({ type: 'SET_LOADING', isLoading: false });
      }
    };

    // Reset freshness seed on project change so the first settings snapshot
    // applied during load is not treated as a user edit.
    previewInvalidationSeed.current = true;
    load();
    return () => {
      cancelled = true;
      // Drop any in-flight transient drag preview so it can't outlive the page.
      if (dragPreviewUrlRef.current) {
        URL.revokeObjectURL(dragPreviewUrlRef.current);
        dragPreviewUrlRef.current = null;
      }
      // Drop the baked export preview so its blob can't leak across projects.
      if (exportPreviewUrlRef.current) {
        URL.revokeObjectURL(exportPreviewUrlRef.current);
        exportPreviewUrlRef.current = null;
      }
    };
    // reloadNonce re-runs this loader on demand (reloadFromReframe) so reframe
    // edits made while the composer was open are picked up without a remount.
  }, [projectId, reloadNonce]);

  /**
   * Force a fresh re-pull of WebtoonReframe (+ bubbles/colorizer) data. Evicts
   * the in-session render cache first so the reloaded panels can't rehydrate a
   * stale baked preview, then bumps the load nonce to re-run the loader.
   */
  const reloadFromReframe = useCallback(() => {
    evictComposerRender(projectId);
    setReloadNonce((n) => n + 1);
  }, [projectId]);

  // ── Invalidate preview/slices when layout-affecting inputs change ────────
  useEffect(() => {
    // Skip the first run (initial load / RESTORE_SETTINGS), only react to edits.
    if (previewInvalidationSeed.current) {
      previewInvalidationSeed.current = false;
      return;
    }
    setPreviewFresh(false);
    renderTokenRef.current++;
    evictComposerRender(projectId);
    setPreviewDataUrl(null);
    setSliceBoundaries([]);
    // Drop stale overlays until the next stitch recomputes layout.
    previewLayoutsRef.current = [];
    previewSlicesRef.current = [];
    setPreviewVersion((v) => v + 1);
  }, [
    state.panelOrder,
    state.pageBreaks,
    state.gutterPx,
    state.backgroundColor,
    state.canvasSectionColors,
    state.perPanelPadding,
    state.webtoonWidth,
    state.maxSliceHeight,
    state.panelsPerPage,
    projectId,
  ]);

  // ── Persist config changes to Firestore (debounced) ─────────────────────
  useEffect(() => {
    if (previewInvalidationSeed.current) return;
    const timer = setTimeout(() => {
      const s = stateRef.current;
      saveWebtoonComposer(projectId, {
        gutterPx: s.gutterPx,
        backgroundColor: s.backgroundColor,
        canvasSectionColors: s.canvasSectionColors,
        perPanelPadding: s.perPanelPadding,
        webtoonWidth: s.webtoonWidth,
        maxSliceHeight: s.maxSliceHeight,
        panelsPerPage: s.panelsPerPage,
        panelOrder: s.panelOrder,
        pageBreaks: s.pageBreaks,
        pageBreaksUserEdited: s.pageBreaksUserEdited,
      }).catch(console.error);
    }, 600);
    return () => clearTimeout(timer);
  }, [
    state.gutterPx,
    state.backgroundColor,
    state.canvasSectionColors,
    state.perPanelPadding,
    state.webtoonWidth,
    state.maxSliceHeight,
    state.panelsPerPage,
    state.panelOrder,
    state.pageBreaks,
    state.pageBreaksUserEdited,
    projectId,
  ]);

  // ── Ensure all ordered panel images are decoded and cached ──────────────
  const ensureImages = useCallback(async (refsFilter?: Set<string>): Promise<void> => {
    const { panels, panelOrder, hiddenBubbleIds } = stateRef.current;
    const hidden = new Set(hiddenBubbleIds);
    const ordered = panelOrder
      .map((idx) => panels.find((p) => p.panelIndex === idx))
      .filter((p): p is ComposerPanel => p !== undefined);

    // Collect all missing refs up front, dedupe. Panel tasks carry their
    // page/panel index and whether dims are already known, so a measure-once
    // decode can write the native dims back to Firestore for next session.
    // When refsFilter is provided only refs in that set are loaded (lazy path).
    type LoadTask = {
      ref: string;
      isBubble: boolean;
      panelIndex?: number;
      pageIndex?: number;
      hasDims?: boolean;
      naturalW?: number;
      naturalH?: number;
    };
    const seen = new Set<string>();
    const tasks: LoadTask[] = [];
    for (const panel of ordered) {
      if (!refsFilter || refsFilter.has(panel.imageRef)) {
        if (!imageCacheRef.current.has(panel.imageRef) && !seen.has(panel.imageRef)) {
          seen.add(panel.imageRef);
          tasks.push({
            ref: panel.imageRef,
            isBubble: false,
            panelIndex: panel.panelIndex,
            pageIndex: panel.pageIndex,
            hasDims: panel.naturalW !== undefined && panel.naturalH !== undefined,
            naturalW: panel.naturalW,
            naturalH: panel.naturalH,
          });
        }
      }
      for (const bubble of panel.bubbles) {
        if (hidden.has(bubble.id) || !bubble.imageRef) continue;
        if (!refsFilter || refsFilter.has(bubble.imageRef)) {
          if (!imageCacheRef.current.has(bubble.imageRef) && !seen.has(bubble.imageRef)) {
            seen.add(bubble.imageRef);
            tasks.push({ ref: bubble.imageRef, isBubble: true });
          }
        }
      }
    }

    // Load with bounded concurrency (~10 in-flight at a time).
    const CONCURRENCY = 10;
    let idx = 0;
    const pid = projectIdRef.current;
    async function worker() {
      while (idx < tasks.length) {
        const task = tasks[idx++];
        try {
          const img = await loadImage(toProxyUrl(task.ref));
          imageCacheRef.current.set(task.ref, img);
          // Measure-once write-back: a panel image without stored dims gets its
          // native size recorded in state + Firestore, so future loads compute
          // layout without decoding. ALSO self-heal stale dims: if dims were
          // already stored but disagree with the real image aspect (e.g. left
          // over from a re-reframe whose new image has a different aspect), the
          // composer would otherwise stretch the panel into the wrong box — so
          // overwrite the persisted dims and flag a layout recompute.
          if (!task.isBubble) {
            const w = img.naturalWidth;
            const h = img.naturalHeight;
            const stale =
              task.hasDims &&
              task.naturalW !== undefined &&
              task.naturalH !== undefined &&
              w > 0 &&
              h > 0 &&
              Math.abs(w / h - task.naturalW / task.naturalH) > 0.01;
            if (!task.hasDims || stale) {
              if (stale) dimsRepairTokenRef.current++;
              dispatch({ type: 'PATCH_PANEL_DIMS', imageRef: task.ref, naturalW: w, naturalH: h });
              if (pid && task.pageIndex !== undefined && task.panelIndex !== undefined) {
                persistWebtoonPanelDims(pid, task.pageIndex, task.panelIndex, w, h).catch(
                  (err) => console.warn('[WebtoonComposer] Failed to persist panel dims:', err)
                );
              }
            }
          }
        } catch (err) {
          if (task.isBubble) {
            console.warn(`Skipping bubble image ${task.ref}:`, err);
          } else {
            throw err;
          }
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(CONCURRENCY, tasks.length) }, worker));
  }, []);

  /**
   * Compute the full vertical layout of the composed strip from live state.
   * Thin wrapper over the pure `buildLayouts` (see its docs for the geometry).
   */
  const computeLayout = useCallback((): {
    layouts: PanelLayout[];
    totalHeight: number;
  } => {
    const { panels, panelOrder, webtoonWidth, perPanelPadding, gutterPx, panelOverrides, pageBreaks } =
      stateRef.current;
    return buildLayouts(
      panels,
      panelOrder,
      { webtoonWidth, perPanelPadding, gutterPx, panelOverrides, pageBreaks },
      imageCacheRef.current
    );
  }, []);

  /**
   * Derive one slice per PAGE, 1:1 from `pageBreaks`. Each page is an
   * independent layout unit: its panels' coordinates are page-local (origin 0),
   * so a slice always starts at 0 and its height is that page's own content.
   * `maxSliceHeight`/`panelsPerPage` no longer cut pages here — they only drive
   * an informational `heightCapped` warning.
   */
  const computeSlices = useCallback(
    (layouts: PanelLayout[]): SliceBoundary[] => {
      const { maxSliceHeight, pageBreaks } = stateRef.current;
      const slices: SliceBoundary[] = [];
      if (layouts.length === 0) return slices;

      // Contiguous page ranges [start_k, start_{k+1}) in layouts index space.
      const starts = [
        0,
        ...normalizePageBreaks(pageBreaks, layouts.length),
        layouts.length,
      ];

      // Coordinates on each layout are already page-local, so baseline/moved
      // bottoms measure directly from the page's own top (0).
      const baseBottom = (l: PanelLayout) => l.baselineTop + l.blockHeight;
      const movedBottom = (l: PanelLayout) => l.top + l.blockHeight;

      for (let k = 0; k < starts.length - 1; k++) {
        const start = starts[k];
        const end = starts[k + 1]; // exclusive
        if (end <= start) continue;

        let baselineBottom = 0;
        let movedMax = 0;
        for (let i = start; i < end; i++) {
          baselineBottom = Math.max(baselineBottom, baseBottom(layouts[i]));
          movedMax = Math.max(movedMax, movedBottom(layouts[i]));
        }

        slices.push({
          index: k,
          startY: 0,
          baselineBottom,
          // Grow past the baseline to cover any panel dragged downward; append a
          // fixed empty band so pages aren't flush against the last panel.
          height: movedMax + PAGE_BOTTOM_PADDING_PX,
          startPanel: layouts[start].panel.panelIndex,
          endPanel: layouts[end - 1].panel.panelIndex,
          panelCount: end - start,
          // Informational only: this page's baseline content exceeds the soft
          // max height. Drives a status warning, never an auto-split.
          heightCapped: baselineBottom > maxSliceHeight,
        });
      }

      return slices;
    },
    []
  );

  /** Draw a single panel's ART ONLY onto ctx, offset by -originY. */
  const drawPanelArt = useCallback(
    (ctx: CanvasRenderingContext2D, layout: PanelLayout, originY: number) => {
      const img = imageCacheRef.current.get(layout.panel.imageRef);
      if (!img) return;
      ctx.drawImage(
        img,
        layout.artX,
        layout.artY - originY,
        layout.artWidth,
        layout.artHeight
      );
    },
    []
  );

  /**
   * Composite bubbles for a slice in a SEPARATE pass, decoupled from panel
   * membership. Iterates ALL bubbles across ALL panels and draws any whose
   * resolved (override-aware) strip-space rect intersects [sliceTop, sliceBottom]
   * — at rect.y - sliceTop — regardless of which slice its owner panel sits in.
   *
   * This fixes cross-slice clipping: a bubble dragged onto/over a seam (gutter)
   * is drawn into BOTH neighboring slice canvases, with the out-of-bounds parts
   * naturally clipped by each canvas. Uses the same getBubbleRect as the live
   * preview overlay, so preview and export stay pixel-consistent.
   */
  const drawBubblesForSlice = useCallback(
    (
      ctx: CanvasRenderingContext2D,
      layouts: PanelLayout[],
      sliceTop: number,
      sliceBottom: number,
      pageIndex: number
    ) => {
      const { bubbleOverrides, webtoonWidth, hiddenBubbleIds } = stateRef.current;
      const hidden = new Set(hiddenBubbleIds);
      for (const layout of layouts) {
        if (layout.pageIndex !== pageIndex) continue;
        const img = imageCacheRef.current.get(layout.panel.imageRef);
        const naturalW = layout.panel.naturalW ?? img?.naturalWidth ?? layout.artWidth;
        const naturalH = layout.panel.naturalH ?? img?.naturalHeight ?? layout.artHeight;
        for (const bubble of layout.panel.bubbles) {
          if (hidden.has(bubble.id)) continue;
          const bImg = bubble.imageRef
            ? imageCacheRef.current.get(bubble.imageRef)
            : undefined;
          if (!bImg) continue;
          const rect = getBubbleRect(
            layout,
            bubble,
            naturalW,
            naturalH,
            bubbleOverrides[bubble.id],
            webtoonWidth
          );
          // Skip bubbles entirely outside this slice's vertical band.
          if (rect.y + rect.h <= sliceTop || rect.y >= sliceBottom) continue;
          ctx.drawImage(bImg, rect.x, rect.y - sliceTop, rect.w, rect.h);
        }
      }
    },
    []
  );

  /**
   * Draw all SFX text overlays that intersect [sliceTop, sliceBottom] onto ctx.
   * Uses the same bubbleOverrides / hiddenBubbleIds maps as bubbles.
   */
  const drawSfxForSlice = useCallback(
    (
      ctx: CanvasRenderingContext2D,
      layouts: PanelLayout[],
      sliceTop: number,
      sliceBottom: number,
      pageIndex: number
    ) => {
      const { sfxItems, hiddenBubbleIds } = stateRef.current;
      const hidden = new Set(hiddenBubbleIds);
      for (const sfx of sfxItems) {
        if (hidden.has(sfx.id)) continue;
        let x: number;
        let y: number;
        // Page-scoped anchor (#465): posX is absolute strip X (X is not
        // paginated), posY is already page-local. Only draw on the anchored page.
        if (
          sfx.posPage !== undefined &&
          sfx.posX !== undefined &&
          sfx.posY !== undefined
        ) {
          if (sfx.posPage !== pageIndex) continue;
          x = sfx.posX;
          y = sfx.posY;
        } else {
          // Default: owner-panel center on its page (page-local coords).
          const layout = layouts.find(
            (l) => l.panel.panelIndex === sfx.ownerPanelIndex && l.pageIndex === pageIndex
          );
          if (!layout) continue;
          x = layout.artX + layout.artWidth / 2;
          y = layout.artY + layout.artHeight / 2;
        }

        const raster = getSfxRaster(sfx);
        const box = resolveWarpedSfxBox(sfx, raster);
        const halfH = box.height / 2;
        if (y + halfH <= sliceTop || y - halfH >= sliceBottom) continue;
        ctx.save();
        applySfxTransform(ctx, { x, y: y - sliceTop, rotation: sfx.rotation, skewX: sfx.skewX });
        ctx.drawImage(raster, -box.width / 2, -box.height / 2, box.width, box.height);
        ctx.restore();
      }
    },
    []
  );

  /**
   * Fill the canvas background as N equal-height horizontal sections, where N is
   * the panel count. Section i spans [i/N, (i+1)/N] of the full strip height and
   * is filled with `canvasSectionColors[i]` (falling back to `backgroundColor`).
   * These bands are pinned to fixed canvas fractions — independent of where each
   * panel actually sits — so a section colour stays put when a panel is moved or
   * scaled over it. Only the part of each section inside [regionTop, regionBottom]
   * is painted (so slice canvases get their overlapping slab); coordinates are
   * emitted in strip space minus `originY`.
   */
  const fillCanvasSections = useCallback(
    (
      ctx: CanvasRenderingContext2D,
      regionTop: number,
      regionBottom: number,
      originY: number,
      totalHeight: number,
      sectionCount: number
    ) => {
      const { webtoonWidth, backgroundColor, canvasSectionColors } = stateRef.current;
      // Base fill guarantees coverage (e.g. if sectionCount is 0).
      ctx.fillStyle = backgroundColor;
      ctx.fillRect(0, regionTop - originY, webtoonWidth, regionBottom - regionTop);
      const n = Math.max(1, sectionCount);
      const sectionH = totalHeight / n;
      for (let i = 0; i < n; i++) {
        const sectionTop = i * sectionH;
        const sectionBottom = i === n - 1 ? totalHeight : (i + 1) * sectionH;
        const t = Math.max(regionTop, sectionTop);
        const b = Math.min(regionBottom, sectionBottom);
        if (b <= t) continue;
        ctx.fillStyle = canvasSectionColors[i] || backgroundColor;
        ctx.fillRect(0, t - originY, webtoonWidth, b - t);
      }
    },
    []
  );

  /**
   * Render one slice to its own canvas: panel-art pass, then bubble pass.
   * `bakeOverlays` controls whether bubble/SFX images are drawn into the canvas.
   * The export path bakes them (true); the interactive preview leaves them out
   * (false) so the only on-screen copy is the draggable overlay — otherwise the
   * baked copy stays put while the overlay moves, showing a "duplicate" bubble.
   */
  const renderSliceCanvas = useCallback(
    (
      layouts: PanelLayout[],
      boundary: SliceBoundary,
      totalHeight: number,
      bakeOverlays = true,
      // Panel indices to LEAVE OUT of the bake (art + border). Used by the live
      // panel-drag preview so the dragged panel has no baked copy left behind
      // (only its moving overlay ghost represents it), matching how bubbles —
      // which are never baked — drag cleanly.
      excludePanelIndices?: Set<number>
    ): HTMLCanvasElement => {
      const { webtoonWidth } = stateRef.current;

      // A single panel may be taller than MAX_CANVAS_DIMENSION. Rather than
      // crop it, downscale the entire segment so the full art is preserved.
      const sliceScale =
        boundary.height > MAX_CANVAS_DIMENSION
          ? MAX_CANVAS_DIMENSION / boundary.height
          : 1;

      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(webtoonWidth * sliceScale));
      canvas.height = Math.max(1, Math.round(boundary.height * sliceScale));
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('Failed to acquire 2D canvas context');

      if (sliceScale !== 1) ctx.scale(sliceScale, sliceScale);

      // Page coordinates are page-local, so a page always starts at 0.
      const sliceTop = boundary.startY; // always 0 now
      const sliceBottom = boundary.startY + boundary.height;

      // Pass 0: equal-height canvas sections, page-local. Section colour keys are
      // now this page's own section indices (0..panelCount-1), not whole-strip.
      fillCanvasSections(ctx, 0, boundary.height, 0, boundary.height, boundary.panelCount);

      // Page membership is by pageIndex, so a member dragged down draws (and
      // grows this page) without a neighbouring page's panel ever leaking in.
      const isMember = (layout: PanelLayout) =>
        layout.pageIndex === boundary.index &&
        !excludePanelIndices?.has(layout.panel.panelIndex);

      // Pass 1: panel art for this slice's member panels.
      for (const layout of layouts) {
        if (!isMember(layout)) continue;
        drawPanelArt(ctx, layout, sliceTop);
      }

      // Pass 2: per-panel borders drawn inset over the art rect.
      const { panelOverrides } = stateRef.current;
      for (const layout of layouts) {
        if (!isMember(layout)) continue;
        const override = panelOverrides[layout.panel.panelIndex];
        const bw = override?.borderWidth ?? 0;
        if (bw <= 0) continue;
        const bc = override?.borderColor ?? '#000000';
        const sides = override?.borderSides ?? 'top-bottom';
        const target = override?.borderTarget ?? 'art';
        ctx.save();
        ctx.strokeStyle = bc;
        ctx.lineWidth = bw;
        const half = bw / 2;
        // Default: outline the full drawn art rect. For 'content', trim uniform
        // white margins by scaling the image's non-white bounds (natural px) into
        // art space; falls back to the art rect if the image isn't decoded yet.
        let x = layout.artX;
        let y = layout.artY - sliceTop;
        let w = layout.artWidth;
        let h = layout.artHeight;
        if (target === 'content') {
          const img = imageCacheRef.current.get(layout.panel.imageRef);
          const bounds = getContentBounds(layout.panel.imageRef);
          if (img && bounds) {
            const naturalW = img.naturalWidth || layout.panel.naturalW || layout.artWidth;
            const naturalH = img.naturalHeight || layout.panel.naturalH || layout.artHeight;
            const sx = layout.artWidth / Math.max(1, naturalW);
            const sy = layout.artHeight / Math.max(1, naturalH);
            x = layout.artX + bounds.x * sx;
            y = layout.artY - sliceTop + bounds.y * sy;
            w = bounds.w * sx;
            h = bounds.h * sy;
          }
        }
        if (sides === 'all') {
          ctx.strokeRect(x + half, y + half, w - bw, h - bw);
        } else {
          // top-bottom only
          ctx.beginPath();
          ctx.moveTo(x, y + half);
          ctx.lineTo(x + w, y + half);
          ctx.moveTo(x, y + h - half);
          ctx.lineTo(x + w, y + h - half);
          ctx.stroke();
        }
        ctx.restore();
      }

      // Passes 3–4 bake the bubble/SFX images in. Skipped for the interactive
      // preview, where the draggable overlays are the visible (and only) copy.
      if (bakeOverlays) {
        // Pass 3: bubbles belonging to this page.
        drawBubblesForSlice(ctx, layouts, 0, boundary.height, boundary.index);

        // Pass 4: SFX text overlays belonging to this page.
        drawSfxForSlice(ctx, layouts, 0, boundary.height, boundary.index);
      }

      return canvas;
    },
    [fillCanvasSections, drawPanelArt, drawBubblesForSlice, drawSfxForSlice, getContentBounds]
  );

  /**
   * Fit-to-container-width DISPLAY scale (strip px → preview px). The page
   * canvas is rendered at full resolution; this scalar only shrinks it to fit
   * the available container width. Downscale-only — never upscale (upscaling a
   * raster blurs), so the cap is 1. Falls back to 1 before the container is
   * measured (first paint), which a layout-effect corrects on the next frame.
   */
  const computeDisplayScale = useCallback((): number => {
    const { webtoonWidth } = stateRef.current;
    const containerW = previewContainerWidthRef.current;
    if (!containerW || containerW <= 0) return 1;
    return Math.min(1, containerW / Math.max(1, webtoonWidth));
  }, []);

  /**
   * Render ONE page (== one slice) of the strip into the preview at full
   * resolution and publish it. Only the current page's panels are drawn (via the
   * shared per-slice renderer), so each page sits well under the canvas cap and
   * renders at original size; `previewScale` is the fit-to-width display scale.
   * `pageStartYRef` records the page's strip-space top so overlays/drag math can
   * convert preview↔strip in page space. Reads slices/layouts from refs so a
   * pure page change re-renders without recomputing layout.
   */
  const renderPage = useCallback(
    async (pageIndex: number) => {
      const layouts = previewLayoutsRef.current;
      const slices = previewSlicesRef.current;
      if (layouts.length === 0 || slices.length === 0) return;
      const clamped = Math.min(Math.max(0, pageIndex), slices.length - 1);
      const boundary = slices[clamped];
      pageStartYRef.current = boundary.startY;
      currentPageRef.current = clamped;

      // Cache hit: this page was already rendered this session — show its blob
      // instantly, no re-render. (The display scale is applied via CSS, so a
      // resized container reuses the same full-res raster.)
      const entry = projectId ? composerRenderCache.get(projectId) : undefined;
      const cachedUrl = entry?.pages.get(clamped);
      if (cachedUrl) {
        if (entry) entry.currentPage = clamped;
        setPreviewDataUrl(cachedUrl);
        setPreviewScale(computeDisplayScale());
        setPreviewVersion((v) => v + 1);
        return;
      }

      // Cache miss: render this page. Reuse the export renderer, but DON'T bake
      // bubbles/SFX into the image — those are draggable overlays on top; baking
      // them too would leave a static copy behind when an overlay is dragged.
      const token = ++renderTokenRef.current;
      const canvas = renderSliceCanvas(
        layouts,
        boundary,
        previewTotalHeightRef.current,
        false
      );
      // Encode via toBlob (async, off the main thread in modern browsers) rather
      // than toDataURL (synchronous base64 on the main thread), so encoding a
      // full-resolution page never blocks the UI.
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob((b) => resolve(b), 'image/png')
      );
      // A newer render (page change, stitch, or invalidation) superseded this
      // run — discard the output and bail (we never created a URL yet).
      if (token !== renderTokenRef.current || !blob) return;
      const url = URL.createObjectURL(blob);
      // Memoize on the project's cache entry (created at stitch). The entry owns
      // the URL from here; it's revoked only when the entry is evicted/replaced.
      const liveEntry = projectId ? composerRenderCache.get(projectId) : undefined;
      if (liveEntry) {
        liveEntry.pages.set(clamped, url);
        liveEntry.currentPage = clamped;
      }
      // A real (full) render supersedes any transient drag preview; drop it.
      if (dragPreviewUrlRef.current) {
        URL.revokeObjectURL(dragPreviewUrlRef.current);
        dragPreviewUrlRef.current = null;
      }
      setPreviewDataUrl(url);
      setPreviewScale(computeDisplayScale());
      setPreviewVersion((v) => v + 1);
    },
    [projectId, renderSliceCanvas, computeDisplayScale]
  );

  /**
   * Render a TRANSIENT preview of the current page with one panel left out of
   * the bake, shown only while that panel is being dragged/resized. Without this
   * the dragged panel's baked copy would stay frozen at its old spot while the
   * overlay ghost moves — looking like the panel "won't move". The blob is owned
   * by `dragPreviewUrlRef` and revoked when the next render (drag-end re-stitch
   * or a fresh page) replaces it. It is NOT memoized into the page cache.
   */
  const renderPanelDragPreview = useCallback(
    (excludePanelIndex: number | number[]) => {
      const layouts = previewLayoutsRef.current;
      const slices = previewSlicesRef.current;
      if (layouts.length === 0 || slices.length === 0) return;
      const boundary = slices[Math.min(Math.max(0, currentPage), slices.length - 1)];
      if (!boundary) return;
      const excludeSet = new Set(
        Array.isArray(excludePanelIndex) ? excludePanelIndex : [excludePanelIndex]
      );
      const canvas = renderSliceCanvas(
        layouts,
        boundary,
        previewTotalHeightRef.current,
        false,
        excludeSet
      );
      // Tag this transient render. If a REAL render (drag-end re-stitch, page
      // change, invalidation) bumps the token before this async toBlob resolves,
      // discard the stale blob — otherwise a late drag preview (panel omitted)
      // could clobber the freshly-committed full render and blank the panel.
      const token = ++renderTokenRef.current;
      canvas.toBlob((blob) => {
        if (!blob || token !== renderTokenRef.current) return;
        const url = URL.createObjectURL(blob);
        if (dragPreviewUrlRef.current) URL.revokeObjectURL(dragPreviewUrlRef.current);
        dragPreviewUrlRef.current = url;
        setPreviewDataUrl(url);
      }, 'image/png');
    },
    [currentPage, renderSliceCanvas]
  );

  /**
   * Render the current page exactly as it will be EXPORTED — panel art, borders,
   * and BAKED bubble/SFX overlays — into a standalone image shown beside the
   * editor. Mirrors the export renderer (`bakeOverlays = true`), so it is a true
   * WYSIWYG of the slice that gets written out. The previous URL is revoked when
   * a newer render replaces it; token-guarded so a superseded async encode can
   * never clobber a fresher one.
   */
  const renderExportPreview = useCallback(async () => {
    const layouts = previewLayoutsRef.current;
    const slices = previewSlicesRef.current;
    if (layouts.length === 0 || slices.length === 0) return;
    const boundary =
      slices[Math.min(Math.max(0, currentPage), slices.length - 1)];
    if (!boundary) return;
    const token = ++exportRenderTokenRef.current;
    const canvas = renderSliceCanvas(
      layouts,
      boundary,
      previewTotalHeightRef.current,
      true
    );
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob((b) => resolve(b), 'image/png')
    );
    if (token !== exportRenderTokenRef.current || !blob) return;
    const url = URL.createObjectURL(blob);
    if (exportPreviewUrlRef.current)
      URL.revokeObjectURL(exportPreviewUrlRef.current);
    exportPreviewUrlRef.current = url;
    setExportPreviewDataUrl(url);
  }, [currentPage, renderSliceCanvas]);

  /**
   * Open/close the export popup's render loop. Turning it on renders the current
   * slice immediately; turning it off stops further re-renders (so edits with the
   * popup closed don't pay a full-res PNG encode).
   */
  const setExportPreviewActive = useCallback(
    (active: boolean) => {
      exportPreviewActiveRef.current = active;
      if (active) void renderExportPreview();
    },
    [renderExportPreview]
  );

  // Keep the baked export preview in sync with anything that changes the
  // exported pixels — page changes, re-stitches, and live bubble/SFX/panel/
  // colour edits (which mutate state without bumping previewVersion). Debounced
  // so dragging doesn't re-encode a full-resolution canvas on every move. Only
  // runs while the popup is open (see `setExportPreviewActive`).
  useEffect(() => {
    if (!exportPreviewActiveRef.current) return;
    if (previewLayoutsRef.current.length === 0) return;
    const t = setTimeout(() => {
      void renderExportPreview();
    }, 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    renderExportPreview,
    previewVersion,
    currentPage,
    state.bubbleOverrides,
    state.panelOverrides,
    state.sfxItems,
    state.hiddenBubbleIds,
    state.canvasSectionColors,
    state.backgroundColor,
  ]);

  // ── Stitch / Preview: compose the strip, then show the current page only ──
  const stitchPreview = useCallback(async () => {
    if (stateRef.current.panels.length === 0) return;
    dispatch({ type: 'SET_STITCHING', isStitching: true });
    dispatch({ type: 'SET_STATUS', statusMessage: 'Composing…' });
    try {
      // Layout is pure math (uses stored dims from #401) — no decode needed here.
      await preloadSfxFonts(stateRef.current.sfxItems);
      let { layouts, totalHeight } = computeLayout();
      let boundaries = computeSlices(layouts);
      setSliceBoundaries(boundaries);

      // Clamp the active page before decoding so we load the right page first.
      let page = Math.min(Math.max(0, currentPage), Math.max(0, boundaries.length - 1));
      if (page !== currentPage) setCurrentPage(page);

      // Decode only the current page's assets for first paint.
      dispatch({ type: 'SET_STATUS', statusMessage: 'Loading page…' });
      const hidden = new Set(stateRef.current.hiddenBubbleIds);
      const repairBefore = dimsRepairTokenRef.current;
      if (boundaries.length > 0) {
        await ensureImages(refsForSlice(layouts, boundaries[page], hidden));
      }

      // If decoding revealed stale persisted dims (wrong aspect from a prior
      // re-reframe), the layout/slices computed above used the bad dims. Recompute
      // now that imageCacheRef holds the real pixel sizes — computeLayout prefers
      // decoded dims — then ensure the (possibly shifted) current page's assets.
      if (dimsRepairTokenRef.current !== repairBefore) {
        ({ layouts, totalHeight } = computeLayout());
        boundaries = computeSlices(layouts);
        setSliceBoundaries(boundaries);
        page = Math.min(Math.max(0, currentPage), Math.max(0, boundaries.length - 1));
        if (page !== currentPage) setCurrentPage(page);
        if (boundaries.length > 0) {
          await ensureImages(refsForSlice(layouts, boundaries[page], hidden));
        }
      }

      // Warn (non-blocking) if any page's baseline content exceeds the soft max
      // height. Pages are never auto-split; the user adds a break if desired.
      const cappedPages = boundaries
        .filter((b) => b.heightCapped)
        .map((b) => b.index + 1);
      if (cappedPages.length > 0) {
        dispatch({
          type: 'SET_STATUS',
          statusMessage: `Page(s) ${cappedPages.join(', ')} exceed max height — consider adding a page break.`,
        });
      }

      // ── Placement-based bubble position seeding ──────────────────────────
      // After the layout is known, compute initial strip-space positions for
      // bubbles that belong to placement-aware panels and have no user override.
      // SEED_BUBBLE_OVERRIDES is a no-op for ids already in bubbleOverrides.
      const seeds: Record<string, { relX: number; relY: number }> = {};
      for (const layout of layouts) {
        const { placement } = layout.panel;
        if (!placement) continue;
        const img = imageCacheRef.current.get(layout.panel.imageRef);
        const naturalW = img?.naturalWidth || layout.artWidth;
        const naturalH = img?.naturalHeight || layout.artHeight;
        for (const bubble of layout.panel.bubbles) {
          const rect = getBubbleAutoRect(layout, bubble, naturalW, naturalH);
          // Seed panel-relative so seeded bubbles follow their panel too.
          seeds[bubble.id] = toRelPos(rect.x, rect.y, layout);
        }
      }
      if (Object.keys(seeds).length > 0) {
        dispatch({ type: 'SEED_BUBBLE_OVERRIDES', seeds });
      }

      // Stash the full layout/slice plan so page changes re-render cheaply.
      previewLayoutsRef.current = layouts;
      previewSlicesRef.current = boundaries;
      previewTotalHeightRef.current = totalHeight;

      // (Re)seed the in-session render cache: install a fresh skeleton with an
      // empty page map. renderPage fills pages lazily; a remount rehydrates
      // layout + images + the viewed page without re-decoding/re-rendering.
      // The PREVIOUS entry's blobs are revoked only after the new page is ready
      // (below), so the currently-shown page never points at a revoked URL.
      const prevEntry = projectId ? composerRenderCache.get(projectId) : undefined;
      if (projectId) {
        composerRenderCache.set(projectId, {
          scale: computeDisplayScale(),
          layouts,
          slices: boundaries,
          totalHeight,
          pages: new Map(),
          currentPage: page,
          images: new Map(imageCacheRef.current),
          signature: composerPanelsSignature(stateRef.current.panels),
        });
      }

      await renderPage(page);
      // The new page is now shown; safe to release the previous render's blobs.
      if (prevEntry) prevEntry.pages.forEach((u) => URL.revokeObjectURL(u));
      setPreviewFresh(true);
      dispatch({
        type: 'SET_STATUS',
        statusMessage: `Composed ${layouts.length} panels into ${boundaries.length} slice(s).`,
      });

      // Background-decode remaining pages so navigation is instant when the user
      // gets there. Uses requestIdleCallback when available so it doesn't compete
      // with the just-rendered page or any pending interaction.
      if (boundaries.length > 1) {
        const remaining = boundaries.map((_, i) => i).filter((i) => i !== page);
        let idx = 0;
        const decodeNext = async () => {
          if (idx >= remaining.length) return;
          const i = remaining[idx++];
          await ensureImages(refsForSlice(layouts, boundaries[i], hidden)).catch(console.warn);
          void decodeNext();
        };
        const schedule =
          typeof requestIdleCallback !== 'undefined'
            ? (fn: () => void) => requestIdleCallback(fn)
            : (fn: () => void) => setTimeout(fn, 0);
        schedule(() => { void decodeNext(); });
      }
    } catch (err) {
      console.error('Stitch preview failed:', err);
      dispatch({ type: 'SET_STATUS', statusMessage: 'Stitch failed. See console.' });
    } finally {
      dispatch({ type: 'SET_STITCHING', isStitching: false });
    }
  }, [
    ensureImages,
    computeLayout,
    computeSlices,
    renderPage,
    computeDisplayScale,
    currentPage,
    projectId,
  ]);

  // ── Reload from Reframe + Stitch in one action ───────────────────────────
  // Re-pulls the latest reframe/bubbles/colorizer data, then stitches the strip
  // once the reload settles. The reload runs via the load effect (driven by
  // reloadNonce), so we arm a one-shot gate and fire stitchPreview only after we
  // have observed isLoading go true (load started) and then false (load done) —
  // otherwise the effect would fire before the reload begins.
  const stitchAfterReloadRef = useRef<'idle' | 'armed' | 'loading'>('idle');
  const reloadAndStitch = useCallback(() => {
    stitchAfterReloadRef.current = 'armed';
    reloadFromReframe();
  }, [reloadFromReframe]);

  useEffect(() => {
    const phase = stitchAfterReloadRef.current;
    if (phase === 'idle') return;
    if (phase === 'armed') {
      // Wait until the reload actually starts before tracking its completion.
      if (state.isLoading) stitchAfterReloadRef.current = 'loading';
      return;
    }
    // phase === 'loading': fire once the reload finishes.
    if (!state.isLoading) {
      stitchAfterReloadRef.current = 'idle';
      void stitchPreview();
    }
  }, [state.isLoading, stitchPreview]);

  /** Switch the visible preview page (clamped). Cached pages show instantly;
   *  an unseen page renders once (async) and is then memoized for next time. */
  const goToPage = useCallback(
    (pageIndex: number) => {
      const slices = previewSlicesRef.current;
      if (slices.length === 0) return;
      const clamped = Math.min(Math.max(0, pageIndex), slices.length - 1);
      setCurrentPage(clamped);
      // Ensure this page's images are decoded before rendering. Already-cached
      // refs are skipped instantly; only truly missing ones are fetched.
      const hidden = new Set(stateRef.current.hiddenBubbleIds);
      const refs = refsForSlice(previewLayoutsRef.current, slices[clamped], hidden);
      void ensureImages(refs).then(() => renderPage(clamped)).catch(console.error);
    },
    [ensureImages, renderPage]
  );

  /**
   * Report the preview container's measured width so the display scale can fit
   * the current page to it. Re-renders the page if the scale actually changed
   * (e.g. on container resize) so overlays and the raster stay aligned.
   */
  const setPreviewContainerWidth = useCallback(
    (width: number) => {
      if (width <= 0 || width === previewContainerWidthRef.current) return;
      previewContainerWidthRef.current = width;
      const next = computeDisplayScale();
      setPreviewScale((prev) => (prev === next ? prev : next));
    },
    [computeDisplayScale]
  );

  // ── Slice & Export: render each slice, upload to S3, ZIP + persist ───────
  const sliceAndExport = useCallback(async () => {
    if (stateRef.current.panels.length === 0) return;
    dispatch({ type: 'SET_EXPORTING', isExporting: true });
    dispatch({ type: 'SET_STATUS', statusMessage: 'Preparing slices…' });
    try {
      await ensureImages();
      await preloadSfxFonts(stateRef.current.sfxItems);
      const { layouts, totalHeight } = computeLayout();
      const boundaries = computeSlices(layouts);
      setSliceBoundaries(boundaries);

      const zip = new JSZip();

      // Pipeline render → encode → upload: as soon as a blob is ready, kick off its
      // upload (bounded to 3 concurrent S3 calls) while the next slice is rendering.
      const UPLOAD_CONCURRENCY = 3;
      let activeUploads = 0;
      const uploadWaiters: Array<() => void> = [];
      function acquireUploadSlot(): Promise<void> {
        if (activeUploads < UPLOAD_CONCURRENCY) {
          activeUploads++;
          return Promise.resolve();
        }
        return new Promise<void>((resolve) => uploadWaiters.push(() => { activeUploads++; resolve(); }));
      }
      function releaseUploadSlot() {
        activeUploads--;
        uploadWaiters.shift()?.();
      }

      const results: (WebtoonSliceManifestItem | null)[] = new Array(boundaries.length).fill(null);
      const uploadPromises: Promise<void>[] = [];
      let uploadDone = 0;

      for (let i = 0; i < boundaries.length; i++) {
        const boundary = boundaries[i];
        dispatch({
          type: 'SET_STATUS',
          statusMessage: `Rendering slice ${boundary.index + 1}/${boundaries.length}…`,
        });
        const canvas = renderSliceCanvas(layouts, boundary, totalHeight);
        const blob = await new Promise<Blob | null>((resolve) =>
          canvas.toBlob((b) => resolve(b), 'image/png')
        );
        if (!blob) {
          console.warn(`Slice ${boundary.index} produced no blob; skipping.`);
          continue;
        }
        zip.file(`slice_${boundary.index + 1}.png`, blob);

        // Fire upload without awaiting — next render starts immediately.
        const slotIndex = i;
        const { width, height } = canvas;
        uploadPromises.push(
          (async () => {
            await acquireUploadSlot();
            try {
              const done = ++uploadDone;
              dispatch({
                type: 'SET_STATUS',
                statusMessage: `Uploading slice ${done}/${boundaries.length}…`,
              });
              const { url, key } = await uploadWebtoonSliceImage(
                projectId,
                boundary.index,
                blob,
                'image/png'
              );
              results[slotIndex] = {
                index: boundary.index,
                url,
                key,
                width,
                height,
                startPanel: boundary.startPanel,
                endPanel: boundary.endPanel,
              };
            } finally {
              releaseUploadSlot();
            }
          })()
        );
      }

      // Wait for all in-flight uploads to finish.
      await Promise.all(uploadPromises);
      const manifest = results.filter((r): r is WebtoonSliceManifestItem => r !== null).sort(
        (a, b) => a.index - b.index
      );

      dispatch({ type: 'SET_SLICES', slices: manifest });

      // Persist settings + manifest.
      const s = stateRef.current;
      await saveWebtoonComposer(projectId, {
        panelOrder: s.panelOrder,
        pageBreaks: s.pageBreaks,
        pageBreaksUserEdited: s.pageBreaksUserEdited,
        gutterPx: s.gutterPx,
        backgroundColor: s.backgroundColor,
        canvasSectionColors: s.canvasSectionColors,
        perPanelPadding: s.perPanelPadding,
        webtoonWidth: s.webtoonWidth,
        maxSliceHeight: s.maxSliceHeight,
        panelsPerPage: s.panelsPerPage,
        bubbleOverrides: s.bubbleOverrides,
        hiddenBubbleIds: s.hiddenBubbleIds,
        sfxItems: s.sfxItems,
        slices: manifest,
      }).catch(console.error);

      // Trigger browser ZIP download.
      dispatch({ type: 'SET_STATUS', statusMessage: 'Building ZIP…' });
      const content = await zip.generateAsync({ type: 'blob' });
      triggerBlobDownload(
        content,
        `webtoon-slices-${new Date().toISOString().slice(0, 10)}.zip`
      );

      dispatch({
        type: 'SET_STATUS',
        statusMessage: `Exported ${manifest.length} slice(s) to S3 and ZIP.`,
      });
    } catch (err) {
      console.error('Slice & export failed:', err);
      dispatch({ type: 'SET_STATUS', statusMessage: 'Export failed. See console.' });
    } finally {
      dispatch({ type: 'SET_EXPORTING', isExporting: false });
    }
  }, [projectId, ensureImages, computeLayout, computeSlices, renderSliceCanvas]);

  // ── Export separated PNG layers + manifest.json for an external editor ────
  // Per page: a clean background PNG, one clean panel-art PNG per panel, one PNG
  // per speech/narration bubble crop, a combined SFX PNG, and a fully-baked
  // composite PNG for reference. A manifest.json records every layer's page-local
  // rect (pixels + 0–1 fractions), text, and kind so the crops can be repositioned
  // and re-composited. All coordinates match the exported PNG pixels (post the
  // same downscale renderSliceCanvas applies), so pages stay under the canvas cap.
  // `selectedPageIndices` (0-based boundary indices) restricts the export to those
  // pages; undefined/empty exports every page.
  const exportLayers = useCallback(async (selectedPageIndices?: number[]) => {
    if (stateRef.current.panels.length === 0) return;
    dispatch({ type: 'SET_EXPORTING', isExporting: true });
    try {
      await ensureImages();
      await preloadSfxFonts(stateRef.current.sfxItems);
      const { layouts, totalHeight } = computeLayout();
      const allBoundaries = computeSlices(layouts);
      const selected =
        selectedPageIndices && selectedPageIndices.length > 0
          ? new Set(selectedPageIndices)
          : null;
      const boundaries = selected
        ? allBoundaries.filter((b) => selected.has(b.index))
        : allBoundaries;
      if (boundaries.length === 0) return;

      const zip = new JSZip();
      const { webtoonWidth, bubbleOverrides, hiddenBubbleIds } = stateRef.current;
      const hidden = new Set(hiddenBubbleIds);

      const makeCanvas = (w: number, h: number) => {
        const c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(w));
        c.height = Math.max(1, Math.round(h));
        return c;
      };
      const toBlob = (c: HTMLCanvasElement): Promise<Blob | null> =>
        new Promise((resolve) => c.toBlob((b) => resolve(b), 'image/png'));

      const manifestPages: unknown[] = [];

      for (const boundary of boundaries) {
        dispatch({
          type: 'SET_STATUS',
          statusMessage: `Exporting page ${boundary.index + 1}/${boundaries.length}…`,
        });
        // Ensure this page's panel + bubble images are decoded before drawing.
        await ensureImages(refsForSlice(layouts, boundary, hidden));

        // Mirror renderSliceCanvas's downscale so layer coords match the exported
        // PNG pixels and no page exceeds the canvas cap.
        const sliceScale =
          boundary.height > MAX_CANVAS_DIMENSION
            ? MAX_CANVAS_DIMENSION / boundary.height
            : 1;
        const pageW = Math.max(1, Math.round(webtoonWidth * sliceScale));
        const pageH = Math.max(1, Math.round(boundary.height * sliceScale));
        const dir = `page_${boundary.index + 1}`;

        const rectFrac = (r: { x: number; y: number; w: number; h: number }) => ({
          x: r.x / Math.max(1, pageW),
          y: r.y / Math.max(1, pageH),
          w: r.w / Math.max(1, pageW),
          h: r.h / Math.max(1, pageH),
        });
        const addPng = async (path: string, canvas: HTMLCanvasElement) => {
          const blob = await toBlob(canvas);
          if (blob) zip.file(path, blob);
          return !!blob;
        };

        // Background (section colours / base fill), page-local.
        const bgCanvas = makeCanvas(pageW, pageH);
        const bgCtx = bgCanvas.getContext('2d');
        if (bgCtx) {
          if (sliceScale !== 1) bgCtx.scale(sliceScale, sliceScale);
          fillCanvasSections(bgCtx, 0, boundary.height, 0, boundary.height, boundary.panelCount);
        }
        const bgFile = (await addPng(`${dir}/background.png`, bgCanvas)) ? `${dir}/background.png` : null;

        const manifestPanels: unknown[] = [];

        for (const layout of layouts) {
          if (layout.pageIndex !== boundary.index) continue;
          const n = layout.panel.panelIndex + 1;

          // Clean panel art (no bubbles baked in).
          let panelFile: string | null = null;
          let panelRect: { x: number; y: number; w: number; h: number } | null = null;
          const pImg = imageCacheRef.current.get(layout.panel.imageRef);
          if (pImg) {
            const aw = Math.max(1, Math.round(layout.artWidth * sliceScale));
            const ah = Math.max(1, Math.round(layout.artHeight * sliceScale));
            const ac = makeCanvas(aw, ah);
            ac.getContext('2d')?.drawImage(pImg, 0, 0, aw, ah);
            panelRect = {
              x: Math.round(layout.artX * sliceScale),
              y: Math.round((layout.artY - boundary.startY) * sliceScale),
              w: aw,
              h: ah,
            };
            const path = `${dir}/panel_${n}.png`;
            if (await addPng(path, ac)) panelFile = path;
          }

          const naturalW = layout.panel.naturalW ?? pImg?.naturalWidth ?? layout.artWidth;
          const naturalH = layout.panel.naturalH ?? pImg?.naturalHeight ?? layout.artHeight;
          const manifestBubbles: unknown[] = [];
          let m = 0;
          for (const bubble of layout.panel.bubbles) {
            if (hidden.has(bubble.id)) continue;
            const bImg = bubble.imageRef ? imageCacheRef.current.get(bubble.imageRef) : undefined;
            if (!bImg) continue;
            const r = getBubbleRect(
              layout,
              bubble,
              naturalW,
              naturalH,
              bubbleOverrides[bubble.id],
              webtoonWidth
            );
            // Skip bubbles fully outside this page's vertical band.
            if (r.y + r.h <= boundary.startY || r.y >= boundary.startY + boundary.height) continue;
            m += 1;
            const bw = Math.max(1, Math.round(r.w * sliceScale));
            const bh = Math.max(1, Math.round(r.h * sliceScale));
            const bc = makeCanvas(bw, bh);
            bc.getContext('2d')?.drawImage(bImg, 0, 0, bw, bh);
            const path = `${dir}/bubbles/panel_${n}_${m}.png`;
            const wrote = await addPng(path, bc);
            const rect = {
              x: Math.round(r.x * sliceScale),
              y: Math.round((r.y - boundary.startY) * sliceScale),
              w: bw,
              h: bh,
            };
            manifestBubbles.push({
              file: wrote ? path : null,
              id: bubble.id,
              text: bubble.text ?? '',
              kind: bubble.kind ?? 'speech',
              rect,
              rectFrac: rectFrac(rect),
            });
          }

          manifestPanels.push({
            panelIndex: layout.panel.panelIndex,
            file: panelFile,
            rect: panelRect,
            rectFrac: panelRect ? rectFrac(panelRect) : null,
            bubbles: manifestBubbles,
          });
        }

        // Combined SFX layer (transforms/warps baked in by drawSfxForSlice).
        const sfxCanvas = makeCanvas(pageW, pageH);
        const sfxCtx = sfxCanvas.getContext('2d');
        if (sfxCtx) {
          if (sliceScale !== 1) sfxCtx.scale(sliceScale, sliceScale);
          drawSfxForSlice(sfxCtx, layouts, 0, boundary.height, boundary.index);
        }
        const sfxFile = (await addPng(`${dir}/sfx.png`, sfxCanvas)) ? `${dir}/sfx.png` : null;

        // Fully-baked composite for reference / preview.
        const composite = renderSliceCanvas(layouts, boundary, totalHeight, true);
        const compFile = (await addPng(`${dir}/composite.png`, composite)) ? `${dir}/composite.png` : null;

        manifestPages.push({
          page: boundary.index + 1,
          width: pageW,
          height: pageH,
          background: bgFile,
          sfx: sfxFile,
          composite: compFile,
          panels: manifestPanels,
        });
      }

      const manifest = {
        version: 1,
        description:
          'Webtoon composer layers. Per page: clean panel-art PNGs + individual bubble-crop PNGs positioned by rect/rectFrac (top-left origin, page-local pixels). background/sfx/composite are full-page PNGs. Stack: background < panels < bubbles < sfx.',
        pageCount: boundaries.length,
        pages: manifestPages,
      };
      zip.file('manifest.json', JSON.stringify(manifest, null, 2));

      dispatch({ type: 'SET_STATUS', statusMessage: 'Building ZIP…' });
      const content = await zip.generateAsync({ type: 'blob' });
      triggerBlobDownload(
        content,
        `webtoon-layers-${new Date().toISOString().slice(0, 10)}.zip`
      );
      dispatch({
        type: 'SET_STATUS',
        statusMessage: `Exported ${boundaries.length} page(s) of layers.`,
      });
    } catch (err) {
      console.error('Layers export failed:', err);
      dispatch({ type: 'SET_STATUS', statusMessage: 'Layers export failed. See console.' });
    } finally {
      dispatch({ type: 'SET_EXPORTING', isExporting: false });
    }
  }, [
    ensureImages,
    computeLayout,
    computeSlices,
    renderSliceCanvas,
    fillCanvasSections,
    drawSfxForSlice,
  ]);

  // ── Re-download the most recent ZIP straight from S3 slice manifest ──────
  const downloadZip = useCallback(async () => {
    const slices = stateRef.current.slices;
    if (slices.length === 0) return;
    dispatch({ type: 'SET_STATUS', statusMessage: 'Fetching slices…' });
    try {
      const zip = new JSZip();
      for (const slice of slices) {
        const fetchUrl = toProxyUrl(slice.url);
        const res = await fetch(fetchUrl);
        if (!res.ok) continue;
        zip.file(`slice_${slice.index + 1}.png`, await res.blob());
      }
      const content = await zip.generateAsync({ type: 'blob' });
      triggerBlobDownload(
        content,
        `webtoon-slices-${new Date().toISOString().slice(0, 10)}.zip`
      );
      dispatch({ type: 'SET_STATUS', statusMessage: '' });
    } catch (err) {
      console.error('Download ZIP failed:', err);
    }
  }, []);

  /**
   * Upload the current preview pages to S3 and persist them in Firestore so
   * the preview survives a page refresh. Only available when the preview is
   * fresh (i.e. after a stitch). Pages already rendered are fetched from the
   * object-URL cache; unrendered pages are rendered on demand.
   */
  const savePreviewCache = useCallback(async () => {
    if (!previewFresh || stateRef.current.panels.length === 0) return;
    const layouts = previewLayoutsRef.current;
    const slices = previewSlicesRef.current;
    const totalHeight = previewTotalHeightRef.current;
    if (layouts.length === 0 || slices.length === 0) return;

    setIsSavingPreview(true);
    dispatch({ type: 'SET_STATUS', statusMessage: 'Saving preview…' });
    try {
      const hidden = new Set(stateRef.current.hiddenBubbleIds);
      const entry = composerRenderCache.get(projectId);
      const pageUrls: string[] = [];

      for (let i = 0; i < slices.length; i++) {
        let blob: Blob | null = null;
        const cachedUrl = entry?.pages.get(i);
        // Prefer the already-rendered blob URL so we don't re-render.
        if (cachedUrl && cachedUrl.startsWith('blob:')) {
          const res = await fetch(cachedUrl);
          if (res.ok) blob = await res.blob();
        }
        // Fall back to rendering this page fresh (not yet visited by the user).
        if (!blob) {
          await ensureImages(refsForSlice(layouts, slices[i], hidden));
          const canvas = renderSliceCanvas(layouts, slices[i], totalHeight, false);
          blob = await new Promise<Blob | null>((resolve) =>
            canvas.toBlob((b) => resolve(b), 'image/png')
          );
        }
        if (!blob) continue;

        dispatch({
          type: 'SET_STATUS',
          statusMessage: `Saving page ${i + 1}/${slices.length}…`,
        });
        const { key } = await uploadWebtoonPreviewPageImage(projectId, i, blob);
        pageUrls.push(key);
      }

      const s = stateRef.current;
      const signature = buildPreviewSignature(
        s.panels,
        s.panelOrder,
        s.gutterPx,
        s.backgroundColor,
        s.canvasSectionColors,
        s.perPanelPadding,
        s.webtoonWidth,
        s.maxSliceHeight,
        s.panelsPerPage,
        s.panelOverrides,
        s.pageBreaks
      );
      const serializedLayouts: SavedPreviewLayout[] = layouts.map((l) => ({
        panelIndex: l.panel.panelIndex,
        baselineTop: l.baselineTop,
        top: l.top,
        blockHeight: l.blockHeight,
        artX: l.artX,
        artY: l.artY,
        artWidth: l.artWidth,
        artHeight: l.artHeight,
        pageIndex: l.pageIndex,
      }));

      await saveWebtoonComposer(projectId, {
        savedPreview: { signature, layouts: serializedLayouts, slices, totalHeight, pageUrls },
      });

      // Delete pages orphaned by a shrink in page count. The Firestore doc now
      // references page_0..page_{N-1}; any page_i with i >= N from a previous,
      // larger save is no longer referenced and must be removed from S3.
      const prevCount = savedPageCountRef.current;
      if (prevCount > pageUrls.length) {
        await Promise.all(
          Array.from({ length: prevCount - pageUrls.length }, (_, k) =>
            deleteWebtoonPreviewPageImage(projectId, pageUrls.length + k).catch((err) =>
              console.error(`Failed to delete orphaned preview page ${pageUrls.length + k}:`, err)
            )
          )
        );
      }
      savedPageCountRef.current = pageUrls.length;

      dispatch({
        type: 'SET_STATUS',
        statusMessage: `Preview saved (${pageUrls.length} page(s)).`,
      });
    } catch (err) {
      console.error('Save preview failed:', err);
      dispatch({ type: 'SET_STATUS', statusMessage: 'Save preview failed. See console.' });
    } finally {
      setIsSavingPreview(false);
    }
  }, [projectId, previewFresh, ensureImages, renderSliceCanvas]);

  // ── Drag-to-reorder: move panelIndex `from` to before/at `to` position ───
  const reorderPanels = useCallback((fromIndex: number, toIndex: number) => {
    const order = [...stateRef.current.panelOrder];
    if (fromIndex < 0 || fromIndex >= order.length) return;
    if (toIndex < 0 || toIndex >= order.length) return;
    const [moved] = order.splice(fromIndex, 1);
    order.splice(toIndex, 0, moved);
    // A major reorder can leave stored `pageBreaks` positions stale (a break now
    // falls at a different panel). #467/v1 intentionally does NOT auto-re-seed
    // breaks here (out of scope); `normalizePageBreaks` still drops any break
    // that ends up out-of-range if the panel count shrinks.
    dispatch({ type: 'SET_PANEL_ORDER', panelOrder: order });
  }, []);

  // ── Derive draggable bubble overlays for the interactive preview ─────────
  // Recomputes when a stitch happens (previewVersion) or overrides/scale
  // change, so the overlay reflects live positions without re-stitching.
  const bubbleOverlays = useMemo<BubbleOverlay[]>(() => {
    const layouts = previewLayoutsRef.current;
    if (layouts.length === 0) return [];
    // Only the current page's panels are in the DOM, and their coordinates are
    // already page-local (origin 0), so no pageTop subtraction is needed —
    // filter by pageIndex and scale directly to preview px.
    const hidden = new Set(state.hiddenBubbleIds);
    const overlays: BubbleOverlay[] = [];
    for (const layout of layouts) {
      if (layout.pageIndex !== currentPage) continue;
      const img = imageCacheRef.current.get(layout.panel.imageRef);
      const naturalW = img?.naturalWidth || layout.artWidth;
      const naturalH = img?.naturalHeight || layout.artHeight;
      for (const bubble of layout.panel.bubbles) {
        if (!bubble.imageRef) continue;
        if (hidden.has(bubble.id)) continue;
        const rect = getBubbleRect(
          layout,
          bubble,
          naturalW,
          naturalH,
          state.bubbleOverrides[bubble.id],
          state.webtoonWidth
        );
        overlays.push({
          bubbleId: bubble.id,
          src: toProxyUrl(bubble.imageRef),
          left: rect.x * previewScale,
          top: rect.y * previewScale,
          width: rect.w * previewScale,
          height: rect.h * previewScale,
          hasOverride: !!state.bubbleOverrides[bubble.id],
          kind: bubble.kind ?? 'speech',
          scale: state.bubbleOverrides[bubble.id]?.scale ?? 1,
          scaleX:
            state.bubbleOverrides[bubble.id]?.scaleX ??
            state.bubbleOverrides[bubble.id]?.scale ??
            1,
          scaleY:
            state.bubbleOverrides[bubble.id]?.scaleY ??
            state.bubbleOverrides[bubble.id]?.scale ??
            1,
        });
      }
    }
    // Append SFX overlays for the current page only (owner panel on this page).
    for (const sfx of state.sfxItems) {
      if (hidden.has(sfx.id)) continue;
      let stripX: number;
      let stripY: number;
      const hasAnchor =
        sfx.posPage !== undefined &&
        sfx.posX !== undefined &&
        sfx.posY !== undefined;
      // Page-scoped anchor (#465): posX absolute strip X, posY page-local Y.
      if (hasAnchor) {
        if (sfx.posPage !== currentPage) continue;
        stripX = sfx.posX as number;
        stripY = sfx.posY as number;
      } else {
        const layout = previewLayoutsRef.current.find(
          (l) => l.panel.panelIndex === sfx.ownerPanelIndex && l.pageIndex === currentPage
        );
        if (!layout) continue;
        stripX = layout.artX + layout.artWidth / 2;
        stripY = layout.artY + layout.artHeight / 2;
      }
      const box = resolveWarpedSfxBox(sfx, getSfxRaster(sfx));
      const stripW = box.width;
      const stripH = box.height;
      overlays.push({
        bubbleId: sfx.id,
        src: '',
        left: (stripX - stripW / 2) * previewScale,
        top: (stripY - stripH / 2) * previewScale,
        width: stripW * previewScale,
        height: stripH * previewScale,
        hasOverride: hasAnchor,
        kind: 'sfx',
        scale: 1,
        scaleX: 1,
        scaleY: 1,
      });
    }

    return overlays;
    // previewVersion intentionally included to refresh after a stitch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    previewVersion,
    previewScale,
    currentPage,
    state.bubbleOverrides,
    state.webtoonWidth,
    state.hiddenBubbleIds,
    state.sfxItems,
  ]);

  // ── Derive draggable panel overlays for the interactive preview ──────────
  // One box per laid-out panel, in preview px, matching the baked art rect.
  const panelOverlays = useMemo<PanelOverlay[]>(() => {
    const layouts = previewLayoutsRef.current;
    if (layouts.length === 0) return [];
    // Restrict to the current page's panels (by pageIndex). Coordinates are
    // already page-local, so position directly (top = artY × scale) with no
    // pageTop subtraction.
    return layouts
      .filter((layout) => layout.pageIndex === currentPage)
      .map((layout) => {
        const override = state.panelOverrides[layout.panel.panelIndex];
        // Clamp top to 0 so panels with a negative artY offset (e.g. moved upward)
        // don't render above the preview image and block adjacent UI.
        const top = Math.max(0, layout.artY * previewScale);
        return {
          panelIndex: layout.panel.panelIndex,
          src: toProxyUrl(layout.panel.imageRef),
          left: layout.artX * previewScale,
          top,
          width: layout.artWidth * previewScale,
          height: layout.artHeight * previewScale,
          hasOverride: !!override,
          scale: override?.scale ?? 1,
          offsetX: override?.offsetX ?? 0,
          offsetY: override?.offsetY ?? 0,
        };
      });
    // previewVersion refreshes after a stitch (when layouts are recomputed).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previewVersion, previewScale, currentPage, state.panelOverrides]);

  /** Persist current overrides to Firestore (debounced; called on drag-end). */
  const scheduleOverrideSave = useCallback(() => {
    if (overrideSaveTimerRef.current) clearTimeout(overrideSaveTimerRef.current);
    overrideSaveTimerRef.current = setTimeout(() => {
      saveWebtoonComposer(projectId, {
        bubbleOverrides: stateRef.current.bubbleOverrides,
      }).catch(console.error);
    }, 600);
  }, [projectId]);

  /** Persist current panel transforms to Firestore (debounced; on drag-end). */
  const schedulePanelSave = useCallback(() => {
    if (panelSaveTimerRef.current) clearTimeout(panelSaveTimerRef.current);
    panelSaveTimerRef.current = setTimeout(() => {
      saveWebtoonComposer(projectId, {
        panelOverrides: stateRef.current.panelOverrides,
      }).catch(console.error);
    }, 600);
  }, [projectId]);

  /** Persist current SFX items to Firestore (debounced; called after any SFX edit). */
  const scheduleSfxSave = useCallback(() => {
    if (sfxSaveTimerRef.current) clearTimeout(sfxSaveTimerRef.current);
    sfxSaveTimerRef.current = setTimeout(() => {
      saveWebtoonComposer(projectId, {
        sfxItems: stateRef.current.sfxItems,
      }).catch(console.error);
    }, 600);
  }, [projectId]);

  /**
   * Persist the full undo/redo-affected slice set after UNDO/REDO (debounced).
   * Writes the whole persisted-slice subset rather than a diff, so rapid
   * undo/redo bursts collapse into one write and nothing is missed — the
   * config fields (panelOrder/gutterPx/etc.) are already re-persisted by the
   * effect above on every state change including UNDO/REDO, so re-saving them
   * here is harmless redundancy, not a correctness requirement.
   */
  const scheduleHistorySave = useCallback(() => {
    if (historySaveTimerRef.current) clearTimeout(historySaveTimerRef.current);
    historySaveTimerRef.current = setTimeout(() => {
      const s = stateRef.current;
      saveWebtoonComposer(projectId, {
        bubbleOverrides: s.bubbleOverrides,
        panelOverrides: s.panelOverrides,
        sfxItems: s.sfxItems,
        hiddenBubbleIds: s.hiddenBubbleIds,
        canvasSectionColors: s.canvasSectionColors,
        panelOrder: s.panelOrder,
        pageBreaks: s.pageBreaks,
        pageBreaksUserEdited: s.pageBreaksUserEdited,
        gutterPx: s.gutterPx,
        backgroundColor: s.backgroundColor,
        perPanelPadding: s.perPanelPadding,
        webtoonWidth: s.webtoonWidth,
        maxSliceHeight: s.maxSliceHeight,
        panelsPerPage: s.panelsPerPage,
      }).catch(console.error);
    }, 600);
  }, [projectId]);

  // Set when a panel transform changes so the post-render effect re-stitches the
  // baked preview (panels are drawn into the canvas, so a move/scale needs a
  // re-bake — and panels below must re-stack via computeLayout). Declared here
  // (rather than solely at its original site further down) so undo/redo can
  // set it before the ref's declaration would otherwise be reached.
  const pendingPanelRestitchRef = useRef(false);

  /** Undo the last checkpointed edit, then persist the reverted slices. */
  const undo = useCallback(() => {
    // A panel-transform undo needs the ref-gated restitch effect (below) to
    // fire even though it bypasses commitPanelTransform/setPanelBorder/
    // resetPanelOverrides, which are the only other places that set this flag.
    pendingPanelRestitchRef.current = true;
    historyUndo();
    scheduleHistorySave();
  }, [historyUndo, scheduleHistorySave]);

  /** Redo the last undone edit, then persist the restored slices. */
  const redo = useCallback(() => {
    pendingPanelRestitchRef.current = true;
    historyRedo();
    scheduleHistorySave();
  }, [historyRedo, scheduleHistorySave]);

  /**
   * Update a bubble's override from a PREVIEW-space delta drag. dxPreview/
   * dyPreview are pixel deltas in preview space; they are converted back to
   * absolute strip space via previewScale. The starting strip position is the
   * bubble's current resolved rect (override or auto).
   */
  const moveBubble = useCallback(
    (bubbleId: string, stripX: number, stripY: number) => {
      const { webtoonWidth, bubbleOverrides, sfxItems } = stateRef.current;
      // SFX (#465): position lives on the SfxItem as a page-scoped anchor, not in
      // bubbleOverrides. posX is absolute strip X (unpaginated); posY is page-local
      // (stripY − the current page's strip-space top). posPage is the live page.
      if (sfxItems.some((s) => s.id === bubbleId)) {
        const clampedX = Math.min(Math.max(0, stripX), webtoonWidth);
        dispatch({
          type: 'UPDATE_SFX',
          id: bubbleId,
          patch: {
            posPage: currentPageRef.current,
            posX: clampedX,
            posY: stripY - pageStartYRef.current,
          },
        });
        return;
      }
      // Preserve any existing scale so dragging never resets a resized bubble.
      const existing = bubbleOverrides[bubbleId];
      const sx = existing?.scaleX ?? existing?.scale ?? 1;
      const sy = existing?.scaleY ?? existing?.scale ?? 1;
      // Find the bubble's owner layout (for relative coords + width clamp).
      let ownerLayout: PanelLayout | undefined;
      let width = 0;
      for (const layout of previewLayoutsRef.current) {
        const img = imageCacheRef.current.get(layout.panel.imageRef);
        const naturalW = img?.naturalWidth || layout.artWidth;
        const naturalH = img?.naturalHeight || layout.artHeight;
        const found = layout.panel.bubbles.find((b) => b.id === bubbleId);
        if (found) {
          ownerLayout = layout;
          width = getBubbleAutoRect(layout, found, naturalW, naturalH).w * sx;
          break;
        }
      }
      const maxX = Math.max(0, webtoonWidth - width);
      const x = Math.min(Math.max(0, stripX), maxX);
      // Bubbles store panel-relative position so they follow panel moves/scales.
      // (SFX are handled above via the page-scoped anchor and never reach here.)
      const override = ownerLayout
        ? { ...toRelPos(x, stripY, ownerLayout), scaleX: sx, scaleY: sy }
        : { x, y: stripY, scaleX: sx, scaleY: sy };
      dispatch({ type: 'SET_BUBBLE_OVERRIDE', bubbleId, override });
    },
    []
  );

  /**
   * Resize a bubble by setting its override scale factors, keeping the top-left
   * corner anchored. `patch` supplies an absolute multiplier of the auto size
   * for either axis (`scaleX` / `scaleY`); the unspecified axis is preserved.
   * Pass both equal for a proportional resize. If the bubble has no override
   * yet, its current auto top-left seeds x/y.
   */
  const resizeBubble = useCallback(
    (
      bubbleId: string,
      patch: { scaleX?: number; scaleY?: number; x?: number; y?: number }
    ) => {
      const { webtoonWidth, bubbleOverrides } = stateRef.current;
      const existing = bubbleOverrides[bubbleId];
      // Locate the owner layout + auto rect so we can resolve the current
      // absolute position (from relative/legacy/auto) and re-store it relative.
      let ownerLayout: PanelLayout | undefined;
      let autoX = 0;
      let autoY = 0;
      let autoW = 0;
      for (const layout of previewLayoutsRef.current) {
        const found = layout.panel.bubbles.find((b) => b.id === bubbleId);
        if (found) {
          const img = imageCacheRef.current.get(layout.panel.imageRef);
          const naturalW = img?.naturalWidth || layout.artWidth;
          const naturalH = img?.naturalHeight || layout.artHeight;
          const auto = getBubbleAutoRect(layout, found, naturalW, naturalH);
          ownerLayout = layout;
          autoX = auto.x;
          autoY = auto.y;
          autoW = auto.w;
          break;
        }
      }
      if (!ownerLayout) return;
      const prev = existing?.scale ?? 1;
      const scaleX = patch.scaleX ?? existing?.scaleX ?? prev;
      const scaleY = patch.scaleY ?? existing?.scaleY ?? prev;
      // Current absolute top-left (override-aware); the left/top handles supply a
      // new top-left, the right/bottom handles leave it where it is.
      const cur = existing
        ? resolveOverridePos(existing, ownerLayout, autoX, autoY)
        : { x: autoX, y: autoY };
      // patch.y comes from the overlay's PAGE-space top (the page renders only
      // its own band), so lift it back into absolute strip space by the page's
      // startY. patch.x is unaffected (the strip is not paginated horizontally).
      let nextX = patch.x ?? cur.x;
      const nextY = patch.y !== undefined ? patch.y + pageStartYRef.current : cur.y;
      if (autoW > 0) {
        const maxX = Math.max(0, webtoonWidth - autoW * scaleX);
        nextX = Math.min(Math.max(0, nextX), maxX);
      }
      dispatch({
        type: 'SET_BUBBLE_OVERRIDE',
        bubbleId,
        override: { ...toRelPos(nextX, nextY, ownerLayout), scaleX, scaleY },
      });
    },
    []
  );

  /**
   * Convert a PAGE-space top-left (preview px, relative to the current page's
   * top) to absolute STRIP space and apply. The page renders only its own band,
   * so strip Y = previewTop / scale + the page's startY offset. Overrides stay
   * stored in strip/relative space, so saved data is unaffected by pagination.
   */
  const moveBubbleFromPreview = useCallback(
    (bubbleId: string, previewLeft: number, previewTop: number) => {
      const safeScale = previewScale || 1;
      moveBubble(
        bubbleId,
        previewLeft / safeScale,
        previewTop / safeScale + pageStartYRef.current
      );
    },
    [moveBubble, previewScale]
  );

  /** Clear all bubble overrides and persist the reset. */
  const resetBubbleOverrides = useCallback(() => {
    dispatch({ type: 'RESET_BUBBLE_OVERRIDES' });
    if (overrideSaveTimerRef.current) clearTimeout(overrideSaveTimerRef.current);
    saveWebtoonComposer(projectId, { bubbleOverrides: {} }).catch(console.error);
  }, [projectId]);

  /**
   * Commit a panel's transform (uniform `scale` and/or horizontal `offsetX`),
   * merging with any existing override. The unspecified field is preserved.
   * Triggers a re-stitch + debounced save via the effect below.
   */
  const commitPanelTransform = useCallback(
    (panelIndex: number, patch: { scale?: number; offsetX?: number; offsetY?: number }) => {
      const existing = stateRef.current.panelOverrides[panelIndex];
      const scale = patch.scale ?? existing?.scale ?? 1;
      const offsetX = patch.offsetX ?? existing?.offsetX ?? 0;
      const offsetY = patch.offsetY ?? existing?.offsetY ?? 0;
      pendingPanelRestitchRef.current = true;
      dispatch({
        type: 'SET_PANEL_OVERRIDE',
        panelIndex,
        override: { ...existing, scale, offsetX, offsetY },
      });
    },
    []
  );

  /**
   * Set the border style for a single panel. `borderWidth = 0` removes the
   * border. Triggers a re-stitch + debounced save.
   */
  const setPanelBorder = useCallback(
    (
      panelIndex: number,
      borderWidth: number,
      borderColor: string,
      borderSides: 'all' | 'top-bottom' = 'top-bottom',
      borderTarget: 'art' | 'content' = 'art'
    ) => {
      const existing = stateRef.current.panelOverrides[panelIndex];
      pendingPanelRestitchRef.current = true;
      dispatch({
        type: 'SET_PANEL_OVERRIDE',
        panelIndex,
        override: { ...existing, borderWidth, borderColor, borderSides, borderTarget },
      });
    },
    []
  );

  /** Clear all panel transforms, persist, and re-stitch. */
  const resetPanelOverrides = useCallback(() => {
    pendingPanelRestitchRef.current = true;
    dispatch({ type: 'RESET_PANEL_OVERRIDES' });
    if (panelSaveTimerRef.current) clearTimeout(panelSaveTimerRef.current);
    saveWebtoonComposer(projectId, { panelOverrides: {} }).catch(console.error);
  }, [projectId]);

  // Re-stitch + persist after a panel transform change. Runs post-render, so
  // stateRef is fresh when stitchPreview reads it via computeLayout.
  useEffect(() => {
    if (!pendingPanelRestitchRef.current) return;
    pendingPanelRestitchRef.current = false;
    stitchPreview();
    schedulePanelSave();
  }, [state.panelOverrides, stitchPreview, schedulePanelSave]);

  /**
   * Set a single canvas section's colour and debounce-persist the map. Changing
   * it invalidates the preview (via the canvasSectionColors effect dep), so the
   * user re-stitches to see it — matching how the global colour behaves.
   */
  const setCanvasSectionColor = useCallback(
    (sectionIndex: number, color: string) => {
      dispatch({ type: 'SET_CANVAS_SECTION_COLOR', sectionIndex, color });
      if (sectionColorSaveTimerRef.current) clearTimeout(sectionColorSaveTimerRef.current);
      sectionColorSaveTimerRef.current = setTimeout(() => {
        saveWebtoonComposer(projectId, {
          canvasSectionColors: stateRef.current.canvasSectionColors,
        }).catch(console.error);
      }, 600);
    },
    [projectId]
  );

  /**
   * Auto-split pagination: derive page breaks from the current panel count using
   * `panelsPerPage` (and `maxSliceHeight`) as thresholds, then write them as the
   * durable `pageBreaks` source of truth (via `SET_PAGE_BREAKS`, which also marks
   * the doc user-edited). This is a ONE-SHOT convenience — after it runs,
   * `pageBreaks` owns pagination and `panelsPerPage` is not consulted again until
   * the user re-applies. Overwrites any existing (manual) breaks, so callers
   * should confirm first; it's an undo checkpoint, so a single undo restores them.
   * Reuses the existing invalidate/persist effects (pageBreaks is a dep of both),
   * so the user re-stitches to see the new pagination — matching how #466's
   * add/remove-break controls behave.
   */
  const applyAutoSplit = useCallback(() => {
    const s = stateRef.current;
    if (s.panelOrder.length === 0) return;
    // Derive against a CONTINUOUS layout (pageBreaks: []) — the contract
    // `deriveLegacyPageBreaks` expects (see its docstring).
    const { layouts } = buildLayouts(
      s.panels,
      s.panelOrder,
      {
        webtoonWidth: s.webtoonWidth,
        perPanelPadding: s.perPanelPadding,
        gutterPx: s.gutterPx,
        panelOverrides: s.panelOverrides,
        pageBreaks: [],
      },
      imageCacheRef.current
    );
    const derived = deriveLegacyPageBreaks(layouts, s.maxSliceHeight, s.panelsPerPage);
    dispatch({ type: 'SET_PAGE_BREAKS', pageBreaks: derived });
  }, []);

  /** Clear all per-section canvas colours and persist the reset. */
  const resetCanvasSectionColors = useCallback(() => {
    dispatch({ type: 'RESET_CANVAS_SECTION_COLORS' });
    if (sectionColorSaveTimerRef.current) clearTimeout(sectionColorSaveTimerRef.current);
    saveWebtoonComposer(projectId, { canvasSectionColors: {} }).catch(console.error);
  }, [projectId]);

  /** Restore all hidden bubbles and persist the reset. */
  const clearHiddenBubbles = useCallback(() => {
    dispatch({ type: 'CLEAR_HIDDEN_BUBBLES' });
    setPreviewFresh(false);
    if (hiddenSaveTimerRef.current) clearTimeout(hiddenSaveTimerRef.current);
    saveWebtoonComposer(projectId, { hiddenBubbleIds: [] }).catch(console.error);
  }, [projectId]);

  /**
   * Toggle a bubble's hidden state (drop it from the composed/exported strip),
   * then debounce-persist the new hiddenBubbleIds list. A hidden bubble is also
   * re-stitched away on the next preview, so invalidate freshness.
   */
  const toggleBubbleHidden = useCallback(
    (bubbleId: string) => {
      dispatch({ type: 'TOGGLE_BUBBLE_HIDDEN', bubbleId });
      setPreviewFresh(false);
      if (hiddenSaveTimerRef.current) clearTimeout(hiddenSaveTimerRef.current);
      hiddenSaveTimerRef.current = setTimeout(() => {
        saveWebtoonComposer(projectId, {
          hiddenBubbleIds: stateRef.current.hiddenBubbleIds,
        }).catch(console.error);
      }, 600);
    },
    [projectId]
  );

  // Flush any pending debounced save on unmount so an override changed just
  // before unmount (without a later export) is not lost.
  useEffect(() => {
    return () => {
      if (overrideSaveTimerRef.current) {
        clearTimeout(overrideSaveTimerRef.current);
        overrideSaveTimerRef.current = null;
        if (projectIdRef.current) {
          saveWebtoonComposer(projectIdRef.current, {
            bubbleOverrides: stateRef.current.bubbleOverrides,
          }).catch(console.error);
        }
      }
      if (hiddenSaveTimerRef.current) {
        clearTimeout(hiddenSaveTimerRef.current);
        hiddenSaveTimerRef.current = null;
        if (projectIdRef.current) {
          saveWebtoonComposer(projectIdRef.current, {
            hiddenBubbleIds: stateRef.current.hiddenBubbleIds,
          }).catch(console.error);
        }
      }
      if (sfxSaveTimerRef.current) {
        clearTimeout(sfxSaveTimerRef.current);
        sfxSaveTimerRef.current = null;
        if (projectIdRef.current) {
          saveWebtoonComposer(projectIdRef.current, {
            sfxItems: stateRef.current.sfxItems,
          }).catch(console.error);
        }
      }
      if (panelSaveTimerRef.current) {
        clearTimeout(panelSaveTimerRef.current);
        panelSaveTimerRef.current = null;
        if (projectIdRef.current) {
          saveWebtoonComposer(projectIdRef.current, {
            panelOverrides: stateRef.current.panelOverrides,
          }).catch(console.error);
        }
      }
      if (sectionColorSaveTimerRef.current) {
        clearTimeout(sectionColorSaveTimerRef.current);
        sectionColorSaveTimerRef.current = null;
        if (projectIdRef.current) {
          saveWebtoonComposer(projectIdRef.current, {
            canvasSectionColors: stateRef.current.canvasSectionColors,
          }).catch(console.error);
        }
      }
      if (historySaveTimerRef.current) {
        clearTimeout(historySaveTimerRef.current);
        historySaveTimerRef.current = null;
        if (projectIdRef.current) {
          const s = stateRef.current;
          saveWebtoonComposer(projectIdRef.current, {
            bubbleOverrides: s.bubbleOverrides,
            panelOverrides: s.panelOverrides,
            sfxItems: s.sfxItems,
            hiddenBubbleIds: s.hiddenBubbleIds,
            canvasSectionColors: s.canvasSectionColors,
            panelOrder: s.panelOrder,
            pageBreaks: s.pageBreaks,
            pageBreaksUserEdited: s.pageBreaksUserEdited,
            gutterPx: s.gutterPx,
            backgroundColor: s.backgroundColor,
            perPanelPadding: s.perPanelPadding,
            webtoonWidth: s.webtoonWidth,
            maxSliceHeight: s.maxSliceHeight,
            panelsPerPage: s.panelsPerPage,
          }).catch(console.error);
        }
      }
      clearSfxRasterCache();
    };
  }, []);

  /**
   * Replace a bubble's image with a freshly-cropped blob. Uploads the blob to S3
   * as a raw key, updates Firestore, evicts the stale image from the cache, and
   * dispatches the state update so the next stitch uses the new crop.
   */
  const recropBubble = useCallback(
    async (
      bubbleId: string,
      pageIndex: number,
      blob: Blob,
      bboxNatural: { x: number; y: number; w: number; h: number }
    ) => {
      const arrayBuffer = await blob.arrayBuffer();
      const bytes = new Uint8Array(arrayBuffer);
      let binary = '';
      for (let i = 0; i < bytes.byteLength; i++) {
        binary += String.fromCharCode(bytes[i]);
      }
      const base64 = btoa(binary);

      const rawKey = `mithril/${projectId}/webtoon/bubbles/${bubbleId}_${Date.now()}.png`;
      const uploadRes = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId,
          imageType: 'raw',
          rawKey,
          base64,
          mimeType: 'image/png',
        }),
      });
      if (!uploadRes.ok) throw new Error('Failed to upload recropped bubble image');
      const uploadData = (await uploadRes.json()) as { url: string };
      const newImageRef = uploadData.url;

      const currentBubbles = stateRef.current.bubblesByPage[pageIndex] ?? [];
      const oldBubble = currentBubbles.find((b) => b.id === bubbleId);
      if (oldBubble?.imageRef) {
        imageCacheRef.current.delete(oldBubble.imageRef);
      }

      const updatedPageBubbles = currentBubbles.map((b) =>
        b.id === bubbleId ? { ...b, imageRef: newImageRef, bboxOnPage: bboxNatural } : b
      );

      await saveWebtoonBubbles(projectId, pageIndex, updatedPageBubbles);

      dispatch({
        type: 'UPDATE_BUBBLE_IMAGE',
        pageIndex,
        bubbleId,
        imageRef: newImageRef,
        bboxOnPage: bboxNatural,
      });

      // Pre-load the new image into cache so the immediate re-stitch below
      // doesn't have to fetch it cold during ensureImages.
      try {
        const newImg = await loadImage(toProxyUrl(newImageRef));
        imageCacheRef.current.set(newImageRef, newImg);
      } catch {
        // non-fatal — ensureImages will retry on stitch
      }

      await stitchPreview();
    },
    [projectId, stitchPreview]
  );

  const orderedPanels = state.panelOrder
    .map((idx) => state.panels.find((p) => p.panelIndex === idx))
    .filter((p): p is ComposerPanel => p !== undefined);

  const hasOverrides = Object.keys(state.bubbleOverrides).length > 0;
  const hasPanelOverrides = Object.keys(state.panelOverrides).length > 0;

  // Original manga pages joined with their detected bubbles, for the read-only
  // reference column. Keyed/sorted by pageIndex; only pages with an image show.
  const originalPages = useMemo<OriginalPageReference[]>(() => {
    return [...originalPageRefs]
      .sort((a, b) => a.pageIndex - b.pageIndex)
      .map(({ pageIndex, imageRef }) => ({
        pageIndex,
        src: toProxyUrl(imageRef),
        bubbles: (state.bubblesByPage[pageIndex] ?? []).map((b) => ({
          id: b.id,
          kind: b.kind ?? 'speech',
          text: b.text,
          bboxOnPage: b.bboxOnPage,
        })),
      }));
  }, [originalPageRefs, state.bubblesByPage]);

  const savePreviewScrollTop = useCallback(
    (top: number) => {
      const entry = projectId ? composerRenderCache.get(projectId) : undefined;
      if (entry) entry.scrollTop = top;
    },
    [projectId]
  );

  return {
    state,
    dispatch,
    orderedPanels,
    originalPages,
    pageBreaks: state.pageBreaks,
    previewDataUrl,
    exportPreviewDataUrl,
    setExportPreviewActive,
    previewScale,
    sliceBoundaries,
    previewFresh,
    currentPage,
    pageCount: sliceBoundaries.length,
    goToPage,
    setPreviewContainerWidth,
    bubbleOverlays,
    panelOverlays,
    stitchPreview,
    reloadAndStitch,
    sliceAndExport,
    exportLayers,
    downloadZip,
    reorderPanels,
    moveBubbleFromPreview,
    resizeBubble,
    commitPanelTransform,
    beginGesture,
    commitGesture,
    undo,
    redo,
    canUndo,
    canRedo,
    renderPanelDragPreview,
    reloadFromReframe,
    setPanelBorder,
    resetPanelOverrides,
    hasPanelOverrides,
    canvasSectionColors: state.canvasSectionColors,
    setCanvasSectionColor,
    resetCanvasSectionColors,
    applyAutoSplit,
    hasCanvasSectionColors: Object.keys(state.canvasSectionColors).length > 0,
    scheduleOverrideSave,
    resetBubbleOverrides,
    clearHiddenBubbles,
    toggleBubbleHidden,
    hiddenBubbleIds: state.hiddenBubbleIds,
    hasOverrides,
    hasResults: state.slices.length > 0,
    sfxItems: state.sfxItems,
    addSfx: (item: SfxItem) => dispatch({ type: 'ADD_SFX', item }),
    updateSfx: (id: string, patch: Partial<Omit<SfxItem, 'id'>>) => {
      // If a pixel-affecting font field changes, drop the cached raster so the
      // next render re-rasterizes with the correct (possibly newly-loaded) font
      // instead of briefly reusing a stale fallback-font raster + hitbox.
      if ('fontFamily' in patch || 'fontSize' in patch) invalidateSfxRaster(id);
      dispatch({ type: 'UPDATE_SFX', id, patch });
    },
    deleteSfx: (id: string) => {
      invalidateSfxRaster(id);
      dispatch({ type: 'DELETE_SFX', id });
    },
    scheduleSfxSave,
    recropBubble,
    restoredScrollTop,
    clearRestoredScrollTop: () => setRestoredScrollTop(0),
    savePreviewScrollTop,
    savePreviewCache,
    isSavingPreview,
  };
}
