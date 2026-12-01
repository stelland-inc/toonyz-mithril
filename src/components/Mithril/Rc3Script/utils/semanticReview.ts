import type { Rc3ReviewSeverity, Rc3Run, Rc3SemanticFinding, Rc3SemanticReview } from "../../services/firestore/types";
import { indexScript, locate, type ReviewLocation } from "./reviewItems";

/**
 * #1059: the meaning review as the Script step shows it. Pure. Advisory: nothing here feeds `buildReviewItems`, the
 * review counts or the approval.
 */

/** A review "running" for longer than this lost its worker. Same age as the backend's `STUCK_AFTER`. */
export const REVIEW_STUCK_SECONDS = 2 * 60 * 60;

export type SemanticReviewKind =
  | "loading"
  | "never"
  | "running"
  | "done"
  /** The model answered that it could not review. */
  | "blocked"
  | "failed"
  /** Running for too long: its worker is gone. */
  | "lost"
  | "notRun"
  | "superseded";

export interface SemanticReviewView {
  kind: SemanticReviewKind;
  review: Rc3SemanticReview | null;
  /** The review is of another version of the script. */
  outdated: boolean;
}

/** The newest review; one whose server time has not landed yet is the newest. */
export function newestReview(reviews: Rc3SemanticReview[]): Rc3SemanticReview | null {
  const seconds = (r: Rc3SemanticReview) => r.createdAt?.seconds ?? Number.POSITIVE_INFINITY;
  return reviews.reduce<Rc3SemanticReview | null>((best, r) => (!best || seconds(r) > seconds(best) ? r : best), null);
}

export function semanticReviewView(
  reviews: Rc3SemanticReview[] | null,
  scriptDigest: string | null | undefined,
  nowSeconds: number
): SemanticReviewView {
  if (reviews === null) return { kind: "loading", review: null, outdated: false };
  const review = newestReview(reviews);
  if (!review) return { kind: "never", review: null, outdated: false };
  return { kind: kindOf(review, nowSeconds), review, outdated: review.scriptDigest !== scriptDigest };
}

function kindOf(review: Rc3SemanticReview, nowSeconds: number): SemanticReviewKind {
  switch (review.status) {
    case "running":
      return review.createdAt && nowSeconds - review.createdAt.seconds > REVIEW_STUCK_SECONDS ? "lost" : "running";
    case "done":
      return review.replyStatus === "blocked" ? "blocked" : "done";
    case "not_run":
      return "notRun";
    default:
      return review.status;
  }
}

export const SEVERITIES: readonly Rc3ReviewSeverity[] = ["critical", "major", "minor"];

/** Findings by severity, worst first, each group in the model's order; empty groups are left out. */
export function groupFindings(
  findings: Rc3SemanticFinding[]
): { severity: Rc3ReviewSeverity; findings: Rc3SemanticFinding[] }[] {
  return SEVERITIES.map((severity) => ({ severity, findings: findings.filter((f) => f.severity === severity) })).filter(
    (group) => group.findings.length > 0
  );
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * The lines and scenes of this script that a free-text `location` names, in its order. Only IDs the script has; a scene
 * is left out when one of its own lines is named too. Empty: show the text alone.
 */
export function findLocations(script: Rc3Run["script"], location: string): ReviewLocation[] {
  const index = indexScript(script);
  const ids = [...index.beats.keys(), ...index.scenes.keys()].filter(Boolean).sort((a, b) => b.length - a.length);
  if (ids.length === 0) return [];
  // Longest first, so "S01_B01" is never read as "S01"; not inside a longer ID.
  const pattern = new RegExp(`(?<![A-Za-z0-9_])(?:${ids.map(escapeRegExp).join("|")})(?![A-Za-z0-9_])`, "g");
  const places: ReviewLocation[] = [];
  for (const id of new Set(location.match(pattern) ?? [])) {
    const place = locate(index, id);
    if (place) places.push(place);
  }
  return places.filter((p) => p.line !== null || !places.some((other) => other.line !== null && other.scene === p.scene));
}
