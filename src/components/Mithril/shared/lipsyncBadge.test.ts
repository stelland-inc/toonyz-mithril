import { describe, expect, it } from 'vitest';
import { lipsyncBadgeData, trailerLipsyncBadge } from './lipsyncBadge';

describe('lipsyncBadgeData (#1009 R11)', () => {
  it('is null without a status', () => {
    expect(lipsyncBadgeData(undefined, null, [])).toBeNull();
    expect(lipsyncBadgeData(null, 'x', undefined)).toBeNull();
  });

  it('counts failed renders plus the passing one when applied, and hides the reason', () => {
    expect(lipsyncBadgeData('applied', 'ignored', [1, 2])).toEqual({ status: 'applied', reason: null, renders: 3 });
    expect(lipsyncBadgeData('applied', null, undefined)).toEqual({ status: 'applied', reason: null, renders: 1 });
  });

  it('keeps the reason and at least one render when not applied', () => {
    expect(lipsyncBadgeData('skipped', 'multi_speaker', [])).toEqual({ status: 'skipped', reason: 'multi_speaker', renders: 1 });
    expect(lipsyncBadgeData('fallback', 'wrong_line', [1, 2, 3])).toEqual({ status: 'fallback', reason: 'wrong_line', renders: 3 });
  });
});

describe('trailerLipsyncBadge', () => {
  it('is null for a clip with no stored result', () => {
    expect(trailerLipsyncBadge(undefined)).toBeNull();
    expect(trailerLipsyncBadge(null)).toBeNull();
  });

  it('reads the stored shape', () => {
    expect(
      trailerLipsyncBadge({ status: 'fallback', reason: 'budget', attempts: [{ attempt: 1, reason: 'sync_over_80ms' }] })
    ).toEqual({ status: 'fallback', reason: 'budget', renders: 1 });
  });
});

describe('voiced, not lip-synced (#1030 D7)', () => {
  it('reads multi_speaker / unknown_speaker / old_clip fallbacks as voiced on a #1030 clip', () => {
    for (const reason of ['multi_speaker', 'unknown_speaker', 'old_clip']) {
      expect(lipsyncBadgeData('fallback', reason, [], null, null, null, null, null, true)?.voiced).toBe(true);
    }
  });

  it('keeps any other clip on the lip-sync failed badge', () => {
    for (const reason of ['multi_speaker', 'unknown_speaker', 'old_clip']) {
      expect(lipsyncBadgeData('fallback', reason, [])?.voiced).toBeUndefined();
      expect(lipsyncBadgeData('fallback', reason, [], null, null, null, null, null, false)?.voiced).toBeUndefined();
    }
  });

  it('a real lip-sync failure is not voiced', () => {
    expect(lipsyncBadgeData('fallback', 'wrong_line', [1])?.voiced).toBeUndefined();
    expect(lipsyncBadgeData('skipped', 'multi_speaker', [], null, null, null, null, null, true)?.voiced).toBeUndefined();
  });

  it('shows the speed-up only above 1 and never on a lip-synced clip', () => {
    expect(lipsyncBadgeData('fallback', 'multi_speaker', [], null, 1.08)?.speedup).toBe(1.08);
    expect(lipsyncBadgeData('fallback', 'multi_speaker', [], null, 1)?.speedup).toBeUndefined();
    expect(lipsyncBadgeData('fallback', 'cer', [], null, null)?.speedup).toBeUndefined();
    expect(lipsyncBadgeData('applied', null, [], null, 1.1)?.speedup).toBeUndefined();
  });
});

describe('audio source (#1041 R10)', () => {
  it('marks an applied clip on Seedance audio as native', () => {
    expect(lipsyncBadgeData('applied', null, [], null, null, 'native')?.native).toBe(true);
  });

  it('does not mark a warp, mux or old clip as native', () => {
    expect(lipsyncBadgeData('applied', null, [], null, null, 'warp')?.native).toBeUndefined();
    expect(lipsyncBadgeData('fallback', 'wrong_line', [], null, null, 'mux')?.native).toBeUndefined();
    expect(lipsyncBadgeData('applied', null, [])?.native).toBeUndefined();
  });

  it('shows no sound effects for a no-dialogue clip silenced for invented speech', () => {
    expect(lipsyncBadgeData(undefined, null, [], null, null, 'silent', 'invented_speech')).toEqual({
      status: 'skipped',
      reason: null,
      renders: 1,
      noEffects: true,
    });
  });

  it('shows nothing for a silent clip without that reason, or a native clip with no dialogue', () => {
    expect(lipsyncBadgeData(undefined, null, [], null, null, 'silent', 'refused')).toBeNull();
    expect(lipsyncBadgeData(undefined, null, [], null, null, 'native')).toBeNull();
  });
});
