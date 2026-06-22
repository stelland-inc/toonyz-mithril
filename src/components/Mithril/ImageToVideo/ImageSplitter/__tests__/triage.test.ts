import { describe, it, expect } from 'vitest';
import {
  analyzePageQuality,
  analyzeBatchQuality,
  iou,
  unionCoverage,
  aspectRatio,
  boxArea,
  median,
  DEFAULT_TRIAGE_THRESHOLDS,
} from '../triage';

// Helpers to build box_2d ([ymin, xmin, ymax, xmax] on a 0-1000 scale).
const box = (ymin: number, xmin: number, ymax: number, xmax: number): number[] => [
  ymin,
  xmin,
  ymax,
  xmax,
];
const panel = (b: number[]) => ({ box_2d: b });

// A clean 4-panel page: a 2x2 grid that fully tiles the page, no overlap.
const cleanGrid = () => ({
  panels: [
    panel(box(0, 0, 500, 500)),
    panel(box(0, 500, 500, 1000)),
    panel(box(500, 0, 1000, 500)),
    panel(box(500, 500, 1000, 1000)),
  ],
});

const flagSet = (page: { panels: { box_2d: number[] }[] }, opts?: Parameters<typeof analyzePageQuality>[1]) =>
  new Set(analyzePageQuality(page, opts).flags.map((f) => f.flag));

describe('geometry primitives', () => {
  it('computes box area', () => {
    expect(boxArea(box(0, 0, 500, 500))).toBe(250000);
  });

  it('computes IoU for identical boxes as 1 and disjoint as 0', () => {
    expect(iou(box(0, 0, 500, 500), box(0, 0, 500, 500))).toBe(1);
    expect(iou(box(0, 0, 500, 500), box(0, 500, 500, 1000))).toBe(0);
  });

  it('computes IoU for half-overlapping boxes', () => {
    // Two 500x500 boxes overlapping in a 250x500 strip.
    // inter = 250*500 = 125000, union = 250000 + 250000 - 125000 = 375000.
    expect(iou(box(0, 0, 500, 500), box(0, 250, 500, 750))).toBeCloseTo(1 / 3, 5);
  });

  it('computes union coverage of a full tiling as ~1', () => {
    expect(unionCoverage(cleanGrid().panels.map((p) => p.box_2d))).toBeCloseTo(1, 5);
  });

  it('computes aspect ratio and median', () => {
    expect(aspectRatio(box(0, 0, 100, 1000))).toBeCloseTo(10, 5);
    expect(aspectRatio(box(0, 0, 500, 500))).toBe(1);
    expect(median([1, 2, 3])).toBe(2);
    expect(median([1, 2, 3, 4])).toBe(2.5);
    expect(median([])).toBe(0);
  });
});

describe('analyzePageQuality — clean page', () => {
  it('flags nothing for a well-formed grid', () => {
    const result = analyzePageQuality(cleanGrid());
    expect(result.needsReview).toBe(false);
    expect(result.flags).toEqual([]);
  });
});

describe('too-few-panels', () => {
  it('flags 0 panels', () => {
    expect(flagSet({ panels: [] })).toContain('too-few-panels');
  });

  it('flags 1 panel', () => {
    expect(flagSet({ panels: [panel(box(0, 0, 1000, 1000))] })).toContain('too-few-panels');
  });

  it('does not flag a multi-panel page', () => {
    expect(flagSet(cleanGrid())).not.toContain('too-few-panels');
  });
});

describe('high-overlap', () => {
  it('flags two heavily overlapping boxes', () => {
    const page = {
      panels: [
        panel(box(0, 0, 500, 500)),
        panel(box(10, 10, 510, 510)), // ~IoU 0.92 with the first
        panel(box(500, 500, 1000, 1000)),
        panel(box(500, 0, 1000, 500)),
      ],
    };
    expect(flagSet(page)).toContain('high-overlap');
  });

  it('does not flag non-overlapping boxes', () => {
    expect(flagSet(cleanGrid())).not.toContain('high-overlap');
  });
});

