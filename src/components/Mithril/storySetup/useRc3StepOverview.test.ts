// @vitest-environment jsdom
/**
 * The shell-level reader of the RC3 step states: one set of subscriptions, following the step picks, and no state
 * while anything loads. Firestore is mocked; nothing is read or written.
 */
import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const upstream = vi.hoisted(() => ({ value: null as unknown, calls: [] as unknown[][] }));
vi.mock('../Rc3Script/hooks/useRc3Upstream', () => ({
  useRc3Upstream: (...args: unknown[]) => {
    upstream.calls.push(args);
    return upstream.value;
  },
}));
const finals = vi.hoisted(() => ({ loading: false, state: 'not_approved' as string, changes: [] as unknown }));
vi.mock('../Rc3Script/hooks/useRc3FinalApproval', () => ({
  useRc3FinalApproval: () => ({
    heads: [],
    visible: [],
    loading: finals.loading,
    ofPart: () => ({ head: null, approval: null, state: finals.state, changes: finals.changes, chain: null }),
  }),
}));
const subs = vi.hoisted(() => ({
  plans: vi.fn(),
  clips: vi.fn(),
  cuts: vi.fn(),
}));
vi.mock('../services/firestore/rc3Runs', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/firestore/rc3Runs')>()),
  subscribeToRc3VideoPlans: (...args: unknown[]) => subs.plans(...args),
  subscribeToRc3Clips: (...args: unknown[]) => subs.clips(...args),
  subscribeToRc3Cuts: (...args: unknown[]) => subs.cuts(...args),
}));

import { toRc3Clip, toRc3Cut, toRc3Direction, toRc3Run, toRc3Storyboard, toRc3VideoPlan } from '../services/firestore/rc3Runs';
import { EMPTY_RC3_SELECTION } from '../hooks/useRc3Selection';
import { useRc3StepOverview } from './useRc3StepOverview';

const story = { digests: ['d1'], revision: 'rev', appliedAt: 1, loaded: true };
const run = toRc3Run('r1', {
  status: 'ready',
  source: { partIndex: 0, textDigest: 'd1', paragraphCount: null, sourceRevision: 'rev' } as never,
  views: { scriptDigest: 's1' } as never,
  approval: { scriptDigest: 's1' } as never,
  script: { scenes: [] },
});
const direction = toRc3Direction('d1', 'r1', { status: 'ready' });
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', { status: 'ready', storyboardDigest: 'sb', storyboard: { frames: [{ shot_id: 'SH1' }] } as never });
const plan = toRc3VideoPlan('pl1', 'r1', 'd1', 's1', {
  status: 'ready',
  storyboardDigest: 'sb',
  plan: { jobs: [{ job_id: 'j1', shot_ids: ['SH1'] }] } as never,
});

const fullUpstream = () => ({
  runs: [run],
  run,
  runTags: {},
  directions: [direction],
  direction,
  storyboards: [storyboard],
  storyboard,
  directionSeq: {},
  storyboardSeq: {},
  assetSources: {},
  unavailableDirections: [],
  frames: [],
  directionsLoaded: true,
  allRuns: [run],
  runsLoaded: true,
  sheetDocs: { props: [], backgrounds: [], loaded: true },
  allDirections: [direction],
  allStoryboards: [storyboard],
  framesById: { s1: [] },
  storyboardsLoaded: true,
  sceneTexts: undefined,
});

const render = (enabled = true, selection = EMPTY_RC3_SELECTION) =>
  renderHook(() => useRc3StepOverview({ projectId: 'p1', enabled, selection, story, setupBlock: null }));

beforeEach(() => {
  upstream.calls = [];
  upstream.value = fullUpstream();
  finals.loading = false;
  finals.state = 'not_approved';
  finals.changes = [];
  subs.plans.mockReset().mockImplementation((_p, _r, _d, _s, onRead: (plans: unknown[]) => void) => {
    onRead([plan]);
    return () => undefined;
  });
  subs.clips.mockReset().mockImplementation((_p, _r, _d, _s, _pl, onRead: (clips: unknown[]) => void) => {
    onRead([toRc3Clip('SH1', { status: 'done', videoUrl: 'https://v/1.mp4' })]);
    return () => undefined;
  });
  subs.cuts.mockReset().mockImplementation((_p, _r, _d, _s, _pl, onRead: (cuts: unknown[]) => void) => {
    onRead([toRc3Cut('c1', { status: 'completed', videoKey: 'k1' })]);
    return () => undefined;
  });
});
afterEach(cleanup);

describe('useRc3StepOverview', () => {
  it('reads nothing and gives no overview for the old workflow', () => {
    const { result } = render(false);
    expect(result.current).toBeNull();
    expect(upstream.calls[0][1]).toBe(false);
    expect(subs.plans).not.toHaveBeenCalled();
  });

  it('reads the step pickers at depth 3 with the step picks, then the plan, clips and exports of the plan in use', () => {
    const selection = { ...EMPTY_RC3_SELECTION, runId: 'r1', planId: 'pl1' };
    const { result } = render(true, selection);
    expect(upstream.calls[0]).toEqual(['p1', true, 3, selection, story, false]);
    expect(subs.plans).toHaveBeenCalledTimes(1);
    expect(subs.clips.mock.calls[0].slice(0, 5)).toEqual(['p1', 'r1', 'd1', 's1', 'pl1']);
    expect(subs.cuts).toHaveBeenCalledTimes(1);

    const overview = result.current!;
    expect(overview.status.script?.state).toBe('complete');
    expect(overview.status.sheets?.state).toBe('ready');
    expect(overview.status.direction?.state).toBe('complete');
    expect(overview.status.storyboard?.state).toBe('complete');
    // The one clip is made, but its frame is not approved now: it needs making again, so Video is not complete.
    expect(overview.status.video?.state).toBe('out_of_date');
    expect(overview.prerequisite.finalCut).toEqual({ kind: 'met' });
    expect(overview.status.finalCut).toEqual({ state: 'in_progress', reason: 'rc3_status_final_approve' });
    expect(overview.episodeComplete).toBe(false);
  });

  it('is complete only once the part is approved as final and checked', () => {
    finals.state = 'approved';
    finals.changes = null; // still being compared with what it was made from
    expect(render().result.current!.status.finalCut).toBeNull();
    cleanup();
    finals.changes = [];
    const { result } = render();
    expect(result.current!.status.finalCut?.state).toBe('complete');
    expect(result.current!.episodeComplete).toBe(true);
  });

  it('shows no state for a step whose data is still loading', () => {
    upstream.value = { ...fullUpstream(), runsLoaded: false, directionsLoaded: false };
    const { result } = render();
    expect(result.current!.status.script).toBeNull();
    expect(result.current!.status.direction).toBeNull();
    expect(result.current!.prerequisite.direction).toEqual({ kind: 'unknown' });
  });

  it('does not read plans before a storyboard is approved, and locks Video with the reason', () => {
    upstream.value = { ...fullUpstream(), storyboard: null, storyboards: [] };
    const { result } = render();
    expect(subs.plans).not.toHaveBeenCalled();
    expect(result.current!.prerequisite.video).toEqual({ kind: 'missing', reason: 'rc3_prereq_storyboard' });
    expect(result.current!.status.video).toEqual({ state: 'not_started', reason: 'rc3_prereq_storyboard' });
  });
});
