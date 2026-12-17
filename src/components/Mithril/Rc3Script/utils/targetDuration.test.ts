import { describe, expect, it } from 'vitest';

import { TRANSLATIONS, type TranslationKey } from '@/lib/i18n/translations.generated';

import {
  applySetupToForm,
  briefFormFromSetup,
  clampTargetDuration,
  DEFAULT_BRIEF_FORM,
  durationSecondsFromSetting,
  RC3_MAX_TARGET_DURATION_SEC,
  RC3_TARGET_DURATIONS,
  STORY_SETUP_DURATION_OPTIONS,
} from './brief';

// Stream B: Story setup offers 30-180 s (120 s added); a script may not ask for more than the final cut's music.
describe('video length choices', () => {
  it('offers 30, 60, 90, 120 and 180 seconds, the shortest first', () => {
    expect(RC3_TARGET_DURATIONS).toEqual([30, 60, 90, 120, 180]);
    expect(STORY_SETUP_DURATION_OPTIONS).toEqual(['30s', '60s', '90s', '120s', '180s']);
    expect(RC3_MAX_TARGET_DURATION_SEC).toBe(Math.max(...RC3_TARGET_DURATIONS));
  });

  it('has a Korean and an English label for every choice', () => {
    for (const option of STORY_SETUP_DURATION_OPTIONS) {
      const row = TRANSLATIONS[`mithril_home_duration_${option}` as TranslationKey] as { ko: string; en: string };
      expect(row.ko).toBe(`${option.slice(0, -1)}초`);
      expect(row.en).toBe(option);
    }
  });

  it('carries every choice into the Script brief', () => {
    for (const seconds of RC3_TARGET_DURATIONS) {
      expect(durationSecondsFromSetting(`${seconds}s`)).toBe(seconds);
      const { form } = briefFormFromSetup(DEFAULT_BRIEF_FORM, { targetDuration: `${seconds}s` });
      expect(form.targetDurationSec).toBe(seconds);
      expect(applySetupToForm(DEFAULT_BRIEF_FORM, { targetDuration: `${seconds}s` }, { length: false, conditions: true })
        .targetDurationSec).toBe(seconds);
    }
  });

  it('keeps an old project\'s saved length as it is', () => {
    expect(durationSecondsFromSetting('45s')).toBe(45);
    const { form } = briefFormFromSetup(DEFAULT_BRIEF_FORM, { targetDuration: '45s' });
    expect(form.targetDurationSec).toBe(45);
  });

  it('keeps a typed length between 1 s and 180 s', () => {
    expect(clampTargetDuration(240)).toBe(180);
    expect(clampTargetDuration(120)).toBe(120);
    expect(clampTargetDuration(0)).toBe(1);
    expect(clampTargetDuration(-5)).toBe(1);
    expect(clampTargetDuration(62.4)).toBe(62);
    expect(clampTargetDuration(Number.NaN)).toBe(1);
  });
});
