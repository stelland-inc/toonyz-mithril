import type { BubbleItem, WebtoonPlacement } from '../WebtoonReframe/types';
import type { WebtoonSliceManifestItem } from '../../services/firestore/webtoonComposer';

export interface SfxGradient { enabled: boolean; from: string; to: string; angle: number; }
export interface SfxOuterGlow { enabled: boolean; color: string; blur: number; opacity: number; }
export interface SfxMotionBlur { enabled: boolean; angle: number; distance: number; opacity: number; }
export interface SfxExtrude { enabled: boolean; color: string; depth: number; angle: number; }
export interface SfxWarp { type: 'none' | 'arc' | 'bulge' | 'wave' | 'ripple'; amount: number; frequency?: number; }

/** A user-authored SFX / onomatopoeia text overlay anchored to a panel. */
export interface SfxItem {
  id: string;
  ownerPanelIndex: number;
  text: string;
  fontFamily: string;
  fontSize: number;
  color: string;
  strokeColor: string;
  strokeWidth: number;
  rotation: number;
  skewX: number;
  gradient: SfxGradient;
  outerGlow: SfxOuterGlow;
  motionBlur: SfxMotionBlur;
  warp: SfxWarp;
  extrude?: SfxExtrude;
  /** Warped-raster box size (composed-strip px). Only set when warped. */
  width?: number;
  height?: number;
  /**
   * Page-scoped position anchor (#465). When set, the SFX center is drawn at
   * `posX` (absolute strip X — X is not paginated) and `posY` (page-local Y,
   * i.e. absolute Y minus the owning page's origin) on page `posPage`. When
   * absent, position falls back to the owner-panel center on its page.
   */
  posPage?: number;
  posX?: number;
  posY?: number;
}

export const DEFAULT_SFX_GRADIENT: SfxGradient = { enabled: false, from: '#ffffff', to: '#000000', angle: 0 };
export const DEFAULT_SFX_OUTER_GLOW: SfxOuterGlow = { enabled: false, color: '#000000', blur: 8, opacity: 0.6 };
export const DEFAULT_SFX_MOTION_BLUR: SfxMotionBlur = { enabled: false, angle: 0, distance: 8, opacity: 0.5 };
export const DEFAULT_SFX_EXTRUDE: SfxExtrude = { enabled: false, color: '#000000', depth: 6, angle: 45 };
export const DEFAULT_SFX_WARP: SfxWarp = { type: 'none', amount: 0 };

/** Build a fully-defaulted editable SFX item. Callers supply id + ownerPanelIndex. */
export function createDefaultSfxItem(
  init: Pick<SfxItem, 'id' | 'ownerPanelIndex'> & Partial<SfxItem>
): SfxItem {
  return {
    // Seed content for an SFX layer the user then edits and redraws — Korean
    // onomatopoeia rendered in a Korean display face, not an interface label.
    // eslint-disable-next-line mithril/no-raw-hangul
    text: '쾅',
    fontFamily: 'Black Han Sans',
    fontSize: 48,
    color: '#ffffff',
    strokeColor: '#000000',
    strokeWidth: 4,
    rotation: -15,
    skewX: 0,
    gradient: { ...DEFAULT_SFX_GRADIENT },
    outerGlow: { ...DEFAULT_SFX_OUTER_GLOW },
    motionBlur: { ...DEFAULT_SFX_MOTION_BLUR },
    warp: { ...DEFAULT_SFX_WARP },
    extrude: { ...DEFAULT_SFX_EXTRUDE },
    ...init,
  };
}

/** Available SFX fonts (Korean + Latin impact fonts). */
export const SFX_FONTS: { label: string; value: string }[] = [
  { label: 'Black Han Sans', value: 'Black Han Sans' },
  { label: 'Do Hyeon', value: 'Do Hyeon' },
  { label: 'Jua', value: 'Jua' },
  { label: 'Bangers', value: 'Bangers' },
  { label: 'Luckiest Guy', value: 'Luckiest Guy' },
];

/** A reframed panel ready to be composed into the webtoon strip. */
export interface ComposerPanel {
  panelIndex: number;
  pageIndex: number;
  /** Reframed result S3 url/key (preferred drawing source). */
  imageRef: string;
  /** Bubbles whose ownerPanelIndex points at this panel. */
  bubbles: BubbleItem[];
  /**
   * Placement transform from the backend reframe job. Present on panels
   * completed after the placement-aware backend is deployed; absent on older data.
   * Used to map `bboxOnPanel` (original-panel-local pixels) into reframed-image
   * output coordinates for accurate initial bubble seeding.
   */
  placement?: WebtoonPlacement;
  /** Native pixel width (from Firestore; absent on older data). */
  naturalW?: number;
  /** Native pixel height (from Firestore; absent on older data). */
  naturalH?: number;
}

