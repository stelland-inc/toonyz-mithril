import { describe, expect, it } from 'vitest';
import type { Rc3ServerConfig } from '@/lib/rc3/useRc3Config';
import { canResync, factSyncBackendQuery, factSyncOn, factSyncShown, parseFactSync } from './factSync';

/** Slice 6: what the page reads of the server's fact-sync answer. Anything unreadable is "not checked", never current. */

const item = (layer: string, id: string, status: string, kinds: string[] = [], offers: Array<[string, boolean]> = [],
  extra: Record<string, unknown> = {}) => ({
  layer, id, status, causes: kinds.map((kind) => ({ kind, subject: 'x' })),
  offers: offers.map(([action, paid]) => ({ action, paid })), ...extra,
});

const answer = (over: Record<string, unknown> = {}) => ({
  schema: 'rc4.fact_sync.v1',
  status: 'stale',
  direction: item('direction', 'direction', 'current'),
  frames: [item('frame', 'S01_SH01', 'stale', ['outfit', 'gender'], [['recompile_frame', false], ['rewrite_storyboard', true]]),
    item('frame', 'S01_SH02', 'current')],
  keyframes: [item('keyframe', 'S01_SH01', 'unknown', ['unchecked'], [['redraw_keyframe', true]])],
  clips: [item('clip', 'S01_SH01', 'stale', ['voice'], [['revoice_clip', true]])],
  cuts: [item('cut', 'job1', 'stale', ['upstream'], [['recut', false]], { finalVideo: true, shots: ['S01_SH01', 7] })],
  ...over,
});

describe('factSyncOn', () => {
  it('is on only when the server says so', () => {
    expect(factSyncOn(null)).toBe(false);
    expect(factSyncOn(undefined)).toBe(false);
    expect(factSyncOn({ factSync: false } as Rc3ServerConfig)).toBe(false);
    expect(factSyncOn({ factSync: 'yes' } as unknown as Rc3ServerConfig)).toBe(false);
    expect(factSyncOn({ factSync: true } as Rc3ServerConfig)).toBe(true);
  });
});

describe('factSyncBackendQuery', () => {
  const q = (s: string) => factSyncBackendQuery(new URLSearchParams(s));
  it('passes the project, run, direction, storyboard and an optional plan, nothing else', () => {
    expect(q('projectId=p1&runId=r1&directionId=d1&storyboardId=s1&by=u9')).toBe(
      'project_id=p1&run_id=r1&direction_id=d1&storyboard_id=s1');
    expect(q('projectId=p1&runId=r1&directionId=d1&storyboardId=s1&planId=j1')).toBe(
      'project_id=p1&run_id=r1&direction_id=d1&storyboard_id=s1&plan_id=j1');
  });
  it('refuses a missing or unsafe id', () => {
    for (const bad of [
      'runId=r1&directionId=d1&storyboardId=s1',
      'projectId=p1&directionId=d1&storyboardId=s1',
      'projectId=p1&runId=r1&storyboardId=s1',
      'projectId=p1&runId=r1&directionId=d1',
      'projectId=p1&runId=r%2F1&directionId=d1&storyboardId=s1',
      'projectId=p1&runId=r1&directionId=..&storyboardId=s1',
      'projectId=p1&runId=r1&directionId=d1&storyboardId=s1&planId=',
      'projectId=p1&runId=r1&directionId=d1&storyboardId=s1&planId=a/b',
      `projectId=${'p'.repeat(129)}&runId=r1&directionId=d1&storyboardId=s1`,
    ]) expect(q(bad)).toBeNull();
  });
});

