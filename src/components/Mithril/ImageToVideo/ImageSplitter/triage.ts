// Pure, deterministic heuristic triage for manga panel detection quality.
//
// Detection returns only `box_2d` ([ymin, xmin, ymax, xmax] on a 0-1000 scale)
// and an optional label — there is NO confidence score from the model. So this
// module flags pages that likely need a human review based purely on the
// geometry of the detected panel boxes (plus a batch-level count comparison).
//
// No React, no DOM — safe to import in a Vitest node environment.

export type ReviewFlag =
  | 'too-few-panels' // 0 or 1 panel detected on the page
  | 'high-overlap' // IoU between any two boxes exceeds threshold
  | 'low-coverage' // union of panel areas covers too little of the page
  | 'degenerate-box' // a box is tiny or has an extreme aspect ratio
  | 'count-outlier'; // panel count is far from the batch median

export interface ReviewFlagDetail {
  flag: ReviewFlag;
  message: string;
}

export interface PageQuality {
  flags: ReviewFlagDetail[];
  needsReview: boolean;
}

export interface TriageThresholds {
  /** Pages with at most this many panels are flagged as too-few-panels. */
  minPanels: number;
  /** Any pair of boxes with IoU strictly above this is flagged as high-overlap. */
  overlapIoU: number;
  /** Pages whose panel-union covers strictly less than this fraction of the page are low-coverage. */
  minCoverage: number;
  /** Boxes whose area is below this fraction of the page are degenerate (tiny). */
  minBoxArea: number;
  /** Boxes whose longer/shorter side ratio exceeds this are degenerate (extreme aspect). */
  maxAspectRatio: number;
  /**
   * A page is a count-outlier when |count - median| is at least
   * max(absoluteCountTolerance, median). Only applied when a median is provided.
   */
  absoluteCountTolerance: number;
}

export const DEFAULT_TRIAGE_THRESHOLDS: TriageThresholds = {
  minPanels: 1,
  overlapIoU: 0.5,
  minCoverage: 0.5,
  minBoxArea: 0.005, // 0.5% of the page
  maxAspectRatio: 8,
  absoluteCountTolerance: 3,
};

// box_2d is [ymin, xmin, ymax, xmax] on a 0-1000 scale.
type Box = number[];

const PAGE_SIDE = 1000;
const PAGE_AREA = PAGE_SIDE * PAGE_SIDE;

function boxWidth(box: Box): number {
  return Math.max(0, box[3] - box[1]);
}

function boxHeight(box: Box): number {
  return Math.max(0, box[2] - box[0]);
}

/** Raw box area in 0-1000^2 units. */
export function boxArea(box: Box): number {
  return boxWidth(box) * boxHeight(box);
}

/** Intersection area of two boxes in 0-1000^2 units. */
export function intersectionArea(a: Box, b: Box): number {
  const top = Math.max(a[0], b[0]);
  const left = Math.max(a[1], b[1]);
  const bottom = Math.min(a[2], b[2]);
  const right = Math.min(a[3], b[3]);
  const w = Math.max(0, right - left);
  const h = Math.max(0, bottom - top);
  return w * h;
}

/** Intersection-over-union of two boxes (0..1). */
export function iou(a: Box, b: Box): number {
  const inter = intersectionArea(a, b);
  if (inter <= 0) return 0;
  const union = boxArea(a) + boxArea(b) - inter;
  if (union <= 0) return 0;
  return inter / union;
}

/**
 * Approximate fraction of the page covered by the union of all panel boxes.
 *
 * Approximation: sum of individual areas minus the sum of pairwise
 * intersections (inclusion-exclusion truncated at the pairwise term). For the
 * typical manga layout — mostly non-overlapping panels — this is exact; when
 * three or more boxes mutually overlap it slightly under-counts the union,
 * which only makes low-coverage flagging more conservative (it never
 * over-reports coverage). Each box area is clamped to the page so out-of-range
 * boxes cannot inflate the result, and the final ratio is clamped to [0, 1].
 */
export function unionCoverage(boxes: Box[]): number {
  if (boxes.length === 0) return 0;

  // Clamp each box to the page bounds before measuring area.
  const clamped = boxes.map((box) => [
    Math.max(0, Math.min(PAGE_SIDE, box[0])),
    Math.max(0, Math.min(PAGE_SIDE, box[1])),
    Math.max(0, Math.min(PAGE_SIDE, box[2])),
    Math.max(0, Math.min(PAGE_SIDE, box[3])),
  ]);

  let area = 0;
  for (const box of clamped) {
    area += boxArea(box);
  }
  for (let i = 0; i < clamped.length; i++) {
    for (let j = i + 1; j < clamped.length; j++) {
      area -= intersectionArea(clamped[i], clamped[j]);
    }
  }

  return Math.max(0, Math.min(1, area / PAGE_AREA));
}

