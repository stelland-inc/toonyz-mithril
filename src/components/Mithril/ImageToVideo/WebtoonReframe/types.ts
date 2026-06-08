export interface BubbleItem {
  id: string;
  ownerPanelIndex: number;
  bboxOnPage: { x: number; y: number; w: number; h: number };
  bboxOnPanel: { x: number; y: number; w: number; h: number };
  text: string;
  imageRef: string;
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
