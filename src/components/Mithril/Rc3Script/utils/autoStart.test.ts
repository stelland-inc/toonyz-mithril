import { describe, expect, it } from 'vitest';
import { interpolate, translate } from '@/lib/i18n';
import { rc3FramePrompt, toRc3Frame, toRc3Storyboard, toRc3VideoPlan } from '../../services/firestore/rc3Runs';
import type { Rc3Frame } from '../../services/firestore/types';
import {
  completesRc3Storyboard,
  formatRc3Cap,
  isSilentAutoStartRefusal,
  rc3AutoPlanCap,
  rc3HasCurrentPlan,
  rc3HasCurrentDirection,
  rc3HasCurrentStoryboard,
  rc3ApproveLabel,
  isWaitingAutoStartRefusal,
  rc3AutoStartErrorText,
} from './autoStart';

const shot = (shot_id: string) => ({ shot_id, start_state: `S ${shot_id}`, visual_instruction: 'V' });
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {
  status: 'ready',
  storyboardDigest: 'sd1',
  storyboard: { frames: [shot('SH1'), shot('SH2'), shot('SH3')] },
} as never);

/** A drawn frame whose image came from its current text; `approved` pins the approval to it. */
function frame(shotId: string, approved: boolean, over: Partial<Rc3Frame> = {}): Rc3Frame {
  return toRc3Frame(shotId, {
    status: 'done',
    prompt: rc3FramePrompt(shot(shotId)),
    imageKey: `k-${shotId}`,
    approval: approved
      ? ({ imageKey: `k-${shotId}`, storyboardDigest: 'sd1', approvedBy: { id: 'u', name: 'U' } } as never)
      : null,
    ...over,
  });
}

describe('completesRc3Storyboard', () => {
  it('is true for the last unapproved frame', () => {
    const frames = [frame('SH1', true), frame('SH2', true), frame('SH3', false)];
    expect(completesRc3Storyboard(storyboard, frames, 'SH3')).toBe(true);
  });

  it('is false while another frame is still unapproved', () => {
    const frames = [frame('SH1', true), frame('SH2', false), frame('SH3', false)];
    expect(completesRc3Storyboard(storyboard, frames, 'SH3')).toBe(false);
  });

  it('is false for a frame that is already approved (re-approving a complete storyboard)', () => {
    const frames = [frame('SH1', true), frame('SH2', true), frame('SH3', true)];
    expect(completesRc3Storyboard(storyboard, frames, 'SH3')).toBe(false);
  });

  it('is false when a shot has no frame doc yet', () => {
    expect(completesRc3Storyboard(storyboard, [frame('SH1', true), frame('SH3', false)], 'SH3')).toBe(false);
  });

  it('is false for a frame that is not drawn or whose text changed since the draw', () => {
    const base = [frame('SH1', true), frame('SH2', true)];
    expect(completesRc3Storyboard(storyboard, [...base, frame('SH3', false, { status: 'drawing' })], 'SH3')).toBe(false);
    expect(completesRc3Storyboard(storyboard, [...base, frame('SH3', false, { prompt: 'older text' })], 'SH3')).toBe(false);
  });

  it('is false when an earlier approval no longer matches its image', () => {
    const stale = frame('SH1', true, { imageKey: 'k-redrawn' });
    expect(completesRc3Storyboard(storyboard, [stale, frame('SH2', true), frame('SH3', false)], 'SH3')).toBe(false);
  });

  it('is false for a shot the storyboard does not name, or with no storyboard text', () => {
    expect(completesRc3Storyboard(storyboard, [frame('SH9', false)], 'SH9')).toBe(false);
    expect(completesRc3Storyboard(toRc3Storyboard('s2', 'r1', 'd1', {}), [frame('SH1', false)], 'SH1')).toBe(false);
  });
});