/** A computed slice boundary over the composed strip. */
export interface SliceBoundary {
  index: number;
  /** Y offset (in composed strip px) where this slice starts. */
  startY: number;
  /** Height of this slice in composed strip px. Grows past the baseline content
   *  end to cover any member panel dragged downward (so it never clips). */
  height: number;
  /** Baseline (pre-offset) content end of the slice in strip px. Page membership
   *  is decided on this, so dragging a panel never moves it onto another page. */
  baselineBottom: number;
  /** First panelIndex (in reading order position) included in the slice. */
  startPanel: number;
  /** Last panelIndex (in reading order position) included in the slice. */
  endPanel: number;
  /**
   * Actual number of panels in this slice. Derived from the loop's array
   * index range (not startPanel/endPanel subtraction) because panelIndex
   * values can have gaps and are not guaranteed contiguous.
   */
  panelCount: number;
  /** True when the slice was cut by maxSliceHeight before panelsPerPage was reached. */
  heightCapped: boolean;
}

/**
 * A user-defined position override for a single bubble, keyed by bubble id.
 *
 * PREFERRED coordinate space: PANEL-RELATIVE fractions. `relX`/`relY` are the
 * bubble's top-left as a fraction of its owner panel's art rect (0 = panel left/
 * top edge, 1 = right/bottom edge; values may fall outside [0,1] for bubbles
 * that sit in gutters/edges). Storing position relative to the panel means a
 * bubble follows its panel when the panel is moved/scaled.
 *
 * LEGACY: `x`/`y` are ABSOLUTE composed-strip pixels (top-left from the strip's
 * top-left). Kept for backward-compat with data saved before the relative model
 * and for SFX overlays (which reuse this map with absolute, center-based coords).
 * Resolution order is relative → absolute → auto. The draw size comes from
 * `bboxOnPanel.w/h` scaled into the panel art (so it also tracks the panel),
 * then multiplied by `scaleX`/`scaleY`.
 */
export interface BubblePositionOverride {
  /** Legacy absolute top-left (strip px). Optional now that relX/relY exist. */
  x?: number;
  y?: number;
  /** Panel-relative top-left as a fraction of the owner panel's art rect. */
  relX?: number;
  relY?: number;
  /**
   * Legacy uniform scale multiplier applied to the auto-computed draw size.
   * Kept only as a fallback for older data: when `scaleX`/`scaleY` are absent
   * they default to this value. Defaults to 1 when all are absent.
   */
  scale?: number;
  /**
   * Horizontal scale multiplier of the auto-computed width. Falls back to
   * `scale`, then 1. Lets a bubble be stretched independently of its height.
   */
  scaleX?: number;
  /**
   * Vertical scale multiplier of the auto-computed height. Falls back to
   * `scale`, then 1. Lets a bubble be stretched independently of its width.
   */
  scaleY?: number;
}

/**
 * A user-defined transform for a single panel, keyed by panelIndex.
 *
 * Panels keep an auto-stacked vertical baseline, but the user can scale a panel
 * and move it freely from that baseline:
 *  - `scale`  uniform multiplier of the auto-fit art size (1 = full width).
 *             Affects both width and height (aspect preserved) and therefore the
 *             panel's baseline block height.
 *  - `offsetX` horizontal offset (composed-strip px) from the default left
 *             (padding) position. Clamped so the panel stays inside the strip.
 *  - `offsetY` vertical offset (composed-strip px) from the panel's stacked
 *             baseline top. Free (panels may overlap); clamped so a panel never
 *             moves above the top of the strip.
 *  - `borderWidth` stroke width (px) of the border drawn around the panel art.
 *             0 (default) means no border.
 *  - `borderColor` CSS colour of the panel border (default '#000000').
 *  - `borderSides` which sides receive the border stroke: 'top-bottom' (default)
 *             draws only the top and bottom edges; 'all' draws all four sides.
 *  - `borderTarget` which rectangle the border outlines: 'art' (default) hugs the
 *             full drawn image rect; 'content' trims uniform white margins baked
 *             into the panel image and outlines only the non-white content bounds.
 */
export interface PanelTransformOverride {
  scale?: number;
  offsetX?: number;
  offsetY?: number;
  borderWidth?: number;
  borderColor?: string;
  borderSides?: 'all' | 'top-bottom';
  borderTarget?: 'art' | 'content';
}

/**
 * A draggable panel overlay for the interactive preview. Positions are in
 * PREVIEW (display) pixels = strip px × previewScale, matching the baked art.
 */
