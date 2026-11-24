import type {
  CreditTransaction,
  GroupedCharge,
  UserCredits,
} from '@/components/Mithril/services/firestore/types';

/**
 * Display unit (#1053 S12). Unset or invalid rate = USD; a positive rate shows credits.
 * `NEXT_PUBLIC_CREDITS_PER_USD` is read here so every surface agrees.
 */
export function getCreditsPerUsd(): number | null {
  const raw = process.env.NEXT_PUBLIC_CREDITS_PER_USD;
  if (!raw) return null;
  const rate = Number(raw);
  return Number.isFinite(rate) && rate > 0 ? rate : null;
}

/** `$1.23` with no rate; `12.3` (one decimal, credits) with a rate. Negatives keep the sign. */
export function formatSpend(usd: number, rate: number | null = getCreditsPerUsd()): string {
  const sign = usd < 0 ? '-' : '';
  const abs = Math.abs(usd);
  if (rate === null) return `${sign}$${abs.toFixed(2)}`;
  const credits = Math.round(abs * rate * 10) / 10;
  return `${sign}${credits.toFixed(1)}`;
}

/**
 * `formatSpend` plus the unit word when credits are shown (`unit` is the localized "credits").
 * USD already carries its `$`, so no unit is added then.
 */
export function formatSpendLabel(
  usd: number,
  unit: string,
  rate: number | null = getCreditsPerUsd()
): string {
  return rate === null ? formatSpend(usd, rate) : `${formatSpend(usd, rate)} ${unit}`;
}

export type BalanceLevel = 'ok' | 'low' | 'empty' | 'no_grant' | 'not_limited';

/** Below this share of the granted total the chip turns amber (S13). */
export const LOW_BALANCE_SHARE = 0.1;

/**
 * S13 / S10a: which state the chip shows. No grant is "not limited" for an admin (never blocked)
 * and "no grant" for everyone else; with a grant, red at 0 or less, amber below 10% of granted.
 */
export function balanceLevel(
  remaining: number | null,
  granted: number | null,
  isAdmin: boolean
): BalanceLevel {
  if (remaining === null) return isAdmin ? 'not_limited' : 'no_grant';
  if (remaining <= 0) return 'empty';
  if (granted !== null && granted > 0 && remaining < granted * LOW_BALANCE_SHARE) return 'low';
  return 'ok';
}

/** S2: `granted - (used - baseline)`; `null` with no grant. */
export function remainingUsd(doc: UserCredits | null | undefined): number | null {
  if (!doc || typeof doc.granted_usd !== 'number') return null;
  return doc.granted_usd - ((doc.total_used_usd ?? 0) - (doc.baseline_used_usd ?? 0));
}

/**
 * S6: group ledger rows by `job_id`. Deducted = sum of the job's rows, after = the latest row's
 * `balance_after_usd`, before = after + deducted. Old rows with no balance give `null`
 * before/after. Newest job first (by its latest row).
 */
export function groupChargesByJob(rows: CreditTransaction[]): GroupedCharge[] {
  const byJob = new Map<string, CreditTransaction[]>();
  for (const row of rows) {
    const list = byJob.get(row.job_id);
    if (list) list.push(row);
    else byJob.set(row.job_id, [row]);
  }
  const groups: GroupedCharge[] = [];
  byJob.forEach((jobRows, jobId) => {
    const sorted = [...jobRows].sort((a, b) => a.created_at.localeCompare(b.created_at));
    const latest = sorted[sorted.length - 1];
    const deducted = sorted.reduce((sum, r) => sum + r.cost_usd, 0);
    const after = typeof latest.balance_after_usd === 'number' ? latest.balance_after_usd : null;
    groups.push({
      jobId,
      projectId: latest.project_id,
      jobType: latest.job_type,
      deductedUsd: deducted,
      beforeUsd: after === null ? null : after + deducted,
      afterUsd: after,
      estimated: sorted.some((r) => r.estimated === true),
      createdAt: latest.created_at,
    });
  });
  return groups.sort((a, b) => b.createdAt.localeCompare(a.createdAt));
}
