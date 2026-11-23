import { describe, expect, it } from 'vitest';
import type { CreditTransaction } from '@/components/Mithril/services/firestore/types';
import { balanceLevel, formatSpend, formatSpendLabel, groupChargesByJob, remainingUsd } from './format';

const row = (over: Partial<CreditTransaction>): CreditTransaction => ({
  id: 'r',
  user_id: 'u',
  project_id: 'p',
  job_id: 'j1',
  job_type: 'rc3_script',
  provider_id: 'gemini',
  cost_usd: 0.1,
  created_at: '2026-11-23T10:00:00Z',
  ...over,
});

describe('formatSpend', () => {
  it('shows USD with no rate', () => {
    expect(formatSpend(1.234, null)).toBe('$1.23');
    expect(formatSpend(-0.5, null)).toBe('-$0.50');
  });
  it('shows credits with a rate, one decimal', () => {
    expect(formatSpend(1.234, 100)).toBe('123.4');
    expect(formatSpend(-0.5, 100)).toBe('-50.0');
  });
});

describe('remainingUsd', () => {
  it('is null with no grant', () => {
    expect(remainingUsd(null)).toBeNull();
    expect(remainingUsd({ user_id: 'u', total_used_usd: 3 })).toBeNull();
  });
  it('subtracts spend since the baseline', () => {
    expect(
      remainingUsd({ user_id: 'u', total_used_usd: 7, baseline_used_usd: 2, granted_usd: 10 }),
    ).toBe(5);
  });
});

describe('groupChargesByJob', () => {
  it('sums a job, takes after from its latest row, before = after + deducted', () => {
    const [g] = groupChargesByJob([
      row({ id: '1', cost_usd: 0.1, created_at: '2026-11-23T10:00:00Z', balance_after_usd: 4.9 }),
      row({ id: '2', cost_usd: 0.2, created_at: '2026-11-23T10:00:05Z', balance_after_usd: 4.7 }),
    ]);
    expect(g.deductedUsd).toBeCloseTo(0.3);
    expect(g.afterUsd).toBe(4.7);
    expect(g.beforeUsd).toBeCloseTo(5.0);
  });
  it('groups interleaved jobs, newest first', () => {
    const groups = groupChargesByJob([
      row({ id: '1', job_id: 'a', created_at: '2026-11-23T10:00:00Z', balance_after_usd: 4.9 }),
      row({ id: '2', job_id: 'b', created_at: '2026-11-23T10:00:01Z', balance_after_usd: 4.8 }),
      row({ id: '3', job_id: 'a', created_at: '2026-11-23T10:00:02Z', balance_after_usd: 4.7 }),
    ]);
    expect(groups.map((g) => g.jobId)).toEqual(['a', 'b']);
    expect(groups[0].deductedUsd).toBeCloseTo(0.2);
    expect(groups[1].deductedUsd).toBeCloseTo(0.1);
  });
  it('gives null before/after on old rows and on a null balance', () => {
    const old = groupChargesByJob([row({ job_id: 'o' })])[0];
    const nul = groupChargesByJob([row({ job_id: 'n', balance_after_usd: null })])[0];
    expect(old.afterUsd).toBeNull();
    expect(old.beforeUsd).toBeNull();
    expect(nul.afterUsd).toBeNull();
  });
  it('marks a job estimated when any row is', () => {
    const [g] = groupChargesByJob([row({ id: '1' }), row({ id: '2', estimated: true })]);
    expect(g.estimated).toBe(true);
  });
});

describe('formatSpendLabel', () => {
  it('adds the unit only for credits', () => {
    expect(formatSpendLabel(1, 'credits', null)).toBe('$1.00');
    expect(formatSpendLabel(1, 'credits', 100)).toBe('100.0 credits');
  });
});

describe('balanceLevel', () => {
  it('covers the four chip states', () => {
    expect(balanceLevel(4, 5, false)).toBe('ok');
    expect(balanceLevel(0.4, 5, false)).toBe('low');
    expect(balanceLevel(0, 5, false)).toBe('empty');
    expect(balanceLevel(-1, 5, true)).toBe('empty');
    expect(balanceLevel(null, null, false)).toBe('no_grant');
    expect(balanceLevel(null, null, true)).toBe('not_limited');
  });
  it('is exactly 10% still ok', () => {
    expect(balanceLevel(0.5, 5, false)).toBe('ok');
  });
});
