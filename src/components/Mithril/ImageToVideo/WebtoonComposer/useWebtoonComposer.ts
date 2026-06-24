import { useReducer, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import JSZip from 'jszip';
import { webtoonComposerReducer, initialState } from './reducer';
import type {
  BubbleOverlay,
  BubblePositionOverride,
  BubbleRect,
  ComposerPanel,
  OriginalPageReference,
  PanelOverlay,
  SfxItem,
  SliceBoundary,
  WebtoonSliceManifestItem,
} from './types';
import type { BubbleItem, WebtoonPanelState, WebtoonPlacement } from '../WebtoonReframe/types';
import { getWebtoonReframe } from '../../services/firestore/webtoonReframe';
import { getWebtoonBubbles, saveWebtoonBubbles } from '../../services/firestore/webtoonBubbles';
import { getMangaPages, getMangaPanels } from '../../services/firestore/imageSplitter';
import { getPanelColorizerPanels } from '../../services/firestore/panelColorizer';
import type { MangaPanelDocument } from '../../services/firestore/types';
import {
  getWebtoonComposer,
  saveWebtoonComposer,
} from '../../services/firestore/webtoonComposer';
import { uploadWebtoonSliceImage, resolveS3Url } from '../../services/s3/images';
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

/** Preload SFX fonts so canvas text renders correctly. */
async function preloadSfxFonts(sfxItems: SfxItem[]): Promise<void> {
  const needed = [...new Set(sfxItems.map((s) => `${s.fontSize}px ${s.fontFamily}`))];
  await Promise.all(needed.map((spec) => document.fonts.load(spec).catch(() => {})));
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
  /** Top Y of the panel block (including top padding) in strip px. */
  top: number;
  /** Total height of the panel block (padding + drawn art) in strip px. */
  blockHeight: number;
  /** Drawn art rect within the strip. */
  artX: number;
  artY: number;
  artWidth: number;
  artHeight: number;
}

/**
 * One project's last fresh stitch, kept in a module-level (in-session) cache so
 * navigating away from the composer and back rehydrates the preview instantly
 * instead of re-decoding panels and re-rendering every slice. The entry OWNS its
 * page object URLs: they are only revoked when the entry is evicted or replaced
 * (never on unmount), so they stay valid for the lifetime of the document.
 */
interface ComposerRenderCacheEntry {
  scale: number;
  layouts: PanelLayout[];
  slices: SliceBoundary[];
  totalHeight: number;
  pages: { index: number; url: string }[];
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
 * Fingerprint of the layout-affecting settings. The preview is invalidated only
 * when this changes away from what the current preview was built for — so the
 * settings RESTORE_SETTINGS applies during load (and the initial mount state) are
 * NOT treated as user edits (which would wrongly wipe a just-rehydrated preview).
 * Mirrors the dependency list of the invalidation effect.
 */
function composerLayoutSignature(s: {
  panelOrder: number[];
  gutterPx: number;
  backgroundColor: string;
  canvasSectionColors: Record<number, string>;
  perPanelPadding: number;
  webtoonWidth: number;
  maxSliceHeight: number;
  panelsPerPage: number;
}): string {
  return JSON.stringify([
    s.panelOrder,
    s.gutterPx,
    s.backgroundColor,
    s.canvasSectionColors,
    s.perPanelPadding,
    s.webtoonWidth,
    s.maxSliceHeight,
    s.panelsPerPage,
  ]);
}

/**
 * Compact fingerprint of the inputs that affect the composed render + overlays:
 * each panel's identity/image plus its bubbles' image/box/kind. Layout settings
 * (order, gutter, width, …) are excluded — changing those already evicts the
 * cache through the invalidation effect.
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
      return `${p.panelIndex}@${p.pageIndex}#${p.imageRef}{${bubbles}}`;
    })
    .join(';');
}

/** Drop a project's cached render, revoking its page object URLs. */
function evictComposerRender(projectId: string): void {
  const entry = composerRenderCache.get(projectId);
  if (!entry) return;
  entry.pages.forEach((p) => URL.revokeObjectURL(p.url));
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
  const [state, dispatch] = useReducer(webtoonComposerReducer, initialState);
  const stateRef = useRef(state);
  stateRef.current = state;

  // Cache decoded panel images so layout + render reuse them.
  const imageCacheRef = useRef<Map<string, HTMLImageElement>>(new Map());

  // All composed pages (== slices), rendered full-resolution and stacked in the
  // preview as one continuous, scrollable strip (infinite scroll). Because the
  // slices are contiguous (slice[i+1].startY === slice[i].startY + height),
  // stacking their images reconstructs the full strip, so overlays can be
  // positioned in absolute strip space (no per-page Y offset).
  const [pagePreviews, setPagePreviews] = useState<{ index: number; url: string }[]>([]);
  // Monotonic token bumped on every render/invalidation so a newer (or
  // superseding) render run can detect it has been replaced and abort.
  const renderTokenRef = useRef(0);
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
  // Bump to force overlay recomputation after a stitch.
  const [previewVersion, setPreviewVersion] = useState(0);
  // True once a preview/slice plan reflects the current settings + order.
  // Reset whenever layout-affecting inputs change, so the UI can prompt a
  // re-stitch and the Export button stays disabled until it is fresh.
  const [previewFresh, setPreviewFresh] = useState(false);
  // Signature of the layout settings the current preview/cache was built for.
  // The invalidation effect compares against this so load-applied settings (and
  // the initial mount state) don't count as user edits and wipe the preview.
  const previewSettingsSigRef = useRef(composerLayoutSignature(initialState));
  // Debounce timer for persisting bubble overrides on drag-end.
  const overrideSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting hidden-bubble toggles.
  const hiddenSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting SFX items.
  const sfxSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting panel transforms on drag-end.
  const panelSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Debounce timer for persisting per-section canvas colours.
  const sectionColorSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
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
    setPagePreviews([]);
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

        dispatch({
          type: 'SET_DATA',
          panels,
          panelOrder: defaultOrder,
          bubblesByPage,
        });

        // The layout-affecting settings the load will leave in state — built once
        // and used for BOTH the RESTORE_SETTINGS dispatch and the invalidation
        // baseline below, so the two can never drift. With no saved doc, state
        // keeps the reducer defaults (only panelOrder comes from SET_DATA).
        let loadedLayout: Parameters<typeof composerLayoutSignature>[0] = {
          panelOrder: defaultOrder,
          gutterPx: initialState.gutterPx,
          backgroundColor: initialState.backgroundColor,
          canvasSectionColors: initialState.canvasSectionColors,
          perPanelPadding: initialState.perPanelPadding,
          webtoonWidth: initialState.webtoonWidth,
          maxSliceHeight: initialState.maxSliceHeight,
          panelsPerPage: initialState.panelsPerPage,
        };

        if (saved) {
          // Keep only saved order entries that still exist; append any new panels.
          const valid = new Set(defaultOrder);
          const restoredOrder = saved.panelOrder.filter((i) => valid.has(i));
          for (const i of defaultOrder) {
            if (!restoredOrder.includes(i)) restoredOrder.push(i);
          }
          loadedLayout = {
            panelOrder: restoredOrder,
            gutterPx: saved.gutterPx,
            backgroundColor: saved.backgroundColor,
            canvasSectionColors: saved.canvasSectionColors ?? {},
            perPanelPadding: saved.perPanelPadding,
            webtoonWidth: saved.webtoonWidth,
            maxSliceHeight: saved.maxSliceHeight,
            panelsPerPage: saved.panelsPerPage,
          };
          dispatch({
            type: 'RESTORE_SETTINGS',
            ...loadedLayout,
            bubbleOverrides: saved.bubbleOverrides,
            panelOverrides: saved.panelOverrides ?? {},
            hiddenBubbleIds: saved.hiddenBubbleIds,
            sfxItems: saved.sfxItems ?? [],
            slices: saved.slices,
          });
        }

        // Baseline the invalidation signature to those just-applied settings, so
        // the load's own dep change (SET_DATA / RESTORE_SETTINGS) is not treated
        // as a user edit by the invalidation effect (which would wipe the preview
        // we may be about to rehydrate).
        previewSettingsSigRef.current = composerLayoutSignature(loadedLayout);

        // Rehydrate the cached render iff the freshly-loaded panels/bubbles still
        // match what it was built from. Restores the decoded images + layout +
        // page blobs so the strip appears without a re-decode/re-render; a stale
        // cache (external edits) is evicted, leaving previewFresh false so the
        // user re-stitches. The baseline above keeps the load's own invalidation
        // from wiping this.
        if (!cancelled) {
          const cached = composerRenderCache.get(projectId);
          if (cached && cached.signature === composerPanelsSignature(panels)) {
            imageCacheRef.current = new Map(cached.images);
            previewLayoutsRef.current = cached.layouts;
            previewSlicesRef.current = cached.slices;
            previewTotalHeightRef.current = cached.totalHeight;
            setPagePreviews(cached.pages);
            setSliceBoundaries(cached.slices);
            setPreviewScale(cached.scale);
            setPreviewFresh(true);
            setPreviewVersion((v) => v + 1);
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

    load();
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  // ── Invalidate preview/slices when layout-affecting inputs change ────────
  useEffect(() => {
    // Only react to genuine edits: invalidate when the layout settings differ
    // from what the current preview was built for. This skips the load-applied
    // settings + initial mount state (baseline set on load), so a just-
    // rehydrated cached preview is not wiped a frame later.
    const sig = composerLayoutSignature({
      panelOrder: state.panelOrder,
      gutterPx: state.gutterPx,
      backgroundColor: state.backgroundColor,
      canvasSectionColors: state.canvasSectionColors,
      perPanelPadding: state.perPanelPadding,
      webtoonWidth: state.webtoonWidth,
      maxSliceHeight: state.maxSliceHeight,
      panelsPerPage: state.panelsPerPage,
    });
    if (sig === previewSettingsSigRef.current) return;
    previewSettingsSigRef.current = sig;
    setPreviewFresh(false);
    renderTokenRef.current++;
    evictComposerRender(projectId);
    setPagePreviews([]);
    setSliceBoundaries([]);
    // Drop stale overlays until the next stitch recomputes layout.
    previewLayoutsRef.current = [];
    previewSlicesRef.current = [];
    setPreviewVersion((v) => v + 1);
  }, [
    state.panelOrder,
    state.gutterPx,
    state.backgroundColor,
    state.canvasSectionColors,
    state.perPanelPadding,
    state.webtoonWidth,
    state.maxSliceHeight,
    state.panelsPerPage,
    projectId,
  ]);

  // ── Ensure all ordered panel images are decoded and cached ──────────────
  const ensureImages = useCallback(async (): Promise<void> => {
    const { panels, panelOrder, hiddenBubbleIds } = stateRef.current;
    const hidden = new Set(hiddenBubbleIds);
    const ordered = panelOrder
      .map((idx) => panels.find((p) => p.panelIndex === idx))
      .filter((p): p is ComposerPanel => p !== undefined);

    for (const panel of ordered) {
      if (!imageCacheRef.current.has(panel.imageRef)) {
        const img = await loadImage(toProxyUrl(panel.imageRef));
        imageCacheRef.current.set(panel.imageRef, img);
      }
      for (const bubble of panel.bubbles) {
        if (hidden.has(bubble.id)) continue;
        if (bubble.imageRef && !imageCacheRef.current.has(bubble.imageRef)) {
          try {
            const bImg = await loadImage(toProxyUrl(bubble.imageRef));
            imageCacheRef.current.set(bubble.imageRef, bImg);
          } catch (err) {
            console.warn(`Skipping bubble image ${bubble.imageRef}:`, err);
          }
        }
      }
    }
  }, []);

  /**
   * Compute the full vertical layout of the composed strip.
   * Each panel is scaled to fit (webtoonWidth - 2*padding), preserving aspect.
   * A gutter is inserted between panels (and acts as the cut boundary).
   */
  const computeLayout = useCallback((): {
    layouts: PanelLayout[];
    totalHeight: number;
  } => {
    const { panels, panelOrder, webtoonWidth, perPanelPadding, gutterPx, panelOverrides } =
      stateRef.current;

    const ordered = panelOrder
      .map((idx) => panels.find((p) => p.panelIndex === idx))
      .filter((p): p is ComposerPanel => p !== undefined);

    const layouts: PanelLayout[] = [];
    let cursorY = 0;
    let maxBottom = 0;
    const contentWidth = Math.max(1, webtoonWidth - perPanelPadding * 2);

    ordered.forEach((panel, i) => {
      const img = imageCacheRef.current.get(panel.imageRef);
      const naturalW = img?.naturalWidth || webtoonWidth;
      const naturalH = img?.naturalHeight || Math.round(webtoonWidth * 0.75);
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
      // moves above the strip top (avoids negative-coordinate clipping).
      const top = Math.max(0, cursorY + (override?.offsetY ?? 0));

      layouts.push({
        panel,
        top,
        blockHeight,
        artX,
        artY: top + perPanelPadding,
        artWidth,
        artHeight,
      });

      maxBottom = Math.max(maxBottom, top + blockHeight);
      cursorY += blockHeight;
      // Gutter after every panel except the last.
      if (i < ordered.length - 1) cursorY += gutterPx;
    });

    // With free vertical moves a panel may extend past the stacked baseline, so
    // the strip height is the lowest panel bottom (at least the baseline sum).
    return { layouts, totalHeight: Math.max(cursorY, maxBottom) };
  }, []);

  /**
   * Group panels into slices so each slice height <= maxSliceHeight.
   * Cuts fall only on gutter boundaries (i.e. between whole panel blocks).
   * A single panel taller than maxSliceHeight becomes its own (oversized) slice.
   */
  const computeSlices = useCallback(
    (layouts: PanelLayout[]): SliceBoundary[] => {
      const { maxSliceHeight, panelsPerPage } = stateRef.current;
      const slices: SliceBoundary[] = [];
      if (layouts.length === 0) return slices;

      let sliceStartY = layouts[0].top;
      let sliceStartPanelArrIdx = 0;
      let lastBlockBottom = layouts[0].top + layouts[0].blockHeight;

      for (let i = 0; i < layouts.length; i++) {
        const layout = layouts[i];
        const blockBottom = layout.top + layout.blockHeight;
        const projectedHeight = blockBottom - sliceStartY;
        const projectedCount = i - sliceStartPanelArrIdx + 1;

        const heightExceeded = projectedHeight > maxSliceHeight && i > sliceStartPanelArrIdx;
        const countExceeded = projectedCount > panelsPerPage && i > sliceStartPanelArrIdx;

        if (heightExceeded || countExceeded) {
          // Close the slice before this panel (cut on the preceding gutter).
          // Whichever condition (height or count) triggers first wins this boundary.
          slices.push({
            index: slices.length,
            startY: sliceStartY,
            height: lastBlockBottom - sliceStartY,
            startPanel: layouts[sliceStartPanelArrIdx].panel.panelIndex,
            endPanel: layouts[i - 1].panel.panelIndex,
            panelCount: i - sliceStartPanelArrIdx,
          });
          // New slice begins at this panel's top.
          sliceStartY = layout.top;
          sliceStartPanelArrIdx = i;
        }
        lastBlockBottom = blockBottom;
      }

      // Final slice.
      slices.push({
        index: slices.length,
        startY: sliceStartY,
        height: lastBlockBottom - sliceStartY,
        startPanel: layouts[sliceStartPanelArrIdx].panel.panelIndex,
        endPanel: layouts[layouts.length - 1].panel.panelIndex,
        panelCount: layouts.length - sliceStartPanelArrIdx,
      });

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
      sliceBottom: number
    ) => {
      const { bubbleOverrides, webtoonWidth, hiddenBubbleIds } = stateRef.current;
      const hidden = new Set(hiddenBubbleIds);
      for (const layout of layouts) {
        const img = imageCacheRef.current.get(layout.panel.imageRef);
        const naturalW = img?.naturalWidth || layout.artWidth;
        const naturalH = img?.naturalHeight || layout.artHeight;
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
      sliceBottom: number
    ) => {
      const { sfxItems, bubbleOverrides, hiddenBubbleIds, webtoonWidth } = stateRef.current;
      const hidden = new Set(hiddenBubbleIds);
      for (const sfx of sfxItems) {
        if (hidden.has(sfx.id)) continue;
        const layout = layouts.find((l) => l.panel.panelIndex === sfx.ownerPanelIndex);
        const defaultX = layout ? layout.artX + layout.artWidth / 2 : webtoonWidth / 2;
        const defaultY = layout
          ? layout.artY + layout.artHeight / 2
          : sliceTop + (sliceBottom - sliceTop) / 2;
        const override = bubbleOverrides[sfx.id];
        const x = override?.x ?? defaultX;
        const y = override?.y ?? defaultY;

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
      bakeOverlays = true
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

      const sliceTop = boundary.startY;
      const sliceBottom = boundary.startY + boundary.height;

      // Pass 0: equal-height canvas sections (the slab overlapping this slice).
      fillCanvasSections(ctx, sliceTop, sliceBottom, sliceTop, totalHeight, layouts.length);

      // Pass 1: panel art for blocks overlapping this slice.
      for (const layout of layouts) {
        const blockBottom = layout.top + layout.blockHeight;
        if (blockBottom <= sliceTop || layout.top >= sliceBottom) continue;
        drawPanelArt(ctx, layout, sliceTop);
      }

      // Passes 2–3 bake the bubble/SFX images in. Skipped for the interactive
      // preview, where the draggable overlays are the visible (and only) copy.
      if (bakeOverlays) {
        // Pass 2: all bubbles intersecting this slice (cross-slice safe).
        drawBubblesForSlice(ctx, layouts, sliceTop, sliceBottom);

        // Pass 3: SFX text overlays intersecting this slice.
        drawSfxForSlice(ctx, layouts, sliceTop, sliceBottom);
      }

      return canvas;
    },
    [fillCanvasSections, drawPanelArt, drawBubblesForSlice, drawSfxForSlice]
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
   * Render EVERY page (== slice) of the strip into the preview at full
   * resolution and publish them stacked. The slices are contiguous, so stacking
   * their images reconstructs the full strip; overlays are then positioned in
   * absolute strip space (`top = rect.y × scale`) without any per-page offset.
   * Each slice is rendered via the shared per-slice renderer, so every page sits
   * under the canvas cap and renders at original size; `previewScale` is the
   * fit-to-width display scale. Reads slices/layouts from refs so this can run
   * after a stitch without recomputing layout.
   */
  const renderAllPages = useCallback(async () => {
    const token = ++renderTokenRef.current;
    const layouts = previewLayoutsRef.current;
    const slices = previewSlicesRef.current;
    if (!projectId || layouts.length === 0 || slices.length === 0) {
      evictComposerRender(projectId);
      setPagePreviews([]);
      return;
    }
    const pages: { index: number; url: string }[] = [];
    const urls: string[] = [];
    for (const boundary of slices) {
      // Reuse the export renderer, but DON'T bake bubbles/SFX into the preview
      // image: those are rendered as draggable overlays on top. Baking them too
      // would leave a static copy behind when an overlay is dragged.
      const canvas = renderSliceCanvas(
        layouts,
        boundary,
        previewTotalHeightRef.current,
        false
      );
      // Encode via toBlob (async, off the main thread in modern browsers) rather
      // than toDataURL (synchronous base64 on the main thread). Awaiting each
      // slice also yields to the event loop, so rendering a long strip never
      // blocks the UI long enough to trip the browser's "unresponsive" dialog.
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob((b) => resolve(b), 'image/png')
      );
      // A newer render (or an invalidation) superseded this run — discard the
      // partial output (revoking what we already created) and bail.
      if (token !== renderTokenRef.current) {
        urls.forEach((u) => URL.revokeObjectURL(u));
        return;
      }
      if (!blob) continue;
      const url = URL.createObjectURL(blob);
      urls.push(url);
      pages.push({ index: boundary.index, url });
    }
    const scale = computeDisplayScale();
    // Commit this fresh render to the in-session cache (revoking the previous
    // entry's URLs), so navigating away and back rehydrates it without a
    // re-render. The cache owns these URLs from here on.
    evictComposerRender(projectId);
    composerRenderCache.set(projectId, {
      scale,
      layouts,
      slices,
      totalHeight: previewTotalHeightRef.current,
      pages,
      images: new Map(imageCacheRef.current),
      signature: composerPanelsSignature(stateRef.current.panels),
    });
    setPagePreviews(pages);
    setPreviewScale(scale);
    setPreviewVersion((v) => v + 1);
  }, [projectId, renderSliceCanvas, computeDisplayScale]);

  // ── Stitch / Preview: compose the strip and render every page (slice) ──
  const stitchPreview = useCallback(async () => {
    if (stateRef.current.panels.length === 0) return;
    dispatch({ type: 'SET_STITCHING', isStitching: true });
    dispatch({ type: 'SET_STATUS', statusMessage: 'Loading panels…' });
    try {
      await ensureImages();
      await preloadSfxFonts(stateRef.current.sfxItems);
      const { layouts, totalHeight } = computeLayout();
      const boundaries = computeSlices(layouts);
      setSliceBoundaries(boundaries);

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

      await renderAllPages();
      setPreviewFresh(true);
      dispatch({
        type: 'SET_STATUS',
        statusMessage: `Composed ${layouts.length} panels into ${boundaries.length} slice(s).`,
      });
    } catch (err) {
      console.error('Stitch preview failed:', err);
      dispatch({ type: 'SET_STATUS', statusMessage: 'Stitch failed. See console.' });
    } finally {
      dispatch({ type: 'SET_STITCHING', isStitching: false });
      // Always advance the render version so any committed panel-drag ghost is
      // retired even if the render above failed (otherwise it would stick).
      setPreviewVersion((v) => v + 1);
    }
  }, [ensureImages, computeLayout, computeSlices, renderAllPages]);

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
      const manifest: WebtoonSliceManifestItem[] = [];

      for (const boundary of boundaries) {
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

        dispatch({
          type: 'SET_STATUS',
          statusMessage: `Uploading slice ${boundary.index + 1}/${boundaries.length}…`,
        });
        const { url, key } = await uploadWebtoonSliceImage(
          projectId,
          boundary.index,
          blob,
          'image/png'
        );

        manifest.push({
          index: boundary.index,
          url,
          key,
          width: canvas.width,
          height: canvas.height,
          startPanel: boundary.startPanel,
          endPanel: boundary.endPanel,
        });
      }

      dispatch({ type: 'SET_SLICES', slices: manifest });

      // Persist settings + manifest.
      const s = stateRef.current;
      await saveWebtoonComposer(projectId, {
        panelOrder: s.panelOrder,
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

  // ── Drag-to-reorder: move panelIndex `from` to before/at `to` position ───
  const reorderPanels = useCallback((fromIndex: number, toIndex: number) => {
    const order = [...stateRef.current.panelOrder];
    if (fromIndex < 0 || fromIndex >= order.length) return;
    if (toIndex < 0 || toIndex >= order.length) return;
    const [moved] = order.splice(fromIndex, 1);
    order.splice(toIndex, 0, moved);
    dispatch({ type: 'SET_PANEL_ORDER', panelOrder: order });
  }, []);

  // ── Derive draggable bubble overlays for the interactive preview ─────────
  // Recomputes when a stitch happens (previewVersion) or overrides/scale
  // change, so the overlay reflects live positions without re-stitching.
  const bubbleOverlays = useMemo<BubbleOverlay[]>(() => {
    const layouts = previewLayoutsRef.current;
    if (layouts.length === 0) return [];
    // The full strip is stacked in the DOM (infinite scroll), so overlays are
    // positioned in ABSOLUTE strip space: top = rect.y × the display scale.
    const hidden = new Set(state.hiddenBubbleIds);
    const overlays: BubbleOverlay[] = [];
    for (const layout of layouts) {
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
    // Append SFX overlays in absolute strip space.
    for (const sfx of state.sfxItems) {
      if (hidden.has(sfx.id)) continue;
      const layout = previewLayoutsRef.current.find(
        (l) => l.panel.panelIndex === sfx.ownerPanelIndex
      );
      const defaultX = layout ? layout.artX + layout.artWidth / 2 : 0;
      const defaultY = layout ? layout.artY + layout.artHeight / 2 : 0;
      const override = state.bubbleOverrides[sfx.id];
      const stripX = override?.x ?? defaultX;
      const stripY = override?.y ?? defaultY;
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
        hasOverride: !!override,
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
    // The full strip is stacked in the DOM, so panel overlays are positioned in
    // ABSOLUTE strip space (top = artY × display scale).
    return layouts.map((layout) => {
      const override = state.panelOverrides[layout.panel.panelIndex];
      return {
        panelIndex: layout.panel.panelIndex,
        src: toProxyUrl(layout.panel.imageRef),
        left: layout.artX * previewScale,
        top: layout.artY * previewScale,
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
  }, [previewVersion, previewScale, state.panelOverrides]);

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
   * Update a bubble's override from a PREVIEW-space delta drag. dxPreview/
   * dyPreview are pixel deltas in preview space; they are converted back to
   * absolute strip space via previewScale. The starting strip position is the
   * bubble's current resolved rect (override or auto).
   */
  const moveBubble = useCallback(
    (bubbleId: string, stripX: number, stripY: number) => {
      const { webtoonWidth, bubbleOverrides } = stateRef.current;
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
      // Bubbles store panel-relative position so they follow panel moves/scales;
      // SFX (no owner layout in panel.bubbles) keep absolute coords.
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
      // The full strip is stacked in the preview, so patch.x/patch.y already
      // arrive in absolute strip space — no per-page Y offset to add.
      let nextX = patch.x ?? cur.x;
      const nextY = patch.y ?? cur.y;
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
   * Convert a preview-space top-left (preview px, relative to the stacked
   * full-strip container's top) to absolute STRIP space and apply. The whole
   * strip is in the DOM, so strip coords = preview px / display scale.
   */
  const moveBubbleFromPreview = useCallback(
    (bubbleId: string, previewLeft: number, previewTop: number) => {
      const safeScale = previewScale || 1;
      moveBubble(bubbleId, previewLeft / safeScale, previewTop / safeScale);
    },
    [moveBubble, previewScale]
  );

  /** Clear all bubble overrides and persist the reset. */
  const resetBubbleOverrides = useCallback(() => {
    dispatch({ type: 'RESET_BUBBLE_OVERRIDES' });
    if (overrideSaveTimerRef.current) clearTimeout(overrideSaveTimerRef.current);
    saveWebtoonComposer(projectId, { bubbleOverrides: {} }).catch(console.error);
  }, [projectId]);

  // Set when a panel transform changes so the post-render effect re-stitches the
  // baked preview (panels are drawn into the canvas, so a move/scale needs a
  // re-bake — and panels below must re-stack via computeLayout).
  const pendingPanelRestitchRef = useRef(false);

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
        override: { scale, offsetX, offsetY },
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

  return {
    state,
    dispatch,
    orderedPanels,
    originalPages,
    pagePreviews,
    previewScale,
    previewVersion,
    sliceBoundaries,
    previewFresh,
    pageCount: sliceBoundaries.length,
    setPreviewContainerWidth,
    bubbleOverlays,
    panelOverlays,
    stitchPreview,
    sliceAndExport,
    downloadZip,
    reorderPanels,
    moveBubbleFromPreview,
    resizeBubble,
    commitPanelTransform,
    resetPanelOverrides,
    hasPanelOverrides,
    canvasSectionColors: state.canvasSectionColors,
    setCanvasSectionColor,
    resetCanvasSectionColors,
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
  };
}
