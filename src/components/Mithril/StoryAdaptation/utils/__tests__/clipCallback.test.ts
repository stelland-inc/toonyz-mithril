import { describe, expect, it } from 'vitest';
import { buildClipPositionMap, resolveCallback } from '../clipCallback';
import type { AdaptedClip, AdaptedScene } from '../../../services/firestore/types';

const clip = (uid: string, extra: Partial<AdaptedClip> = {}) =>
  ({ clipUid: uid, ...extra }) as AdaptedClip;
const scene = (...clips: AdaptedClip[]) => ({ clips }) as AdaptedScene;

const callback = (targetClipUid: string, change?: string): AdaptedClip['callback'] => ({
  kind: 'mirror',
  change,
  targetClipUid,
  targetSceneUid: 's',
});

describe('resolveCallback', () => {
  it('resolves the uid to its current 1-based position', () => {
    const scenes = [scene(clip('a'), clip('b')), scene(clip('c', { callback: callback('b', ' flipped ') }))];
    const positions = buildClipPositionMap(scenes);
    expect(resolveCallback(scenes[1].clips[0], positions)).toEqual({
      state: 'resolved',
      kind: 'mirror',
      change: 'flipped',
      target: { scene: 1, clip: 2 },
    });
  });

  it('follows the target when scenes are reordered', () => {
    const target = scene(clip('a'));
    const source = scene(clip('c', { callback: callback('a') }));
    const before = resolveCallback(source.clips[0], buildClipPositionMap([target, source]));
    const after = resolveCallback(source.clips[0], buildClipPositionMap([source, target]));
    expect(before).toMatchObject({ state: 'resolved', target: { scene: 1, clip: 1 } });
    expect(after).toMatchObject({ state: 'resolved', target: { scene: 2, clip: 1 } });
  });

  it('reports a missing target instead of dropping the callback', () => {
    const scenes = [scene(clip('c', { callback: callback('gone') }))];
    expect(resolveCallback(scenes[0].clips[0], buildClipPositionMap(scenes))).toEqual({
      state: 'missing',
      kind: 'mirror',
      change: undefined,
    });
  });

  it('returns null without a callback', () => {
    expect(resolveCallback(clip('a'), buildClipPositionMap([scene(clip('a'))]))).toBeNull();
  });
});
