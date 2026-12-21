import { describe, expect, it } from 'vitest';

import { toRc3Direction, toRc3Run, toRc3Storyboard, toRc3VideoPlan, rc3FrameTextChanged } from '../../services/firestore/rc3Runs';
import { frameDiffersFromModel, isRc3StoryboardEditable, shotMovement } from './storyboard';
import type { Rc3Direction, Rc3Shot } from '../../services/firestore/types';

const run = toRc3Run('r1', { views: { story: '', screenplay: '', scriptDigest: 'sc1' } });
const direction = toRc3Direction('d1', 'r1', { scriptDigest: 'sc1', directionDigest: 'dd1' });
const frames = [{ shot_id: 'SH1', asset_ids: [], start_state: 'a', visual_instruction: 'b' }];

const storyboard = (extra: Parameters<typeof toRc3Storyboard>[3] = {}) =>
  toRc3Storyboard('s1', 'r1', 'd1', {
    status: 'ready',
    directionDigest: 'dd1',
    providerProfile: { reference_limit: 3 },
    storyboard: { frames },
    storyboardDigest: 'sd1',
    ...extra,
  });


// #1024: a sheet drawn after the direction ran, for something it listed as missing.
const newSheetDirection = {
  assetSources: {},
  sheetPin: {},
  missing: { characters: ['C_NEW'], locations: [], items: [] },
} as const;
const newSheetDocs = (loaded = true) => ({
  props: [{ id: 'p9', category: 'character', name: 'C_NEW', designSheetImageRef: 'https://cdn/c.png' }],
  backgrounds: [],
  loaded,
});

describe('isRc3StoryboardEditable (#997 D1, D7)', () => {
  it('is false once a sheet the direction pinned changed (#1000)', () => {
    const pinned = toRc3Direction('d1', 'r1', {
      scriptDigest: 'sc1',
      directionDigest: 'dd1',
      assetSources: { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'A', imageRef: 'x' } },
      sheetPin: { 'CHAR:A': { description: 'tall', drawnAt: null } },
    });
    const docs = (description: string, loaded = true) => ({
      props: [{ id: 'p1', description }],
      backgrounds: [],
      loaded,
    });
    expect(isRc3StoryboardEditable(storyboard(), pinned, run, [], docs('short') as never)).toBe(false);
    expect(isRc3StoryboardEditable(storyboard(), pinned, run, [], docs('tall') as never)).toBe(true);
    expect(isRc3StoryboardEditable(storyboard(), pinned, run, [], docs('short', false) as never)).toBe(true);
  });

  it('is false once a sheet appeared for a missing entity (#1024)', () => {
    const d = toRc3Direction('d1', 'r1', { scriptDigest: 'sc1', directionDigest: 'dd1', ...(newSheetDirection as unknown as Partial<Rc3Direction>) });
    expect(isRc3StoryboardEditable(storyboard(), d, run, [], newSheetDocs() as never)).toBe(false);
    expect(isRc3StoryboardEditable(storyboard(), d, run, [], newSheetDocs(false) as never)).toBe(true);
  });

  it('is true for a ready, clean, current storyboard with no running plan', () => {
    expect(isRc3StoryboardEditable(storyboard(), direction, run, [])).toBe(true);
    const done = toRc3VideoPlan('p1', 'r1', 'd1', 's1', { status: 'ready' });
    expect(isRc3StoryboardEditable(storyboard(), direction, run, [done])).toBe(true);
  });

  it('is false for a storyboard that is not ready, has no payload or digest, or has check errors', () => {
    for (const extra of [
      { status: 'review' as const },
      { status: 'failed' as const },
      { status: 'running' as const },
      { storyboard: null },
      { storyboardDigest: null },
      { checkErrors: ['REFERENCE_LIMIT'] },
      { providerProfile: null },
    ]) {
      expect(isRc3StoryboardEditable(storyboard(extra), direction, run, [])).toBe(false);
    }
  });

  it('is false when the direction is stale against the script or the storyboard against the direction', () => {
    expect(isRc3StoryboardEditable(storyboard(), { ...direction, scriptDigest: 'old' }, run, [])).toBe(false);
    expect(isRc3StoryboardEditable(storyboard({ directionDigest: 'old' }), direction, run, [])).toBe(false);
  });

  it('is false while a video plan on the storyboard is running', () => {
    const running = toRc3VideoPlan('p1', 'r1', 'd1', 's1', { status: 'running' });
    expect(isRc3StoryboardEditable(storyboard(), direction, run, [running])).toBe(false);
  });
});