/** Longer-side / shorter-side ratio of a box (>= 1), or Infinity if degenerate. */
export function aspectRatio(box: Box): number {
  const w = boxWidth(box);
  const h = boxHeight(box);
  if (w <= 0 || h <= 0) return Infinity;
  return Math.max(w, h) / Math.min(w, h);
}

/** Median of a numeric list (0 for empty). */
export function median(values: number[]): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 0
    ? (sorted[mid - 1] + sorted[mid]) / 2
    : sorted[mid];
}

export function analyzePageQuality(
  page: { panels: { box_2d: number[] }[] },
  opts?: { medianPanelCount?: number; thresholds?: Partial<TriageThresholds> }
): PageQuality {
  const thresholds: TriageThresholds = {
    ...DEFAULT_TRIAGE_THRESHOLDS,
    ...(opts?.thresholds ?? {}),
  };
  const flags: ReviewFlagDetail[] = [];
  const panels = page.panels;
  const count = panels.length;

  // too-few-panels
  if (count <= thresholds.minPanels) {
    flags.push({
      flag: 'too-few-panels',
      message:
        count === 0
          ? 'No panels were detected on this page.'
          : `Only ${count} panel detected — the page may be under-segmented.`,
    });
  }

  // high-overlap (any pair)
  let maxIoU = 0;
  for (let i = 0; i < panels.length; i++) {
    for (let j = i + 1; j < panels.length; j++) {
      const value = iou(panels[i].box_2d, panels[j].box_2d);
      if (value > maxIoU) maxIoU = value;
    }
  }
  if (maxIoU > thresholds.overlapIoU) {
    flags.push({
      flag: 'high-overlap',
      message: `Two panels overlap heavily (IoU ${maxIoU.toFixed(2)}) — boxes may be duplicated.`,
    });
  }

  // low-coverage (only meaningful when at least one panel exists)
  if (count > 0) {
    const coverage = unionCoverage(panels.map((p) => p.box_2d));
    if (coverage < thresholds.minCoverage) {
      flags.push({
        flag: 'low-coverage',
        message: `Panels cover only ${Math.round(coverage * 100)}% of the page — content may be missing.`,
      });
    }
  }

  // degenerate-box (tiny area or extreme aspect ratio)
  let hasTiny = false;
  let hasExtremeAspect = false;
  for (const panel of panels) {
    const areaFraction = boxArea(panel.box_2d) / PAGE_AREA;
    if (areaFraction < thresholds.minBoxArea) hasTiny = true;
    if (aspectRatio(panel.box_2d) > thresholds.maxAspectRatio) hasExtremeAspect = true;
  }
  if (hasTiny || hasExtremeAspect) {
    const reasons: string[] = [];
    if (hasTiny) reasons.push('a panel is too small');
    if (hasExtremeAspect) reasons.push('a panel has an extreme aspect ratio');
    flags.push({
      flag: 'degenerate-box',
      message: `Suspicious panel shape — ${reasons.join(' and ')}.`,
    });
  }

  // count-outlier (relative to the batch median, when available)
  if (opts?.medianPanelCount !== undefined) {
    const med = opts.medianPanelCount;
    const tolerance = Math.max(thresholds.absoluteCountTolerance, med);
    if (Math.abs(count - med) >= tolerance) {
      flags.push({
        flag: 'count-outlier',
        message: `Panel count (${count}) is far from the batch median (${med}).`,
      });
    }
  }

  return { flags, needsReview: flags.length > 0 };
}

/**
 * Analyze a whole batch of pages, computing the median panel count internally
 * so each page can be checked for count-outlier status. Returns a map keyed by
 * page id.
 */
export function analyzeBatchQuality(
  pages: { id: string; panels: { box_2d: number[] }[] }[],
  thresholds?: Partial<TriageThresholds>
): Record<string, PageQuality> {
  const medianPanelCount = median(pages.map((p) => p.panels.length));
  const result: Record<string, PageQuality> = {};
  for (const page of pages) {
    result[page.id] = analyzePageQuality(page, {
      medianPanelCount,
      thresholds,
    });
  }
  return result;
}
