/** Lip-sync outcome of a dialogue clip (#1009 R3, R11). Same codes on RC3 clips and trailer jobs. */
export type LipsyncStatus = "applied" | "fallback" | "skipped";

export interface LipsyncBadgeData {
  status: LipsyncStatus;
  /** Why it is not lip-synced; null when applied. */
  reason: string | null;
  /** Seedance renders spent on the clip (1 when the first render passed). */
  renders: number;
}

/**
 * The badge data for a clip, or null for a clip with no spoken line or one made before lip-sync
 * existed. `attempts` lists only failed renders, so a pass after `n` failures took `n + 1` renders.
 */
export function lipsyncBadgeData(
  status: LipsyncStatus | null | undefined,
  reason: string | null | undefined,
  attempts: readonly unknown[] | null | undefined
): LipsyncBadgeData | null {
  if (!status) return null;
  const failed = attempts?.length ?? 0;
  return {
    status,
    reason: status === "applied" ? null : (reason ?? null),
    renders: status === "applied" ? failed + 1 : Math.max(failed, 1),
  };
}

/** What a trailer clip stores per variant after a Seedance render with a spoken line (#1009 R3). */
export interface TrailerLipsync {
  status: LipsyncStatus;
  /** Why the shipped clip is not lip-synced (`fallback` / `skipped`). */
  reason: string | null;
  /** Failed renders before the end: `{attempt, reason}`. */
  attempts: { attempt: number; reason: string }[];
}

export function trailerLipsyncBadge(value: TrailerLipsync | null | undefined): LipsyncBadgeData | null {
  return lipsyncBadgeData(value?.status, value?.reason, value?.attempts);
}
