import { describe, expect, it } from 'vitest';
import { translate } from '@/lib/i18n';
import {
  parseStep3Gate,
  step3Names,
  step3OverrideIds,
  step3ReasonOk,
  step3RefusalText,
} from './step3Gate';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'en');

describe('E-04b step3Gate helpers', () => {
  it('reads the check answer and drops what is not a script ID', () => {
    const gate = parseStep3Gate({
      status: 'STOP',
      required: [{ ids: ['C_MIRA', '../x', 7], role: 'supporting' }, { ids: [], role: 'main' }, 'junk'],
      optional: [{ ids: ['G_CROWD'], role: null }],
      failed: false,
    });
    expect(gate).toEqual({
      status: 'STOP',
      required: [{ ids: ['C_MIRA'], role: 'supporting' }],
      optional: [{ ids: ['G_CROWD'], role: null }],
      failed: false,
    });
  });

  it('is null for anything that is not an answer, and failed only when true', () => {
    expect(parseStep3Gate(undefined)).toBeNull();
    expect(parseStep3Gate('STOP')).toBeNull();
    expect(parseStep3Gate({ status: 'MAYBE' })).toBeNull();
    expect(parseStep3Gate({ status: 'STOP', failed: 'yes' })).toEqual({
      status: 'STOP', required: [], optional: [], failed: false,
    });
    expect(parseStep3Gate({ status: 'STOP', failed: true })?.failed).toBe(true);
  });

  it('names each person once, by the first of their IDs', () => {
    const names = { C_HAYUN: '하윤', C_HAYUN_CHILD: '어린 하윤', C_MIRA: '미라' } as Record<string, string>;
    const nameOf = (id: string) => names[id] ?? id;
    expect(
      step3Names(
        [{ ids: ['C_HAYUN', 'C_HAYUN_CHILD'], role: 'main' }, { ids: ['C_MIRA'], role: null }, { ids: ['C_MIRA'], role: null }],
        nameOf
      )
    ).toEqual(['하윤', '미라']);
  });

  it('names every script ID of the people it stopped on, sorted and once', () => {
    const gate = parseStep3Gate({
      status: 'STOP',
      required: [{ ids: ['C_B', 'C_B_CHILD'] }, { ids: ['C_A'] }, { ids: ['C_A'] }],
      optional: [{ ids: ['C_Z'] }],
    });
    expect(gate && step3OverrideIds(gate)).toEqual(['C_A', 'C_B', 'C_B_CHILD']);
  });

  it('accepts a reason of 10 to 1,000 characters after trimming', () => {
    expect(step3ReasonOk('  123456789  ')).toBe(false);
    expect(step3ReasonOk('1234567890')).toBe(true);
    expect(step3ReasonOk('x'.repeat(1000))).toBe(true);
    expect(step3ReasonOk('x'.repeat(1001))).toBe(false);
  });

  it('words its refusals in the page language and leaves other codes alone', () => {
    expect(step3RefusalText('step3_override_forbidden', t)).toBe(t('rc3_step3_gate_override_forbidden'));
    expect(step3RefusalText('step3_override_reason', t)).toBe(t('rc3_step3_gate_reason_invalid'));
    expect(step3RefusalText('step3_not_ready', t)).toBe(t('rc3_step3_gate_title'));
    expect(step3RefusalText('step3_script_changed', t)).toBe(t('rc3_step3_gate_script_changed'));
    expect(step3RefusalText('script_not_approved', t)).toBeNull();
    expect(step3RefusalText(undefined, t)).toBeNull();
  });

  it('has Korean and English for every line, with no programmer words', () => {
    const keys = [
      'rc3_step3_gate_title', 'rc3_step3_gate_failed_title', 'rc3_step3_gate_hint', 'rc3_step3_gate_failed_hint',
      'rc3_step3_gate_reason_placeholder', 'rc3_step3_gate_start_anyway', 'rc3_step3_gate_warning',
      'rc3_step3_gate_auto_stopped', 'rc3_step3_gate_override_forbidden', 'rc3_step3_gate_reason_invalid',
      'rc3_step3_gate_script_changed',
    ] as const;
    for (const key of keys) {
      const ko = translate(key, 'ko');
      const en = translate(key, 'en');
      expect(ko && en && ko !== en).toBeTruthy();
      for (const word of ['step3', 'override', 'gate', 'ID', 'null', 'package', 'record key', '409', 'main character', '주요 인물']) {
        // E04B-R-L7: the stop covers supporting and unknown-role characters too, so no line calls them main.
        expect(en.includes(word) || ko.includes(word)).toBe(false);
      }
    }
  });
});
