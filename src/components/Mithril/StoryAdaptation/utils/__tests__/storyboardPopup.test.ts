import { describe, expect, it } from 'vitest';
import {
  changedSceneIndices,
  computeStoryboardTotals,
  finalShotsByClipUid,
  formatSeconds,
  sceneMatchesQuery,
  sceneSeconds,
} from '../storyboardPopup';
import type { AdaptedClip, AdaptedScene } from '../../../services/firestore/types';

function clip(seconds: number, extra: Partial<AdaptedClip> = {}): AdaptedClip {
  return { estimatedDurationSeconds: seconds, action: '', ...extra } as AdaptedClip;
}

function scene(title: string, clips: AdaptedClip[]): AdaptedScene {
  return { sceneTitle: title, narrativeBeat: '', clips } as AdaptedScene;
}

describe('computeStoryboardTotals', () => {
  it('counts scenes, clips and seconds, ignoring bad durations', () => {
    const scenes = [
      scene('a', [clip(5), clip(3)]),
      scene('b', [clip(NaN), clip(-2), clip(10)]),
      { sceneTitle: 'c' } as AdaptedScene,
    ];
    expect(computeStoryboardTotals(scenes)).toEqual({ sceneCount: 3, clipCount: 5, totalSeconds: 18 });
    expect(sceneSeconds(scenes[1])).toBe(10);
  });
});

describe('formatSeconds', () => {
  it('formats as m:ss', () => {
    expect(formatSeconds(75)).toBe('1:15');
    expect(formatSeconds(8)).toBe('0:08');
    expect(formatSeconds(-3)).toBe('0:00');
  });
});

describe('sceneMatchesQuery', () => {
  const s = scene('Rooftop duel', [clip(4, { action: 'Hero jumps', dialogue: 'Stop!' })]);
  it('matches title, action and dialogue case-insensitively', () => {
    expect(sceneMatchesQuery(s, 'rooftop')).toBe(true);
    expect(sceneMatchesQuery(s, 'JUMPS')).toBe(true);
    expect(sceneMatchesQuery(s, 'stop')).toBe(true);
    expect(sceneMatchesQuery(s, 'nothing')).toBe(false);
  });
  it('treats an empty query as match-all', () => {
    expect(sceneMatchesQuery(s, '  ')).toBe(true);
  });
});

describe('changedSceneIndices', () => {
  it('returns only the scenes that differ', () => {
    const a = [scene('a', [clip(1)]), scene('b', [clip(2)])];
    const b = [a[0], { ...a[1], sceneTitle: 'b2' }];
    expect(changedSceneIndices(a, b)).toEqual([1]);
    expect(changedSceneIndices(a, a)).toEqual([]);
  });
});

describe('finalShotsByClipUid (#969)', () => {
  const shot = { openingShot: 'close_up', closingShot: null, primaryMove: 'dolly', framingSource: 'start_frame', moveSource: 'camera_line' } as const;

  it('maps clips that have a final shot, by clipUid', () => {
    const scenes = [
      { clips: [{ clipUid: 'a', directionAnalysis: { finalShot: shot } }, { clipUid: 'b', directionAnalysis: {} }] },
      { clips: [{ clipUid: 'c', directionAnalysis: { finalShot: null } }, { directionAnalysis: { finalShot: shot } }, { clipUid: 'd' }] },
    ];
    expect(finalShotsByClipUid(scenes)).toEqual({ a: shot });
  });

  it('is empty without storyboard scenes', () => {
    expect(finalShotsByClipUid(undefined)).toEqual({});
    expect(finalShotsByClipUid([])).toEqual({});
  });
});
