import { describe, expect, it } from 'vitest';
import type { Rc3ServerConfig } from '@/lib/rc3/useRc3Config';
import {
  anyEffect,
  NO_EFFECTS,
  parseStep3Impact,
  personImpact,
  step3EffectsOf,
  step3ImpactBackendQuery,
  type Step3Impact,
} from './step3Impact';

/** CC-14: what the Step 3 page may say of later steps, from the server's switches and CC-3's verdict. */

const BASE = { qualityProfile: 'rc3.v4', reviewOverride: false, workflowContract: true, exportContract: false, providerReadiness: false };
const config = (over: Partial<Rc3ServerConfig>): Rc3ServerConfig => ({ ...BASE, ...over });

describe('step3EffectsOf', () => {
  it('says nothing without a config or without the records page, whatever else is on', () => {
    expect(step3EffectsOf(null)).toEqual(NO_EFFECTS);
    expect(step3EffectsOf(undefined)).toEqual(NO_EFFECTS);
    const everything = { picturePins: true, approvedCrops: true, step3Effects: { staleness: true, voices: true } };
    expect(step3EffectsOf(config({ ...everything, step3Records: false }))).toEqual(NO_EFFECTS);
    expect(step3EffectsOf(config(everything))).toEqual(NO_EFFECTS);
  });

  it('with the records page and every switch off, nothing (the page as before)', () => {
    const off = step3EffectsOf(config({ step3Records: true }));
    expect(off).toEqual(NO_EFFECTS);
    expect(anyEffect(off)).toBe(false);
  });

  it('says each switch the server says runs, and only those', () => {
    const fx = step3EffectsOf(
      config({ step3Records: true, step3Effects: { staleness: true, voices: true, videoPlanLook: true, labels: true, castIntegrity: true } })
    );
    expect(fx).toEqual({ ...NO_EFFECTS, staleness: true, voices: true, videoPlanLook: true, labels: true, castIntegrity: true });
    for (const name of ['staleness', 'voices', 'videoPlanLook', 'labels', 'castIntegrity'] as const) {
      const one = step3EffectsOf(config({ step3Records: true, step3Effects: { [name]: true } }));
      expect(one).toEqual({ ...NO_EFFECTS, [name]: true });
      expect(anyEffect(one)).toBe(true);
    }
  });

  it('a value that is not true is not on', () => {
    const odd = { staleness: 'yes', voices: 1 } as unknown as Rc3ServerConfig['step3Effects'];
    expect(step3EffectsOf(config({ step3Records: true, step3Effects: odd }))).toEqual(NO_EFFECTS);
  });

  it('crops are said only with the pins', () => {
    expect(step3EffectsOf(config({ step3Records: true, picturePins: true }))).toEqual({ ...NO_EFFECTS, pins: true });
    expect(step3EffectsOf(config({ step3Records: true, approvedCrops: true }))).toEqual(NO_EFFECTS);
    expect(step3EffectsOf(config({ step3Records: true, picturePins: true, approvedCrops: true }))).toEqual({
      ...NO_EFFECTS, pins: true, crops: true,
    });
  });
});

describe('step3ImpactBackendQuery', () => {
  it('passes the project, the run and the direction, nothing else', () => {
    const params = new URLSearchParams({ projectId: 'p1', runId: 'r_1', directionId: 'd-1', by: 'u9' });
    expect(step3ImpactBackendQuery(params)).toBe('project_id=p1&run_id=r_1&direction_id=d-1');
  });

  it.each([
    [{ runId: 'r', directionId: 'd' }],
    [{ projectId: 'p', directionId: 'd' }],
    [{ projectId: 'p', runId: 'r' }],
    [{ projectId: 'p', runId: 'r/1', directionId: 'd' }],
    [{ projectId: 'p', runId: 'r', directionId: '..' }],
    [{ projectId: 'p'.repeat(129), runId: 'r', directionId: 'd' }],
    [{ projectId: 'p', runId: 'r'.repeat(129), directionId: 'd' }],
  ])('refuses %j', (query) => {
    expect(step3ImpactBackendQuery(new URLSearchParams(query))).toBeNull();
  });

  it('takes IDs at their longest', () => {
    expect(step3ImpactBackendQuery(new URLSearchParams({ projectId: 'p'.repeat(128), runId: 'r'.repeat(128), directionId: 'd' }))).not.toBeNull();
  });
});

describe('parseStep3Impact', () => {
  it('reads the server answer', () => {
    expect(parseStep3Impact({ status: 'changed', changed: ['chr_a', 3], used: { chr_a: 2, chr_b: 1 } })).toEqual({
      status: 'changed', changed: ['chr_a'], used: { chr_a: 2, chr_b: 1 },
    });
  });

  it('anything unreadable is not known, never up to date', () => {
    for (const value of [null, undefined, 'x', {}, { status: 'fresh' }, { status: 'CURRENT' }]) {
      expect(parseStep3Impact(value).status).toBe('unknown');
    }
  });

  it('names records only for changed, and keeps only whole positive versions', () => {
    expect(parseStep3Impact({ status: 'current', changed: ['chr_a'] }).changed).toEqual([]);
    expect(parseStep3Impact({ status: 'changed', changed: 'chr_a' }).changed).toEqual([]);
    expect(parseStep3Impact({ status: 'current', used: { a: 1, b: 0, c: 1.5, d: '2', e: -1 } }).used).toEqual({ a: 1 });
    expect(parseStep3Impact({ status: 'current', used: [1] }).used).toEqual({});
  });
});

describe('personImpact', () => {
  const impact = (over: Partial<Step3Impact>): Step3Impact => ({ status: 'current', changed: [], used: {}, ...over });

  it('nothing without an answer', () => {
    expect(personImpact(null, 'chr_a', true)).toEqual({ kind: 'none' });
  });

  it('a person approved again since the direction is changed, whether or not an approval waits', () => {
    const said = impact({ status: 'changed', changed: ['chr_a'], used: { chr_a: 1 } });
    expect(personImpact(said, 'chr_a', false)).toEqual({ kind: 'changed' });
    expect(personImpact(said, 'chr_a', true)).toEqual({ kind: 'changed' });
  });

  it('a person the direction used: an approval waiting may change it; otherwise it is said as used', () => {
    const said = impact({ used: { chr_a: 3 } });
    expect(personImpact(said, 'chr_a', true)).toEqual({ kind: 'wouldChange', version: 3 });
    expect(personImpact(said, 'chr_a', false)).toEqual({ kind: 'used', version: 3 });
  });

  it('another person of a changed direction is said by their own standing', () => {
    const said = impact({ status: 'changed', changed: ['chr_b'], used: { chr_a: 2, chr_b: 1 } });
    expect(personImpact(said, 'chr_a', false)).toEqual({ kind: 'used', version: 2 });
  });

  it('a person the direction did not use, or a verdict not known, says nothing', () => {
    expect(personImpact(impact({ used: { chr_b: 1 } }), 'chr_a', true)).toEqual({ kind: 'none' });
    expect(personImpact(impact({ status: 'unknown', used: { chr_a: 1 } }), 'chr_a', true)).toEqual({ kind: 'none' });
  });

  it('a name in `changed` counts only with the verdict "changed"', () => {
    const said = impact({ status: 'current', changed: ['chr_a'], used: { chr_a: 1 } });
    expect(personImpact(said, 'chr_a', false)).toEqual({ kind: 'used', version: 1 });
  });
});
