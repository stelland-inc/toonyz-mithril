import { describe, expect, it } from 'vitest';
import { formatUsd, makeAgainEstimate, planClipsEstimate, revoiceEstimate, suggestedLimit, sumEstimates } from './clipCost';

const rates = { usdPerSec: 0.1, dialogueRenders: 3, ttsUsdPerChar: 0.001, sttUsdPerHour: 0.36 };

describe('clip cost estimates (owner decision R3)', () => {
  it('Make again: one render, or every render a lip-synced line may take', () => {
    expect(makeAgainEstimate(rates, 8, false)).toEqual({ low: 0.8, high: 0.8, renders: 1 });
    const speaking = makeAgainEstimate(rates, 5, true);
    expect(speaking?.renders).toBe(3);
    expect(speaking?.low).toBeCloseTo(0.5);
    expect(speaking?.high).toBeCloseTo(1.5);
    expect(makeAgainEstimate({ ...rates, dialogueRenders: 1 }, 5, true)?.renders).toBe(1);
  });

  it('Make again: nothing to say without rates or a length', () => {
    expect(makeAgainEstimate(null, 5, true)).toBeNull();
    expect(makeAgainEstimate(rates, 0, true)).toBeNull();
    expect(makeAgainEstimate({ ...rates, usdPerSec: 0 }, 5, true)).toBeNull();
  });

  it('Re-voice: a new take of the line and two speech checks, no render', () => {
    // 10 characters at $0.001, plus 2 x 5 s at $0.36 an hour.
    expect(revoiceEstimate(rates, 5, '0123456789')).toBeCloseTo(0.01 + 0.001);
    // No recorded line: 15 characters a second are assumed.
    expect(revoiceEstimate(rates, 2, null)).toBeCloseTo(0.03 + 0.0004);
    expect(revoiceEstimate(null, 5, 'x')).toBeNull();
    expect(revoiceEstimate(rates, 0, 'x')).toBeNull();
  });

  it('formats dollars, with anything under a cent shown as such', () => {
    expect(formatUsd(1.5)).toBe('$1.50');
    expect(formatUsd(0.004)).toBe('<$0.01');
  });
});

describe('planClipsEstimate', () => {
  const rates = { usdPerSec: 0.12, dialogueRenders: 3, ttsUsdPerChar: 0.0003, sttUsdPerHour: 0.4 };
  it("adds each plan job's length at the server's rate", () => {
    expect(planClipsEstimate(rates, [{ request_duration_sec: 5 }, { request_duration_sec: 10 }])).toBeCloseTo(1.8);
  });
  it('says nothing without a rate, without jobs, or with no length', () => {
    expect(planClipsEstimate(undefined, [{ request_duration_sec: 5 }])).toBeNull();
    expect(planClipsEstimate(rates, [])).toBeNull();
    expect(planClipsEstimate(rates, [{ request_duration_sec: 0 }])).toBeNull();
  });
});

describe('sumEstimates and suggestedLimit', () => {
  it('adds the estimates, and says nothing when one is unknown', () => {
    const a = { low: 1, high: 1, renders: 1 };
    expect(sumEstimates([a, { low: 0.5, high: 1.5, renders: 3 }])).toEqual({ low: 1.5, high: 2.5, renders: 4 });
    expect(sumEstimates([a, null])).toBeNull();
    expect(sumEstimates([])).toBeNull();
  });
  it('offers a limit above the need, in half dollars', () => {
    expect(suggestedLimit(18.89)).toBe(19);
    expect(suggestedLimit(1.4)).toBe(1.5);
    expect(suggestedLimit(2)).toBe(2.5); // clips stop when the limit is reached, so never the need itself
  });
});
