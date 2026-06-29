/**
 * The placement transform the backend persists on each completed reframe doc.
 * Describes how the original panel art was placed onto the reframed output canvas.
 *
 * - The reframed output image is `targetWidth × targetHeight`.
 * - The original panel art is placed at `(offsetX, offsetY)` sized `scaledWidth × scaledHeight`.
 * - `origWidth / origHeight` is the colorized source panel's native pixel size.
 */
export interface WebtoonPlacement {
  targetWidth: number;
  targetHeight: number;
  offsetX: number;
  offsetY: number;
  scaledWidth: number;
  scaledHeight: number;
  origWidth: number;
  origHeight: number;
}

export interface BubbleItem {
  id: string;
  ownerPanelIndex: number;
  bboxOnPage: { x: number; y: number; w: number; h: number };
  bboxOnPanel: { x: number; y: number; w: number; h: number };
  text: string;
  imageRef: string;
  /**
   * What kind of overlay this box is. Backend-tagged. Narration/caption boxes
   * flow through the same pipeline as speech bubbles. Optional for backward
   * compatibility — older docs without this field are treated as 'speech'.
   */
  kind?: 'speech' | 'thought' | 'narration';
}

export interface PanelBBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface WebtoonBubbleDetectResult {
  bubbles: BubbleItem[];
}

export interface WebtoonPanelResult {
  reframedImageRef: string;
}

export interface WebtoonPageState {
  pageIndex: number;
  pageImageRef: string;         // full manga page S3 key
  panelBboxes: PanelBBox[];     // panel boxes in page pixel coordinates
  bubbleJobId?: string;
  bubbleStatus?: string;        // job status string
  bubbles?: BubbleItem[];
}

export interface WebtoonPanelState {
  panelIndex: number;
  pageIndex: number;
  sourceImageRef: string;       // colorized panel S3 key
  reframeJobId?: string;
  reframeStatus?: string;
  reframedImageRef?: string;
  imageUrl?: string;
  /** Placement transform written by the backend on reframe completion. */
  placement?: WebtoonPlacement;
  /** Native pixel width of the reframed image. Absent on older data. */
  imageW?: number;
  /** Native pixel height of the reframed image. Absent on older data. */
  imageH?: number;
}

export interface WebtoonReframeState {
  pages: WebtoonPageState[];
  panels: WebtoonPanelState[];
  targetWidth: number;
  targetAspectRatio: number;
  stylePrompt: string;
  isDetecting: boolean;
  isReframing: boolean;
}
