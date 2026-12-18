/**
 * Owner decision R3 (2026-11-18): what Make again and Re-voice may cost, from the server's rates
 * (`/rc3-approvals/config` → `clipCost`). Estimates only: the clip records what was actually paid.
 */
import type { Rc3ClipCostRates } from '@/lib/rc3/useRc3Config';

export type { Rc3ClipCostRates };

/** Characters per second assumed when a clip has no recorded line text (a fast Korean line is about 7-8). */
const CHARS_PER_SEC = 15;

export interface Rc3RenderEstimate {
  /** One render. */
  low: number;
  /** Every render the shot may take. Equals `low` when only one render is possible. */
  high: number;
  renders: number;
}

/** Make again: one render of the shot, up to `dialogueRenders` when its line is lip-synced. */
export function makeAgainEstimate(
  rates: Rc3ClipCostRates | null | undefined,
  lengthSec: number,
  speaks: boolean
): Rc3RenderEstimate | null {
  if (!rates || !(rates.usdPerSec > 0) || !(lengthSec > 0)) return null;
  const low = lengthSec * rates.usdPerSec;
  const renders = speaks ? Math.max(1, Math.floor(rates.dialogueRenders)) : 1;
  return { low, high: low * renders, renders };
}

/**
 * Re-voice: no video render. At most a new take of the line (charged only when its delivery or voice changed)
 * and two speech checks of the clip's length.
 */
export function revoiceEstimate(
  rates: Rc3ClipCostRates | null | undefined,
  lengthSec: number,
  spoken: string | null | undefined
): number | null {
  if (!rates || !(lengthSec > 0)) return null;
  const chars = spoken?.length || Math.ceil(lengthSec * CHARS_PER_SEC);
  return chars * rates.ttsUsdPerChar + (2 * lengthSec * rates.sttUsdPerHour) / 3600;
}

/** "$0.61", or "<$0.01" for anything smaller than a cent. */
export function formatUsd(usd: number): string {
  return usd < 0.01 ? '<$0.01' : `$${usd.toFixed(2)}`;
}

/**
 * Handoff P1-6: what making every clip of a plan once is estimated at, from the server's per-second rate and each plan
 * job's length. One render per clip (retries of lip-synced lines can add more); null when the rate is unknown.
 */
export function planClipsEstimate(
  rates: Rc3ClipCostRates | null | undefined,
  jobs: ReadonlyArray<{ request_duration_sec?: number | null }> | null | undefined
): number | null {
  if (!rates || !(rates.usdPerSec > 0) || !jobs || jobs.length === 0) return null;
  const seconds = jobs.reduce((sum, job) => sum + (job.request_duration_sec && job.request_duration_sec > 0 ? job.request_duration_sec : 0), 0);
  return seconds > 0 ? seconds * rates.usdPerSec : null;
}

/** What several clips are estimated at together; null when any of them is unknown. */
export function sumEstimates(estimates: ReadonlyArray<Rc3RenderEstimate | null>): Rc3RenderEstimate | null {
  if (estimates.length === 0 || estimates.some((estimate) => estimate === null)) return null;
  return (estimates as Rc3RenderEstimate[]).reduce(
    (sum, estimate) => ({ low: sum.low + estimate.low, high: sum.high + estimate.high, renders: sum.renders + estimate.renders }),
    { low: 0, high: 0, renders: 0 }
  );
}

/** The limit offered when the clips left need more than what is left: the need, rounded up to half a dollar. */
export function suggestedLimit(neededUsd: number): number {
  return Math.floor(neededUsd * 2 + 1) / 2;
}
