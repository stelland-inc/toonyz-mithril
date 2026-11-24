import { describe, expect, it } from 'vitest';
import { rc3AutoStartErrorText } from '@/components/Mithril/Rc3Script/utils/autoStart';
import { translate, type TranslationKey } from '@/lib/i18n';
import { isSpendRefusalCode, spendRefusalText, submitFailureText } from './refusal';

describe('spendRefusalText', () => {
  it('localizes balance_too_low with the balance and estimate', () => {
    const en = spendRefusalText({ code: 'balance_too_low', balanceUsd: 0.5, estimateUsd: 1.2 }, 'en');
    expect(en).toBe('Not enough balance: $0.50 left. This step needs $1.20.');
    const ko = spendRefusalText({ code: 'balance_too_low', balanceUsd: 0.5, estimateUsd: 1.2 }, 'ko');
    expect(ko).toContain('$0.50');
    expect(ko).not.toBe(en);
  });
  it('names what running jobs hold when that is why the balance is too low (#1053 step 16)', () => {
    const fields = { code: 'balance_too_low', balanceUsd: 0.86, estimateUsd: 0.61, committedUsd: 0.61 };
    expect(spendRefusalText(fields, 'en')).toBe(
      'Not enough balance: $0.86 left, $0.61 of it held by jobs still running. This step needs $0.61.'
    );
    expect(spendRefusalText(fields, 'ko')).toContain('진행 중인 작업');
    expect(spendRefusalText({ ...fields, committedUsd: 0 }, 'en')).toBe('Not enough balance: $0.86 left. This step needs $0.61.');
  });
  it('localizes no_credits and ignores other codes', () => {
    expect(spendRefusalText({ code: 'no_credits', balanceUsd: null, estimateUsd: 1 }, 'en')).toBe('This account has no credits yet.');
    expect(spendRefusalText({ code: 'already_started' }, 'en')).toBeNull();
    expect(isSpendRefusalCode('x')).toBe(false);
  });
});

describe('submitFailureText', () => {
  it('uses the localized refusal for a spend code, else the proxy message, else the fallback', () => {
    expect(submitFailureText({ code: 'no_credits', error: 'raw' }, 'fb')).not.toBe('raw');
    expect(submitFailureText({ error: 'raw' }, 'fb')).toBe('raw');
    expect(submitFailureText({}, 'fb')).toBe('fb');
  });
});

describe('rc3AutoStartErrorText', () => {
  const t = (key: TranslationKey) => translate(key, 'en');
  it('shows the refusal for a spend code and the generic sentence otherwise', () => {
    expect(
      rc3AutoStartErrorText({ code: 'no_credits' }, t, { stage: 'Direction', step: 'Direction' }),
    ).toContain('no credits yet');
    expect(
      rc3AutoStartErrorText({ code: 'x_failed' }, t, { stage: 'Direction', step: 'Pick' }),
    ).toBe('Could not start Direction (x_failed). Start it from the Pick step.');
  });
});
