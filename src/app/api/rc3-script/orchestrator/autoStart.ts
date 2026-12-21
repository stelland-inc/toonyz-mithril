/**
 * Shared bits of the three auto-startable submit proxies (#1023): the optional `auto` field and
 * the error body for the two refusals the backend sends as an object.
 */
export type Rc3AutoTrigger = "script_approval" | "direction_approval" | "storyboard_approval";

const TRIGGERS: readonly string[] = ["script_approval", "direction_approval", "storyboard_approval"];

/** `{ trigger }` for the backend body, or `undefined` (key dropped by JSON) for a manual submit. */
export function autoField(auto: unknown): { trigger: Rc3AutoTrigger } | undefined {
  const trigger = (auto as { trigger?: unknown } | null | undefined)?.trigger;
  return typeof trigger === "string" && TRIGGERS.includes(trigger)
    ? { trigger: trigger as Rc3AutoTrigger }
    : undefined;
}

/**
 * Error body for a refused submit. `already_started` / `already_exists` arrive as
 * `{code, message, jobId}` (`sheets_missing` adds `missing`; the 402 spend refusals add `balanceUsd` and `estimateUsd`); every other refusal is a plain string and is passed through.
 */
export function submitError(
  detail: unknown,
  fallback: string
): {
  error: string;
  code?: string;
  jobId?: string | null;
  missing?: unknown;
  balanceUsd?: number | null;
  estimateUsd?: number;
  committedUsd?: number;
  step3?: unknown;
  notReady?: unknown;
  review?: unknown;
  readiness?: unknown;
} {
  if (detail && typeof detail === "object") {
    const { code, message, jobId, missing, balanceUsd, estimateUsd, committedUsd, step3, notReady, review, readiness } =
      detail as Record<string, unknown>;
    return {
      error: typeof message === "string" && message ? message : fallback,
      ...(typeof code === "string" ? { code } : {}),
      ...(typeof jobId === "string" || jobId === null ? { jobId: jobId as string | null } : {}),
      // `sheets_missing` (#1025) names the script characters and places with no sheet.
      ...(missing && typeof missing === "object" ? { missing } : {}),
      // `balance_too_low` / `no_credits` (#1053 S16) carry the balance and the step's estimate in USD.
      ...(typeof balanceUsd === "number" || balanceUsd === null ? { balanceUsd: balanceUsd as number | null } : {}),
      ...(typeof estimateUsd === "number" ? { estimateUsd } : {}),
      // What the account's unfinished jobs still hold against the balance (#1053 step 16).
      ...(typeof committedUsd === "number" ? { committedUsd } : {}),
      // `step3_not_ready` (E-04b): the characters the approval check found not approved yet.
      ...(step3 && typeof step3 === "object" ? { step3 } : {}),
      // `storyboard_not_approved` (#1120) lists the shots that block and the reasons to look at.
      ...(Array.isArray(notReady) ? { notReady } : {}),
      ...(Array.isArray(review) ? { review } : {}),
      // `readiness_changed`: which shots can be drawn now, and their price, to confirm again.
      ...(readiness && typeof readiness === "object" ? { readiness } : {}),
    };
  }
  return { error: typeof detail === "string" && detail ? detail : fallback };
}
