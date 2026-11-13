/** Lip-sync outcome of a dialogue clip (#1009 R3, R11). Same codes on RC3 clips and trailer jobs. */
export type LipsyncStatus = "applied" | "fallback" | "skipped";

export interface LipsyncBadgeData {
  status: LipsyncStatus;
  /** Why it is not lip-synced; null when applied. */
  reason: string | null;
  /** Seedance renders spent on the clip (1 when the first render passed). */
  renders: number;
  /** For `line_too_long`: the measured line and the limit it missed, in seconds. */
  fit?: LipsyncFit;
  /** True when the shipped clip carries no dialogue audio at all (no line laid, or the mux failed). */
  silent?: boolean;
}

/** What the backend records about the shipped clip's dialogue audio; absent on older clips. */
export type DialogueAudio = "voice" | "none";

export interface LipsyncFit {
  lineSec: number;
  limitSec: number;
}

/**
 * The badge data for a clip, or null for a clip with no spoken line or one made before lip-sync
 * existed. `attempts` lists only failed renders, so a pass after `n` failures took `n + 1` renders.
 */
export function lipsyncBadgeData(
  status: LipsyncStatus | null | undefined,
  reason: string | null | undefined,
  attempts: readonly unknown[] | null | undefined,
  fit?: LipsyncFit | null,
  audio?: DialogueAudio | null
): LipsyncBadgeData | null {
  if (!status) return null;
  const failed = attempts?.length ?? 0;
  const shownReason = status === "applied" ? null : (reason ?? null);
  return {
    status,
    reason: shownReason,
    renders: status === "applied" ? failed + 1 : Math.max(failed, 1),
    fit: shownReason === "line_too_long" && fit ? fit : undefined,
    silent: status !== "applied" && audio === "none" ? true : undefined,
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
