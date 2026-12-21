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

  it('says known codes in plain words and never shows a developer line (handoff 4.3)', () => {
    expect(submitFailureText({ code: 'duplicate_request', error: 'x' }, 'fb', 'en')).toBe(
      'This is already starting. Wait for it to finish.'
    );
    expect(submitFailureText({}, 'Failed to submit RC3 frame job', 'en')).not.toContain('RC3');
    expect(submitFailureText({ error: 'script_not_approved' }, '', 'en')).not.toBe('script_not_approved');
    expect(submitFailureText({ error: 'The story changed. Reload the page.' }, 'fb', 'en')).toBe(
      'The story changed. Reload the page.'
    );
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

describe('CC-3 (Phase A review M-3): a job refused because Step 3 changed', () => {
  it('is said in the page words in either language, never the server sentence', () => {
    const data = { code: 'step3_changed', error: 'An approved character or item in Step 3 changed after this direction was made: C_X.' };
    expect(submitFailureText(data, 'fallback', 'ko')).toBe(translate('rc3_job_refused_step3_changed', 'ko'));
    expect(submitFailureText(data, 'fallback', 'en')).toBe(translate('rc3_job_refused_step3_changed', 'en'));
    expect(translate('rc3_job_refused_step3_changed', 'ko')).not.toBe(translate('rc3_job_refused_step3_changed', 'en'));
  });

  it('leaves every other refusal as it was', () => {
    expect(submitFailureText({ code: 'sheets_changed', error: 'server words' }, 'fallback', 'ko')).toBe('server words');
    expect(submitFailureText({ error: '' }, 'fallback', 'ko')).toBe('fallback');
  });
});

describe('jobFailureText', () => {
  it('says a provider limit and a time-out in plain words, and hides developer lines', async () => {
    const { jobFailureText } = await import('./refusal');
    expect(jobFailureText('RuntimeError: Quota exceeded. Please check your API usage.', 'en')).toBe(
      'The drawing or video service reached its usage limit, so this was not finished. Try again later.'
    );
    expect(jobFailureText('deadline exceeded after 600s', 'en')).toMatch(/took too long/);
    expect(jobFailureText('KeyError: shot_facts', 'en')).toBe('This could not be finished. Try again.');
    expect(jobFailureText('InvalidArgument: 400 Property step3Planning contains an invalid nested entity.', 'en')).toBe(
      'This could not be finished. Try again.'
    );
    // A drawing that stopped because the database did: the page showed exactly these words (2026-12-19).
    for (const raw of ['Unknown: None', 'Cancelled: None', 'RuntimeError: ', 'None', 'Unavailable: 503 connection reset', 'Aborted: Too much contention']) {
      expect(jobFailureText(raw, 'en')).toBe('This could not be finished. Try again.');
      expect(jobFailureText(raw, 'ko')).toBe(translate('error_job_failed_generic', 'ko'));
    }
    expect(jobFailureText('Nothing was drawn: the place has no plan yet.', 'en')).toBe('Nothing was drawn: the place has no plan yet.');
    expect(jobFailureText('failed', 'en')).toBe('This could not be finished. Try again.');
    expect(jobFailureText('The door is shut in this shot but open in the last one.', 'en')).toBe(
      'The door is shut in this shot but open in the last one.'
    );
  });
});

describe('already_running', () => {
  it('is said as the plain "already running" sentence', async () => {
    const { submitFailureText } = await import('./refusal');
    expect(submitFailureText({ code: 'already_running', error: 'This is already running.' }, 'fallback', 'en')).toBe(
      "This is already running. The result will show here when it's done."
    );
  });
});

describe('actionFailureText (handoff §4.3)', () => {
  it('a dropped connection, a developer line and a sentence for people', async () => {
    const { actionFailureText } = await import('./refusal');
    expect(actionFailureText('Failed to fetch', 'en')).toBe(translate('error_network', 'en'));
    expect(actionFailureText(new TypeError('NetworkError when attempting to fetch resource.'), 'ko')).toBe(translate('error_network', 'ko'));
    expect(actionFailureText('Failed to cancel job', 'ko')).toBe(translate('error_action_failed_generic', 'ko'));
    expect(actionFailureText('Unknown error', 'ko')).toBe(translate('error_action_failed_generic', 'ko'));
    expect(actionFailureText(undefined, 'ko')).toBe(translate('error_action_failed_generic', 'ko'));
    expect(actionFailureText('This clip is already being made.', 'ko')).toBe('This clip is already being made.');
  });
});

describe('heldFrameText', () => {
  it('says in the page\'s words why a keyframe was held before it was paid for, and nothing for any other failure', async () => {
    const { heldFrameText, jobFailureText } = await import('./refusal');
    const held = 'FRAME_HELD_BEHIND_DOOR: Narin is behind the closed Studio Front Door in this shot.';
    expect(heldFrameText(held, 'en')).toMatch(/door is closed in this shot/);
    expect(heldFrameText(held, 'ko')).toMatch(/비용도 들지 않았어요/);
    expect(jobFailureText('FRAME_HELD_DOOR_PICTURE: x', 'en')).toMatch(/opens on one side/);
    expect(heldFrameText('RuntimeError: x', 'en')).toBeNull();
    expect(heldFrameText(null, 'en')).toBeNull();
  });
});