describe('parseFactSync', () => {
  it('reads every layer in the order a story is made, each reason once', () => {
    const report = parseFactSync(answer());
    expect(report.status).toBe('stale');
    expect(report.items.map((i) => `${i.layer}:${i.id}:${i.status}`)).toEqual([
      'direction:direction:current', 'frame:S01_SH01:stale', 'frame:S01_SH02:current', 'keyframe:S01_SH01:unknown',
      'clip:S01_SH01:stale', 'cut:job1:stale',
    ]);
    // In the server's own order of reasons, not the order received.
    expect(report.items[1].kinds).toEqual(['gender', 'outfit']);
    expect(report.items[5]).toMatchObject({ finalVideo: true, shots: ['S01_SH01'] });
    expect([report.stale, report.unknown]).toEqual([3, 1]);
  });

  it('never shows a paid fix as free, and drops a fix it does not know', () => {
    const report = parseFactSync(answer({
      frames: [item('frame', 'S1', 'stale', ['look'], [['rewrite_storyboard', false], ['redraw_clip', false],
        ['launch_rockets', false], ['recompile_frame', false], ['recompile_frame', true]])],
    }));
    expect(report.items[1].offers).toEqual([
      { action: 'rewrite_storyboard', paid: true }, { action: 'redraw_clip', paid: true },
      { action: 'recompile_frame', paid: false },
    ]);
  });

  it('a reason it does not know is "another approved detail"; an unknown item without one is "not checked"', () => {
    const report = parseFactSync(answer({ frames: [item('frame', 'S1', 'stale', ['tattoo']), item('frame', 'S2', 'weird')] }));
    expect(report.items[1].kinds).toEqual(['other']);
    expect(report.items[2]).toMatchObject({ status: 'unknown', kinds: ['unchecked'] });
  });

  it('names why a shot could not be judged, each in its own words (review N-4)', () => {
    const why = (subject: unknown, kind = 'unchecked') =>
      ({ layer: 'keyframe', id: 'S1', status: 'unknown', causes: [{ kind, subject }], offers: [] });
    const kinds = (...entries: unknown[]) => parseFactSync({ keyframes: entries }).items.map((i) => i.kinds);
    expect(kinds(why('reads'), why('direction_not_owner_approved'), why('no_scene_graph'), why('no_step3_package'),
      why('S1'), why(undefined), why('constructor'), why('toString'))).toEqual([
      ['not_read'], ['direction_not_approved'], ['no_staging'], ['records_not_ready'], ['unchecked'], ['unchecked'],
      ['unchecked'], ['unchecked'],
    ]);
    // Only an "unchecked" reason's subject says why; the page's own reasons are never taken from the server as kinds.
    expect(kinds(why('reads', 'picture'), why('x', 'not_read'), why('x', 'direction_not_approved'))).toEqual([
      ['picture'], ['other'], ['other'],
    ]);
    // Several, in the page's order, each once.
    expect(kinds({ ...why('reads'), causes: [{ kind: 'unchecked', subject: 'contract' },
      { kind: 'unchecked', subject: 'reads' }, { kind: 'unchecked', subject: 'direction_not_owner_approved' },
      { kind: 'unchecked', subject: 'reads' }] })).toEqual([['direction_not_approved', 'not_read', 'unchecked']]);
  });

  it('anything unreadable is not checked, never up to date', () => {
    for (const value of [null, undefined, 'x', [], {}, { status: 'current' }]) {
      expect(parseFactSync(value).status).toBe('unknown');
    }
    // A server "current" with an item out of date is out of date.
    expect(parseFactSync(answer({ status: 'current' })).status).toBe('stale');
    // A server "stale" with nothing out of date stays stale.
    expect(parseFactSync({ status: 'stale', direction: item('direction', 'direction', 'current') }).status).toBe('stale');
    expect(parseFactSync({ status: 'current', direction: item('direction', 'direction', 'current') }).status).toBe('current');
    // Malformed entries are skipped.
    expect(parseFactSync({ frames: [null, 3, { id: '' }, { status: 'stale' }] }).items).toEqual([]);
  });

  it('an up-to-date item carries no fix', () => {
    const report = parseFactSync(answer({ frames: [item('frame', 'S1', 'current', [], [['recompile_frame', false]])] }));
    expect(report.items[1].offers).toEqual([]);
  });
});

describe('factSyncShown and canResync', () => {
  it('lists only the asked layers, out of date first, never the up-to-date ones', () => {
    const report = parseFactSync(answer());
    expect(factSyncShown(report, ['direction', 'frame', 'keyframe']).map((i) => `${i.layer}:${i.id}`)).toEqual([
      'frame:S01_SH01', 'keyframe:S01_SH01']);
    expect(factSyncShown(report, ['clip', 'cut']).map((i) => i.layer)).toEqual(['clip', 'cut']);
    expect(factSyncShown(null, ['frame'])).toEqual([]);
  });

  it('only an out-of-date frame with the free check offered can be checked again here', () => {
    const report = parseFactSync(answer());
    expect(report.items.filter(canResync).map((i) => `${i.layer}:${i.id}`)).toEqual(['frame:S01_SH01']);
    const noFree = parseFactSync(answer({ frames: [item('frame', 'S1', 'stale', ['look'], [['rewrite_storyboard', true]])] }));
    expect(noFree.items.filter(canResync)).toEqual([]);
  });
});
