/**
 * #764: does an adaptation document describe the split that is currently in Firestore?
 *
 * The join between a split part and the adaptation made from it is positional —
 * `storySplits.parts[partIndex]` against `storyAdaptation/data/parts/part_{partIndex}`.
 * Re-splitting is not an edge case (`EPISODE_AUTO_SPLIT_ENABLED` lets the model choose the
 * episode count, and `clearStorySplits` does not cascade), so a re-split with a different
 * count silently repoints `episode_no`, `next_episode_hook`, and the `case_id` link that
 * ties A2's cut record to a case.
 *
 * Pure, so the rule is testable without Firestore.
 */

/** Both Firestore SDKs hand back a `Timestamp`; a doc that round-tripped through JSON
 *  carries the raw `{seconds, nanoseconds}` instead. Accept either. */
export interface TimestampLike {
  toMillis?: () => number;
  seconds?: number;
  nanoseconds?: number;
}

export interface SplitProvenanceInput {
  /** `StorySplitsDocument.jobId` / `.generatedAt` — the split currently in Firestore. */
  splits: { jobId?: string; generatedAt?: TimestampLike | null } | null;
  /** The adaptation document's recorded claim. */
  doc: { sourceSplitJobId?: string; sourceSplitGeneratedAt?: TimestampLike | null };
}

export type SplitProvenanceStatus =
  /** The document names the split that is in Firestore now. */
  | 'match'
  /** It names a different one — anything split-derived would be misattributed. */
  | 'mismatch'
  /** No claim to check: the document predates #764, or there is no split to compare to. */
  | 'unknown';

function toMillis(value: TimestampLike | null | undefined): number | null {
  if (!value) return null;
  if (typeof value.toMillis === 'function') return value.toMillis();
  if (typeof value.seconds === 'number') {
    return value.seconds * 1000 + Math.floor((value.nanoseconds ?? 0) / 1e6);
  }
  return null;
}

/**
 * `generatedAt` decides when both sides carry one — it is the only signal that catches a
 * re-split which reused the same job id, and it is present even for a split whose parts
 * were never persisted. `jobId` is the fallback for documents written before the split
 * document carried a timestamp.
 */
export function splitProvenanceStatus({
  splits,
  doc,
}: SplitProvenanceInput): SplitProvenanceStatus {
  const claimedJobId = doc.sourceSplitJobId;
  const claimedAt = toMillis(doc.sourceSplitGeneratedAt);
  if (!claimedJobId && claimedAt === null) return 'unknown';

  if (!splits) return 'unknown';

  const currentAt = toMillis(splits.generatedAt);
  if (claimedAt !== null && currentAt !== null) {
    return claimedAt === currentAt ? 'match' : 'mismatch';
  }

  if (claimedJobId && splits.jobId) {
    return claimedJobId === splits.jobId ? 'match' : 'mismatch';
  }

  // A claim exists but the current split offers nothing comparable — a split document
  // holding only parts, say. Unprovable either way; do not call that a mismatch.
  return 'unknown';
}
