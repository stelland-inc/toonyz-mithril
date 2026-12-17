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
  readSavedBrief,
  STORY_SETUP_DURATION_OPTIONS,
  submitRefusalKey,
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

  // Round 2: a project saved before the 180 s cap (240 s) must not send a length the server refuses.
  it('reads an old saved 240 s as 180 s, from Story setup and from the applied brief', () => {
    expect(durationSecondsFromSetting('240s')).toBe(180);
    expect(durationSecondsFromSetting('240')).toBe(180);
    const { form } = briefFormFromSetup(DEFAULT_BRIEF_FORM, { targetDuration: '240s' });
    expect(form.targetDurationSec).toBe(180);
    expect(applySetupToForm(DEFAULT_BRIEF_FORM, { targetDuration: '240s' }, { length: false, conditions: true })
      .targetDurationSec).toBe(180);
    expect(readSavedBrief({ targetDurationSec: 240 })?.targetDurationSec).toBe(180);
    expect(readSavedBrief({ targetDurationSec: 59.6 })?.targetDurationSec).toBe(60);
    expect(readSavedBrief({ targetDurationSec: 0 })).toBeNull();
  });

  it('keeps a typed length between 1 s and 180 s', () => {
    expect(clampTargetDuration(240)).toBe(180);
    expect(clampTargetDuration(120)).toBe(120);
    expect(clampTargetDuration(0)).toBe(1);
    expect(clampTargetDuration(-5)).toBe(1);
    expect(clampTargetDuration(62.4)).toBe(62);
    expect(clampTargetDuration(Number.NaN)).toBe(1);
  });

  it('words the server refusing a length beyond 180 s in Korean and English, with no programmer terms', () => {
    expect(submitRefusalKey('target_duration_out_of_range')).toBe('rc3_script_refused_length');
    expect(submitRefusalKey('source_preparing')).toBe('rc3_script_refused_preparing');
    expect(submitRefusalKey('something_else')).toBeNull();
    expect(submitRefusalKey(undefined)).toBeNull();
    const row = TRANSLATIONS.rc3_script_refused_length as { ko: string; en: string };
    expect(row.ko).toContain('180초');
    expect(row.en).toContain('180 seconds');
    expect(`${row.ko} ${row.en}`).not.toMatch(/target_duration|out_of_range|400|brief/);
  });
});
