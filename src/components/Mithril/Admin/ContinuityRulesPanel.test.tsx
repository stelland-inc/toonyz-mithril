// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import {
  ContinuityRulesError,
  RULE_NAME_KEYS,
  type ContinuityRulesResponse,
} from '@/lib/rc3/continuityRules';
import ContinuityRulesPanel from './ContinuityRulesPanel';

const t = (key: TranslationKey) => translate(key, 'ko');
const AT = '2026-11-18T05:00:00+00:00';

function data(over: Partial<ContinuityRulesResponse> = {}): ContinuityRulesResponse {
  return {
    record: { status: 'missing', revision: null, updatedAt: null },
    threshold: { rate: 0.2, strictlyAbove: true, minLabels: 20 },
    rules: Object.keys(RULE_NAME_KEYS).map((ruleId) => ({
      ruleId,
      stage: 'S2',
      since: null,
      reason: null,
      countFrom: null,
      aggregate: null,
    })),
    alwaysGating: ['NOT_REACHABLE', 'SIDE_CHANGE'],
    lastChange: null,
    history: [],
    ...over,
  };
}

function show(load: () => Promise<ContinuityRulesResponse>) {
  return render(
    <LanguageProvider>
      <ContinuityRulesPanel load={load} />
    </LanguageProvider>
  );
}

afterEach(cleanup);

describe('RC4 E4c ContinuityRulesPanel', () => {
  it('with no record: every check needs an answer, in plain words, codes folded', async () => {
    show(async () => data());
    expect(await screen.findByText(t('rc3_continuity_rules_summary_missing'))).toBeTruthy();
    expect(screen.getByText(interpolate(t('rc3_continuity_rules_intro'), { percent: '20', min: '20' }))).toBeTruthy();
    expect(screen.getAllByText(t('rc3_continuity_rules_stage_answer'))).toHaveLength(18);
    expect(screen.getByText(t('rc3_continuity_rules_rule_ct25'))).toBeTruthy();
    // The summary already says it is not calibrated: no second line repeats it (browser check fix).
    expect(screen.queryByTestId('continuity-rules-when')).toBeNull();
    // The rule code is only under "Details", folded.
    const details = screen.getByTestId('continuity-rule-details-CT25');
    expect(details.querySelector('button')!.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(details.querySelector('button')!);
    expect(details.querySelector('button')!.getAttribute('aria-expanded')).toBe('true');
    expect(details.textContent).toContain('CT25');
  });

  it('a rule at S1, its share and readiness, and the history', async () => {
    const base = data();
    const rules = base.rules.map((r) =>
      r.ruleId === 'CT25'
        ? { ...r, stage: 'S1' as const, since: AT, reason: 'OD-3' }
        : r.ruleId === 'CT07'
          ? { ...r, aggregate: { labelled: 21, falseAlarms: 5, rate: 5 / 21, readyFor: 'S1' as const, sources: {}, countFrom: null } }
          : r
    );
    show(async () =>
      data({
        record: { status: 'ok', revision: 2, updatedAt: AT },
        rules,
        lastChange: AT,
        history: [{ revision: 2, at: AT, command: 'rebuild', by: { uid: 'o' }, changes: [{ rule: 'CT25', from: 'S2', to: 'S1' }] }],
      })
    );
    expect(await screen.findByText(interpolate(t('rc3_continuity_rules_summary_some_warnings'), { count: '1' }))).toBeTruthy();
    expect(screen.getByText(t('rc3_continuity_rules_stage_warning'))).toBeTruthy();
    expect(screen.getByText(t('rc3_continuity_rules_ready'))).toBeTruthy();
    expect(screen.getByTestId('continuity-rule-CT07').textContent).toContain(
      interpolate(t('rc3_continuity_rules_share'), { percent: '24' })
    );
    expect(screen.getByText(interpolate(t('rc3_continuity_rules_last_change'), { date: '2026-11-18' }))).toBeTruthy();
    fireEvent.click(screen.getByTestId('continuity-rules-history').querySelector('button')!);
    expect(
      screen.getByText(
        interpolate(t('rc3_continuity_rules_history_warning'), { date: '2026-11-18', rules: t('rc3_continuity_rules_rule_ct25') })
      )
    ).toBeTruthy();
    // Warnings come first.
    expect(screen.getAllByRole('listitem')[0].getAttribute('data-testid')).toBe('continuity-rule-CT25');
  });

  it('an invalid record says the settings cannot be read', async () => {
    show(async () => data({ record: { status: 'invalid', revision: 4, updatedAt: null } }));
    expect(await screen.findByText(t('rc3_continuity_rules_summary_invalid'))).toBeTruthy();
    expect(screen.getByTestId('continuity-rules-when').textContent).toBe(t('rc3_continuity_rules_not_calibrated'));
  });

  it('hides itself where the v4 path is off (not_found)', async () => {
    const load = vi.fn(async () => {
      throw new ContinuityRulesError('off', 404, 'not_found');
    });
    const { container } = show(load);
    await waitFor(() => expect(load).toHaveBeenCalled());
    await waitFor(() => expect(container.querySelector('[data-testid="continuity-rules"]')).toBeNull());
  });

  it('any other failure: a plain error and Try again', async () => {
    let fail = true;
    const load = vi.fn(async () => {
      if (fail) throw new ContinuityRulesError('boom', 500);
      return data();
    });
    show(load);
    expect(await screen.findByTestId('continuity-rules-error')).toBeTruthy();
    fail = false;
    fireEvent.click(screen.getByText(t('rc3_continuity_rules_retry')));
    expect(await screen.findByText(t('rc3_continuity_rules_summary_missing'))).toBeTruthy();
    expect(load).toHaveBeenCalledTimes(2);
  });
});
