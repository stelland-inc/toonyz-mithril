import { describe, expect, it } from 'vitest';
import { translate } from '@/lib/i18n';
import { parseStep3DirectionMark, parseStep3PackageMark, step3NamesOfIds } from './step3Gate';

const REASON = 'The owner checked these looks by hand.';

describe('E-04c step3 mark helpers', () => {
  it('reads an overridden stop from the direction copy, keeping only script IDs and the trimmed reason', () => {
    expect(
      parseStep3DirectionMark({
        status: 'STOP',
        auto: false,
        override: { at: { seconds: 1 }, reason: `  ${REASON}\n`, ids: ['C_MIRA', '../x', 7, 'C_MIRA', 'C_HAYUN'] },
      })
    ).toEqual({ ids: ['C_MIRA', 'C_HAYUN'], reason: REASON });
  });

  it('marks nothing for a start that overrode nothing, or for anything that is not a copy', () => {
    for (const value of [
      null,
      undefined,
      'STOP',
      { status: 'READY', override: null },
      { status: 'WARN', override: null },
      { status: 'STOP', override: null },
      { status: 'READY', override: { reason: REASON, ids: ['C_MIRA'] } },
      { status: 'STOP', override: { reason: '   ', ids: ['C_MIRA'] } },
      { status: 'STOP', override: { reason: 7, ids: ['C_MIRA'] } },
      { status: 'STOP', override: 'yes' },
    ]) {
      expect(parseStep3DirectionMark(value)).toBeNull();
    }
    expect(parseStep3DirectionMark({ status: 'STOP', override: { reason: REASON } })).toEqual({ ids: [], reason: REASON });
  });

  it('reads a changed comparison from the storyboard record', () => {
    expect(
      parseStep3PackageMark({ refused: null, directionPackage: { status: 'changed', changed: ['chr_1'], ids: ['C_HAYUN', 'x y', 'C_HAYUN'] } })
    ).toEqual({ kind: 'changed', ids: ['C_HAYUN'] });
    expect(parseStep3PackageMark({ directionPackage: { status: 'changed' } })).toEqual({ kind: 'changed', ids: [] });
  });

  it('reads a fault as "could not check" (E04C-R-L1)', () => {
    for (const reason of ['NOT_BUILT', 'READ_FAILED', 'UNREADABLE', 'MISSING', 'OTHER_PACKAGE']) {
      expect(parseStep3PackageMark({ refused: null, directionPackage: { status: 'unknown', reason, ids: [] } })).toEqual({ kind: 'unchecked' });
    }
    for (const refused of ['read_failed', 'source_unavailable', 'PERSON_UNKNOWN', 'SCRIPT', 'PARAGRAPHS']) {
      expect(parseStep3PackageMark({ refused, directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } })).toEqual({ kind: 'unchecked' });
    }
  });

  it('shows nothing for a current comparison, an expected unknown, or anything that is not a record', () => {
    for (const value of [
      null,
      {},
      { directionPackage: null },
      { directionPackage: 'changed' },
      { directionPackage: { status: 'current', ids: ['C_HAYUN'] } },
      { directionPackage: { status: 'unknown', reason: 'NOT_PLANNED' } },
      { directionPackage: { status: 'unknown', reason: 'TOO_LARGE' } },
      { directionPackage: { status: 'unknown', reason: 'INPUTS_CHANGED' } },
      { directionPackage: { status: 'unknown' } },
      { directionPackage: { status: 'unknown', reason: 7 } },
      { directionPackage: { status: 'weird', reason: 'READ_FAILED' } },
      { refused: 'OFF', directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } },
      { refused: 'NOT_OPTED_IN', directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } },
      { refused: 'PERSON_REFUSED', directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } },
      { refused: null, directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } },
    ]) {
      expect(parseStep3PackageMark(value)).toBeNull();
    }
  });

  it('names each person once in the story words', () => {
    const names: Record<string, string> = { C_HAYUN: 'Hayun', C_HAYUN_CHILD: 'Hayun', C_MIRA: 'Mira' };
    expect(step3NamesOfIds(['C_HAYUN', 'C_HAYUN_CHILD', 'C_MIRA'], (id) => names[id] ?? id)).toEqual(['Hayun', 'Mira']);
    expect(step3NamesOfIds([], (id) => id)).toEqual([]);
  });

  it('has Korean and English for every mark line, with no programmer words', () => {
    const keys = [
      'rc3_step3_mark_unapproved_title',
      'rc3_step3_mark_unapproved_names',
      'rc3_step3_mark_unapproved_reason',
      'rc3_step3_mark_changed_title',
      'rc3_step3_mark_changed_hint',
      'rc3_step3_mark_changed_names',
      'rc3_step3_mark_unchecked',
    ] as const;
    for (const key of keys) {
      const ko = translate(key, 'ko');
      const en = translate(key, 'en');
      expect(ko && en && ko !== en).toBeTruthy();
      for (const word of ['step3', 'override', 'gate', 'ID', 'null', 'package', 'record', 'digest', 'version', 'status', 'unknown']) {
        expect(en.includes(word) || ko.includes(word)).toBe(false);
      }
    }
  });
});