describe('rc3ApproveLabel', () => {
  it('never promises to start the next step: an approval only saves the decision (handoff 4.9)', () => {
    expect(rc3ApproveLabel('script')).toEqual({ key: 'rc3_script_approve' });
    expect(rc3ApproveLabel('direction')).toEqual({ key: 'rc3_direction_approve' });
  });

  it('keeps the plain label on the frame that completes the storyboard: the plan starts from Video', () => {
    expect(rc3ApproveLabel('frame', { completesStoryboard: true, lastBudgetUsd: 20 })).toEqual({
      key: 'rc3_storyboard_frame_approve',
    });
  });

  it('keeps the plain frame label for other frames and for runs without a cap', () => {
    const plain = { key: 'rc3_storyboard_frame_approve' };
    expect(rc3ApproveLabel('frame', { completesStoryboard: false, lastBudgetUsd: 20 })).toEqual(plain);
    expect(rc3ApproveLabel('frame', { completesStoryboard: true, lastBudgetUsd: null })).toEqual(plain);
    expect(rc3ApproveLabel('frame', { completesStoryboard: true })).toEqual(plain);
    expect(rc3ApproveLabel('frame', { completesStoryboard: true, lastBudgetUsd: 0 })).toEqual(plain);
    expect(rc3ApproveLabel('frame')).toEqual(plain);
  });
});

