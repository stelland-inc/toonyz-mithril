import { describe, expect, it } from 'vitest';

import { Step3RecordsError, newRequestId } from '../utils/step3RecordsApi';
import { REASONS, failureOf } from './useRc3Step3Records';

/** Stream G wave 1: how a refusal of the record routes reads on the page. */
describe('failureOf', () => {
  it.each([
    [new Step3RecordsError(409, 'not_available_yet'), 'notAvailableYet'],
    [new Step3RecordsError(409, 'stale'), 'changedSince'],
    [new Step3RecordsError(403, 'forbidden'), 'notAllowed'],
    [new Step3RecordsError(403, 'not_opted_in'), 'notAllowed'],
    [new Step3RecordsError(403, 'not_a_writer'), 'notAWriter'],
    [new Step3RecordsError(409, 'not_approver'), 'notAWriter'],
    [new Step3RecordsError(401, undefined), 'notAllowed'],
    [new Step3RecordsError(503, 'busy'), 'busy'],
    [new Step3RecordsError(409, 'not_unknown'), 'notTaken'],
    [new Step3RecordsError(422, 'operation'), 'notTaken'],
    [new Step3RecordsError(500, 'defect'), 'failed'],
    [new Step3RecordsError(404, 'step3_records_disabled'), 'failed'],
    [new Error('network'), 'failed'],
    ['x', 'failed'],
  ])('%s reads as %s', (error, expected) => {
    expect(failureOf(error)).toBe(expected);
  });

  it('a refusal keeps its status and code', () => {
    const error = new Step3RecordsError(409, 'stale');
    expect([error.status, error.code, error.message, error.name]).toEqual([409, 'stale', 'stale', 'Step3RecordsError']);
    expect(new Step3RecordsError(500, undefined).message).toBe('status 500');
  });

  it('every write says why, in plain words', () => {
    expect(REASONS.change.trim()).not.toBe('');
    expect(REASONS.approve.trim()).not.toBe('');
  });
});

describe('newRequestId', () => {
  it('is a request ID the Store takes: a word of 8 to 128 letters, digits, _ and -', () => {
    expect(newRequestId(() => '12345678-aaaa-bbbb')).toBe('page_12345678-aaaa-bbbb');
    expect(newRequestId(() => 'a/b.c d')).toBe('page_abcd');
    expect(newRequestId(() => 'x'.repeat(200))).toHaveLength(128);
    expect(newRequestId()).toMatch(/^page_[A-Za-z0-9_-]{8,123}$/);
  });
});