describe('frameDiffersFromModel (#997 O8)', () => {
  it('is false before any edit and when the text matches the model copy', () => {
    expect(frameDiffersFromModel(storyboard(), 'SH1')).toBe(false);
    expect(frameDiffersFromModel(storyboard({ modelStoryboard: { frames } }), 'SH1')).toBe(false);
  });

  it('is true when either field differs from the model copy, and false for an unknown shot', () => {
    const model = { frames: [{ ...frames[0], start_state: 'original' }] };
    expect(frameDiffersFromModel(storyboard({ modelStoryboard: model }), 'SH1')).toBe(true);
    const model2 = { frames: [{ ...frames[0], visual_instruction: 'original' }] };
    expect(frameDiffersFromModel(storyboard({ modelStoryboard: model2 }), 'SH1')).toBe(true);
    expect(frameDiffersFromModel(storyboard({ modelStoryboard: model }), 'SH9')).toBe(false);
  });
});

describe('what happens during a shot, on its card', () => {
  const shot = {
    shot_id: 'SH1',
    exit_state: 'She sits up.',
    camera_movement: '',
    acting: [{ actor_ref: 'C_A', beat_id: 'B1', instruction: '휴대폰을  쥔다.' }],
  } as unknown as Rc3Shot;
  const acting = { of: ['휴대폰을 쥔다.'], now: ['휴대폰을 집어 든다.'] };

  it("shows the Direction's words, and a person's where they replaced those very words", () => {
    expect(shotMovement(storyboard(), shot)).toBeNull(); // a retelling's card
    expect(shotMovement(storyboard({ frameWords: 'direction' }), undefined)).toBeNull();
    expect(shotMovement(storyboard({ frameWords: 'direction' }), shot)).toEqual({ acting: ['휴대폰을 쥔다.'], exit_state: 'She sits up.' });
    expect(shotMovement(storyboard({ frameWords: 'direction', frameMovement: { SH1: { acting } } }), shot)?.acting).toEqual(acting.now);
    const newer = { ...shot, acting: [{ ...shot.acting[0], instruction: '앉는다.' }] };
    expect(shotMovement(storyboard({ frameWords: 'direction', frameMovement: { SH1: { acting } } }), newer)?.acting).toEqual(['앉는다.']);
  });

  it('counts as an edit of the card, and makes a request written before it older', () => {
    const before = storyboard({ frameWords: 'direction' });
    const after = storyboard({ frameWords: 'direction', frameMovement: { SH1: { acting, exit_state: { of: 'She sits up.', now: 'End.' } } } });
    expect([frameDiffersFromModel(before, 'SH1'), frameDiffersFromModel(after, 'SH1')]).toEqual([false, true]);
    const plan = (text: string) => toRc3VideoPlan('v', 'r1', 'd1', 's1', { framePrompts: { SH1: text } });
    expect(rc3FrameTextChanged(plan('a\n\nb'), before)).toEqual([]);
    expect(rc3FrameTextChanged(plan('a\n\nb'), after)).toEqual(['SH1']);
    expect(rc3FrameTextChanged(plan('a\n\nb\n\n휴대폰을 집어 든다.\nEnd.'), after)).toEqual([]); // as the backend pins it
  });
});