export interface PanelOverlay {
  panelIndex: number;
  /** CORS-safe proxy URL for the panel image (used for live drag feedback). */
  src: string;
  /** Display rect in preview pixels. */
  left: number;
  top: number;
  width: number;
  height: number;
  /** Whether this panel has a manual transform applied. */
  hasOverride: boolean;
  /** Current uniform scale (1 = auto fit). Drives resize-handle math. */
  scale: number;
  /** Current horizontal offset in strip px. Drives move-handle math. */
  offsetX: number;
  /** Current vertical offset in strip px (from the stacked baseline). */
  offsetY: number;
}

/** A bubble's resolved draw rectangle in absolute composed-strip pixels. */
export interface BubbleRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * A draggable bubble overlay item for the interactive preview. Positions are in
 * PREVIEW (display) pixels = strip px × previewScale. `stripRect` carries the
 * underlying absolute strip-space rect so drag math can convert back.
 */
export interface BubbleOverlay {
  bubbleId: string;
  /** CORS-safe proxy URL for the bubble image. */
  src: string;
  /** Display rect in preview pixels. */
  left: number;
  top: number;
  width: number;
  height: number;
  /** Whether this bubble has a manual override applied. */
  hasOverride: boolean;
  /** Overlay kind, drives outline colour. Defaults to 'speech'. */
  kind: 'speech' | 'thought' | 'narration' | 'sfx';
  /**
   * Current uniform scale of this overlay (1 = auto size). Drives the
   * resize-handle math so a drag is relative to the size at drag start.
   */
  scale: number;
  /** Current horizontal scale (1 = auto width). Drives axis-resize math. */
  scaleX: number;
  /** Current vertical scale (1 = auto height). Drives axis-resize math. */
  scaleY: number;
}

/**
 * A single detected bubble projected onto the original manga page, used by the
 * read-only reference column. `bboxOnPage` is in the page's native pixel space;
 * the UI converts it to percentages against the loaded image's natural size.
 */
export interface OriginalPageBubble {
  id: string;
  kind: 'speech' | 'thought' | 'narration';
  text: string;
  bboxOnPage: { x: number; y: number; w: number; h: number };
}

/**
 * The original (pre-reframe) manga page shown beside the live preview as a
 * placement reference. `src` is a CORS-safe proxy URL for the full page image.
 */
export interface OriginalPageReference {
  pageIndex: number;
  src: string;
  bubbles: OriginalPageBubble[];
}

export type { WebtoonSliceManifestItem };

export interface WebtoonComposerState {
  /** Available reframed panels keyed by their natural panelIndex. */
  panels: ComposerPanel[];
  /** Reading order as a list of panelIndex values. */
  panelOrder: number[];
  /**
   * Ordered positions in `panelOrder` (index space) at which a new page begins.
   * Position 0 is the implicit first page and is never stored. A break "before
   * position k" means `panelOrder[k]` starts a new page.
   */
  pageBreaks: number[];
  /** True once the user has explicitly added or removed a page break via the UI. Prevents auto-re-seeding intentional empty pageBreaks arrays. */
  pageBreaksUserEdited: boolean;
  /** Bubbles keyed by pageIndex (raw from Firestore). */
  bubblesByPage: Record<number, BubbleItem[]>;

  // ── Settings ──────────────────────────────────────────────────────────
  gutterPx: number;
  /** Default canvas colour, used for any section without its own override. */
  backgroundColor: string;
  /**
   * Per-section canvas background colour, keyed by SECTION INDEX (0-based
   * reading-order position). The canvas is split into N equal-height horizontal
   * bands (N = panel count); band i is filled with `canvasSectionColors[i]`,
   * falling back to `backgroundColor`. These bands are pinned to fixed canvas
   * fractions, so a colour stays in place when a panel is moved/scaled over it.
   */
  canvasSectionColors: Record<number, string>;
  perPanelPadding: number;
  webtoonWidth: number;
  maxSliceHeight: number;
  /** Editorial soft target: max panels per exported slice/page (default 5). */
  panelsPerPage: number;

  /**
   * Per-bubble manual position overrides, keyed by bubble id. Absent entries
   * fall back to the auto-computed bboxOnPanel-scaled position.
   */
  bubbleOverrides: Record<string, BubblePositionOverride>;

  /**
   * Per-panel manual transforms (scale + horizontal nudge), keyed by panelIndex.
   * Absent entries fall back to the auto-computed full-width stacked layout.
   */
  panelOverrides: Record<number, PanelTransformOverride>;

  /**
   * Ids of bubbles the user has hidden (dropped from the composed/exported
   * strip). Useful for pruning noisy auto-detected narration boxes.
   */
  hiddenBubbleIds: string[];

  /** User-authored SFX / onomatopoeia text overlays. */
  sfxItems: SfxItem[];

  // ── Results ───────────────────────────────────────────────────────────
  slices: WebtoonSliceManifestItem[];

  // ── UI / progress ─────────────────────────────────────────────────────
  isLoading: boolean;
  isStitching: boolean;
  isExporting: boolean;
  statusMessage: string;
}
