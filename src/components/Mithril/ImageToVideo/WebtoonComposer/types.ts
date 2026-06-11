import type { BubbleItem, WebtoonPlacement } from '../WebtoonReframe/types';
import type { WebtoonSliceManifestItem } from '../../services/firestore/webtoonComposer';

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
}

/** A computed slice boundary over the composed strip. */
export interface SliceBoundary {
  index: number;
  /** Y offset (in composed strip px) where this slice starts. */
  startY: number;
  /** Height of this slice in composed strip px. */
  height: number;
  /** First panelIndex (in reading order position) included in the slice. */
  startPanel: number;
  /** Last panelIndex (in reading order position) included in the slice. */
  endPanel: number;
}

/**
 * A user-defined position override for a single bubble, keyed by bubble id.
 *
 * Coordinate space: ABSOLUTE composed-strip pixels (webtoon-output space).
 * `x`/`y` are the bubble's top-left corner measured from the top-left of the
 * full composed strip (the same space `PanelLayout.artX`/`artY` live in).
 * Only position is user-controlled; draw size stays `bboxOnPanel.w/h` scaled.
 */
export interface BubblePositionOverride {
  x: number;
  y: number;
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
}

export type { WebtoonSliceManifestItem };

export interface WebtoonComposerState {
  /** Available reframed panels keyed by their natural panelIndex. */
  panels: ComposerPanel[];
  /** Reading order as a list of panelIndex values. */
  panelOrder: number[];
  /** Bubbles keyed by pageIndex (raw from Firestore). */
  bubblesByPage: Record<number, BubbleItem[]>;

  // ── Settings ──────────────────────────────────────────────────────────
  gutterPx: number;
  backgroundColor: string;
  perPanelPadding: number;
  webtoonWidth: number;
  maxSliceHeight: number;

  /**
   * Per-bubble manual position overrides, keyed by bubble id. Absent entries
   * fall back to the auto-computed bboxOnPanel-scaled position.
   */
  bubbleOverrides: Record<string, BubblePositionOverride>;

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