describe('cap helpers', () => {
  it('formats the cap the way the PD would type it', () => {
    expect(formatRc3Cap(20)).toBe('20');
    expect(formatRc3Cap(7.5)).toBe('7.5');
    expect(formatRc3Cap(0.125)).toBe('0.13');
  });

  it('returns a cap only when it is a positive number', () => {
    expect(rc3AutoPlanCap(12.5)).toBe(12.5);
    for (const none of [null, undefined, 0, -1, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(rc3AutoPlanCap(none)).toBeNull();
    }
  });
});

describe('isSilentAutoStartRefusal', () => {
  it('is silent only for the two duplicate codes', () => {
    expect(isSilentAutoStartRefusal('already_started')).toBe(true);
    expect(isSilentAutoStartRefusal('already_exists')).toBe(true);
    for (const code of ['script_changed', 'budget_unset', 'direction_not_approved', '', null, undefined]) {
      expect(isSilentAutoStartRefusal(code)).toBe(false);
    }
  });
});

describe('script approve label with missing sheets (#1025 S6)', () => {
  it('names the count when sheets are missing', () => {
    expect(rc3ApproveLabel('script', { missingCount: 2 })).toEqual({
      key: 'rc3_approve_needs_sheets',
      params: { count: 2 },
    });
  });

  it('keeps the #1023 label when nothing is missing or the docs are not loaded', () => {
    const plain = { key: 'rc3_script_approve' };
    expect(rc3ApproveLabel('script', { missingCount: 0 })).toEqual(plain);
    expect(rc3ApproveLabel('script')).toEqual(plain);
  });
});

describe('isWaitingAutoStartRefusal', () => {
  it('is true only for sheets_missing', () => {
    expect(isWaitingAutoStartRefusal('sheets_missing')).toBe(true);
    expect(isWaitingAutoStartRefusal('already_started')).toBe(false);
    expect(isWaitingAutoStartRefusal(null)).toBe(false);
    expect(isWaitingAutoStartRefusal(undefined)).toBe(false);
  });
});

describe('rc3HasCurrentPlan (#1026 S10)', () => {
  const plan = (status: string, extra: object = {}) =>
    toRc3VideoPlan('p1', 'r1', 'd1', 's1', { status, storyboardDigest: 'sd1', ...extra } as never);
  const pins = { SH1: 'x', SH2: 'x', SH3: 'x' };

  it('a running or ready plan that still fits blocks, even after the digest moved', () => {
    expect(rc3HasCurrentPlan([plan('ready', { storyboardDigest: 'older', framePrompts: pins })], storyboard)).toBe(true);
    expect(rc3HasCurrentPlan([plan('running', { framePrompts: pins })], storyboard)).toBe(true);
  });

  it('a failed plan, a plan for other shots, or an old plan on another digest does not', () => {
    expect(rc3HasCurrentPlan([plan('failed', { framePrompts: pins })], storyboard)).toBe(false);
    expect(rc3HasCurrentPlan([plan('ready', { framePrompts: { SH1: 'x' } })], storyboard)).toBe(false);
    expect(rc3HasCurrentPlan([plan('ready', { storyboardDigest: 'older' })], storyboard)).toBe(false);
    expect(rc3HasCurrentPlan([plan('ready')], storyboard)).toBe(true); // old plan, same digest
    expect(rc3HasCurrentPlan([], storyboard)).toBe(false);
  });
});

describe('re-approval covered by a current doc (#1027 S17)', () => {
  const run = { id: 'r1', views: { scriptDigest: 'x' } } as never;
  const pinned = (status: string, over: Record<string, unknown> = {}) =>
    ({ id: 'd1', status, shotBeats: { SH1: 'a' }, ...over }) as never;

  it('a running or ready direction that fits the script covers it; a failed one does not', () => {
    expect(rc3HasCurrentDirection([pinned('ready')], run)).toBe(true);
    expect(rc3HasCurrentDirection([pinned('running')], run)).toBe(true);
    expect(rc3HasCurrentDirection([pinned('failed')], run)).toBe(false);
    expect(rc3HasCurrentDirection([], run)).toBe(false);
  });

  it('an old direction that fits no longer covers once the script digest moved', () => {
    const old = { id: 'd0', status: 'ready', scriptDigest: 'old' } as never;
    expect(rc3HasCurrentDirection([old], run)).toBe(false);
  });

  it('a live storyboard keyed on the direction shots covers it', () => {
    const direction = { id: 'd1', direction: { shots: [{ shot_id: 'SH1' }] } } as never;
    const fits = { id: 's1', status: 'ready', shotDirections: { SH1: 't' } } as never;
    const wrong = { id: 's2', status: 'ready', shotDirections: { SH9: 't' } } as never;
    const failed = { id: 's3', status: 'failed', shotDirections: { SH1: 't' } } as never;
    expect(rc3HasCurrentStoryboard([fits], direction)).toBe(true);
    expect(rc3HasCurrentStoryboard([wrong, failed], direction)).toBe(false);
  });

  it('keeps the plain label when a doc already covers the approval', () => {
    expect(rc3ApproveLabel('script', { hasCurrentDirection: true, missingCount: 2 })).toEqual({
      key: 'rc3_script_approve',
    });
    expect(rc3ApproveLabel('direction', { hasCurrentStoryboard: true })).toEqual({
      key: 'rc3_direction_approve',
    });
    expect(rc3ApproveLabel('direction', { hasCurrentStoryboard: false })).toEqual({
      key: 'rc3_direction_approve',
    });
  });
});

describe('rc3AutoStartErrorText, E-04b character approval check', () => {
  const tr = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

  it('says in plain words that the automatic start waits for main characters to be approved', () => {
    expect(rc3AutoStartErrorText({ code: 'step3_not_ready', message: 'Direction did not start: …' }, tr, { stage: 's', step: 'x' }))
      .toBe(tr('rc3_step3_gate_auto_stopped'));
  });

  it('says the script changed while an automatic start was starting', () => {
    expect(rc3AutoStartErrorText({ code: 'step3_script_changed', message: 'x' }, tr, { stage: 's', step: 'x' }))
      .toBe(tr('rc3_step3_gate_script_changed'));
  });

  it('leaves every other code as it was', () => {
    expect(rc3AutoStartErrorText({ code: 'script_not_approved', message: 'nope' }, tr, { stage: 's', step: 'x' }))
      .toBe(interpolate(tr('rc3_auto_start_failed'), { stage: 's', code: 'nope', step: 'x' }));
  });
});
