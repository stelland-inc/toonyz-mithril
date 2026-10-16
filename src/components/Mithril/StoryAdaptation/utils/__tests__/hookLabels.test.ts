import { describe, expect, it } from 'vitest';
import { buildHookHints, findHookWarnings, scenesTouchingFirstSlot } from '../hookLabels';
import type { AdaptedScene } from '../../../services/firestore/types';

const scene = (sceneUid: string, hookType: AdaptedScene['hookType']) =>
  ({ sceneUid, hookType, clips: [] }) as unknown as AdaptedScene;

describe('findHookWarnings (#945)', () => {
  it('is quiet for one opening hook in scene 1', () => {
    expect(findHookWarnings([scene('a', 'opening_hook'), scene('b', 'escalation')])).toEqual({
      multiple: false,
      misplaced: [],
    });
  });

  it('flags two opening hooks and the one that is not first', () => {
    expect(findHookWarnings([scene('a', 'opening_hook'), scene('b', 'opening_hook')])).toEqual({
      multiple: true,
      misplaced: [1],
    });
  });

  it('flags a lone opening hook that is not scene 1', () => {
    expect(findHookWarnings([scene('a', 'escalation'), scene('b', 'opening_hook')])).toEqual({
      multiple: false,
      misplaced: [1],
    });
  });
});

describe('scenesTouchingFirstSlot', () => {
  const before = [scene('a', 'opening_hook'), scene('b', 'escalation'), scene('c', 'climax')];

  it('returns the moved scene and the one it displaces when moving to the front', () => {
    expect(scenesTouchingFirstSlot(before, 2, 0)).toEqual(['c', 'a']);
  });

  it('returns the first scene and its successor when moving off the front', () => {
    expect(scenesTouchingFirstSlot(before, 0, 2)).toEqual(['a', 'b']);
  });

  it('ignores moves that never touch position 1', () => {
    expect(scenesTouchingFirstSlot(before, 1, 2)).toEqual([]);
  });
});

describe('buildHookHints', () => {
  it('suggests the opening hook for a touched scene that is now first', () => {
    const after = [scene('c', 'climax'), scene('a', 'opening_hook'), scene('b', 'escalation')];
    const hints = buildHookHints(after, new Set(['c', 'a']));
    expect(hints.get('c')).toEqual({ kind: 'set', suggested: 'opening_hook' });
    expect(hints.get('a')).toEqual({ kind: 'unset', suggested: 'escalation' });
  });

  it('is silent once the label matches the position or the scene was not touched', () => {
    const after = [scene('a', 'opening_hook'), scene('b', 'escalation')];
    expect(buildHookHints(after, new Set(['a', 'b'])).size).toBe(0);
    expect(buildHookHints([scene('c', 'climax'), scene('a', 'opening_hook')], new Set()).size).toBe(0);
  });
});
