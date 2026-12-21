import { describe, expect, it } from 'vitest';
import { rc3FramePrompt, toRc3Clip, toRc3Cut, toRc3Direction, toRc3Frame, toRc3Run, toRc3Storyboard } from '../../services/firestore/rc3Runs';
import { finalApprovalChanges } from './finalApproval';
import { buildFinalApprovalNow, clipDrawKeys } from './finalApprovalNow';

const approvedBy = { id: 'u', name: 'U' };
const run = toRc3Run('r1', {
  views: { scriptDigest: 'sd' } as never,
  approval: { scriptDigest: 'sd', approvedBy } as never,
});
const direction = toRc3Direction('d1', 'r1', {
  scriptDigest: 'sd',
  directionDigest: 'dd',
  approval: { directionDigest: 'dd', approvedBy } as never,
});
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {
  directionDigest: 'dd',
  storyboardDigest: 'sbd',
  storyboard: { frames: [{ shot_id: 'S1', start_state: 'a', visual_instruction: 'b' }] } as never,
});
const frame = toRc3Frame('S1', {
  status: 'done',
  prompt: rc3FramePrompt({ start_state: 'a', visual_instruction: 'b' }),
  imageKey: 'img1',
  approval: { imageKey: 'img1' } as never,
});
const clip = toRc3Clip('S1', {
  videoKey: 'v2',
  drawnAt: '2026-12-11T00:00:00Z',
  history: [{ videoKey: 'v1' } as never],
});
const cut = toRc3Cut('c1', { status: 'completed', videoKey: 'cut.mp4' });

const record = {
  cut: { videoKey: 'cut.mp4' },
  cutMadeAt: '2026-12-11T01:00:00Z',
  pins: [
    { kind: 'script' as const, id: 'r1', pin: 'sd' },
    { kind: 'direction' as const, id: 'd1', pin: 'dd' },
    { kind: 'storyboard' as const, id: 's1', pin: 'sbd' },
    { kind: 'frame' as const, id: 'S1', pin: 'img1' },
    { kind: 'draw' as const, id: 'S1', pin: 'v1' },
  ],
};

const inputs = { run, direction, storyboard, frames: [frame], clips: [clip], cut, sourceCurrent: true };

describe('buildFinalApprovalNow (#1105 R10)', () => {
  it('draw keys: the current draw and the older ones', () => {
    expect(clipDrawKeys(clip)).toEqual(['v2', 'v1']);
  });

  it('a chain that still holds gives no changes (an older draw counts, redone before the cut)', () => {
    expect(finalApprovalChanges(record, buildFinalApprovalNow(inputs))).toEqual([]);
  });

  it('a redo after the cut is a shot change', () => {
    const redone = { ...clip, drawnAt: '2026-12-11T02:00:00Z' };
    expect(finalApprovalChanges(record, buildFinalApprovalNow({ ...inputs, clips: [redone] }))).toEqual([
      { kind: 'shot', id: 'S1' },
    ]);
  });

  it('script edited after approval, outdated story, failed cut', () => {
    const edited = { ...run, views: { scriptDigest: 'sd2' } as never };
    const changes = finalApprovalChanges(
      record,
      buildFinalApprovalNow({ ...inputs, run: edited, sourceCurrent: false, cut: { ...cut, status: 'failed' } })
    );
    expect(changes.map((c) => c.kind)).toEqual(['cut', 'source', 'script', 'direction']);
  });

  it('a sheet that changed makes the direction a change; a missing frame doc is a frame change', () => {
    const changes = finalApprovalChanges(record, buildFinalApprovalNow({ ...inputs, sheetsCurrent: false, frames: [] }));
    expect(changes).toEqual([{ kind: 'direction' }, { kind: 'frame', id: 'S1' }]);
  });

  it('a gone chain reads as changed, not as a crash', () => {
    const changes = finalApprovalChanges(
      record,
      buildFinalApprovalNow({ run: null, direction: null, storyboard: null, frames: [], clips: [], cut: null, sourceCurrent: false })
    );
    expect(changes.map((c) => c.kind)).toEqual(['cut', 'source', 'script', 'direction', 'storyboard', 'frame', 'shot']);
  });
});