describe('low-coverage', () => {
  it('flags a page whose panels cover little of the page', () => {
    // Two small boxes far from filling the page.
    const page = {
      panels: [panel(box(0, 0, 100, 200)), panel(box(0, 800, 100, 1000))],
    };
    expect(flagSet(page)).toContain('low-coverage');
  });

  it('does not flag a fully-tiled page', () => {
    expect(flagSet(cleanGrid())).not.toContain('low-coverage');
  });
});

describe('degenerate-box', () => {
  it('flags a tiny panel', () => {
    // 30x30 = 900 / 1,000,000 = 0.0009 < 0.005 threshold.
    const page = {
      panels: [
        panel(box(0, 0, 700, 1000)),
        panel(box(700, 0, 730, 30)),
        panel(box(730, 0, 1000, 1000)),
      ],
    };
    expect(flagSet(page)).toContain('degenerate-box');
  });

  it('flags an extreme aspect-ratio panel', () => {
    // 1000 wide x 50 tall => aspect 20 > 8.
    const page = {
      panels: [
        panel(box(0, 0, 50, 1000)),
        panel(box(50, 0, 1000, 1000)),
      ],
    };
    expect(flagSet(page)).toContain('degenerate-box');
  });

  it('does not flag well-proportioned panels', () => {
    expect(flagSet(cleanGrid())).not.toContain('degenerate-box');
  });
});

describe('count-outlier', () => {
  it('flags a page whose count is far from the median', () => {
    // median 4, tolerance = max(3, 4) = 4 → a 0-panel page deviates by 4.
    const result = analyzePageQuality(
      { panels: [] },
      { medianPanelCount: 4 }
    );
    expect(result.flags.map((f) => f.flag)).toContain('count-outlier');
  });

  it('does not flag a page near the median', () => {
    // median 4, count 5 → deviation 1 < tolerance 4.
    const flags = flagSet(cleanGrid(), { medianPanelCount: 4 });
    expect(flags).not.toContain('count-outlier');
  });

  it('does not flag when no median is provided', () => {
    expect(flagSet(cleanGrid())).not.toContain('count-outlier');
  });
});

describe('threshold overrides', () => {
  it('respects an overridden overlap threshold', () => {
    const page = {
      panels: [
        panel(box(0, 0, 500, 500)),
        panel(box(0, 250, 500, 750)), // IoU 1/3
        panel(box(600, 0, 1000, 1000)),
      ],
    };
    // Default 0.5 → not flagged; lowered to 0.2 → flagged.
    expect(flagSet(page)).not.toContain('high-overlap');
    expect(flagSet(page, { thresholds: { overlapIoU: 0.2 } })).toContain('high-overlap');
  });

  it('respects an overridden minPanels threshold', () => {
    const page = cleanGrid();
    expect(flagSet(page, { thresholds: { minPanels: 5 } })).toContain('too-few-panels');
  });

  it('exposes sensible defaults', () => {
    expect(DEFAULT_TRIAGE_THRESHOLDS.overlapIoU).toBe(0.5);
    expect(DEFAULT_TRIAGE_THRESHOLDS.minPanels).toBe(1);
  });
});

describe('analyzeBatchQuality', () => {
  it('computes median internally and flags the outlier page', () => {
    const pages = [
      { id: 'a', panels: cleanGrid().panels },
      { id: 'b', panels: cleanGrid().panels },
      { id: 'c', panels: cleanGrid().panels },
      { id: 'd', panels: [] }, // outlier + too-few
    ];
    const result = analyzeBatchQuality(pages);
    expect(result.a.needsReview).toBe(false);
    expect(result.d.needsReview).toBe(true);
    expect(result.d.flags.map((f) => f.flag)).toContain('count-outlier');
    expect(result.d.flags.map((f) => f.flag)).toContain('too-few-panels');
  });

  it('forwards threshold overrides', () => {
    const pages = [{ id: 'a', panels: cleanGrid().panels }];
    const result = analyzeBatchQuality(pages, { minPanels: 5 });
    expect(result.a.flags.map((f) => f.flag)).toContain('too-few-panels');
  });
});
