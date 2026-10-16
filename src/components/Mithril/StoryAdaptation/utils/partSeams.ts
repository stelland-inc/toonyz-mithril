import type { AdaptationCoverage, AdaptationOrderLint } from "../../services/firestore/types";

/** A gap this close to either end of a part is that part's opening or ending not being adapted.
 *  Same value as `AdaptationCoverageNotice`'s edge rule. */
const EDGE_RATIO = 0.02;

/** What a seam needs from one saved part: only fields the backend already stored (#909, #951). */
export interface SeamPart {
  coverage?: AdaptationCoverage | null;
  orderLint?: AdaptationOrderLint | null;
}

/** The join between part N and part N+1 (#952, client rule [2].3). Indexes are 0-based part indexes.
 *  `skippedTail` / `skippedHead` are 0-1 shares of the part left unadapted at that end (0 = none).
 *  `overlap` counts scenes in one of the two parts that quote the other (#951). */
export interface PartSeam {
  from: number;
  to: number;
  skippedTail: number;
  skippedHead: number;
  overlap: number;
  /** Either part has no saved report, so the seam cannot be judged. */
  unverified: boolean;
}

export function seamHasProblem(seam: PartSeam): boolean {
  return seam.skippedTail > 0 || seam.skippedHead > 0 || seam.overlap > 0;
}

function tailShare(coverage: AdaptationCoverage | null | undefined): number {
  const gap = coverage?.gaps?.find((g) => g.endRatio >= 1 - EDGE_RATIO);
  return gap ? Math.max(0, 1 - gap.startRatio) : 0;
}

function headShare(coverage: AdaptationCoverage | null | undefined): number {
  const gap = coverage?.gaps?.find((g) => g.startRatio <= EDGE_RATIO);
  return gap ? Math.max(0, gap.endRatio) : 0;
}

/** Quotes between the two neighbours, both directions: a scene of `a` found in `b`'s text or the reverse. */
function countQuotes(part: SeamPart | undefined, neighbour: number): number {
  return (part?.orderLint?.scenes ?? []).filter((s) => s.outOfPart?.partIndex === neighbour).length;
}

const verified = (part: SeamPart | undefined): boolean =>
  Boolean(part?.coverage && part.coverage.status !== "unverified");

/** One entry per pair of consecutive saved parts, in part order. A skip is part N's ending plus part
 *  N+1's opening left unadapted; an overlap is a scene quoting the neighbouring part. Built from the
 *  stored per-part reports, no new matching. Parts that were never generated leave no seam.
 *  Only adjacent quotes count: a quote from a part further away is not a seam problem. */
export function buildPartSeams(parts: Record<number, SeamPart | undefined>): PartSeam[] {
  const indexes = Object.keys(parts)
    .map(Number)
    .filter((i) => Number.isInteger(i) && parts[i])
    .sort((a, b) => a - b);
  const seams: PartSeam[] = [];
  for (const from of indexes) {
    const to = from + 1;
    const a = parts[from];
    const b = parts[to];
    if (!b) continue;
    seams.push({
      from,
      to,
      skippedTail: tailShare(a?.coverage),
      skippedHead: headShare(b.coverage),
      overlap: countQuotes(a, to) + countQuotes(b, from),
      unverified: !verified(a) || !verified(b),
    });
  }
  return seams;
}
