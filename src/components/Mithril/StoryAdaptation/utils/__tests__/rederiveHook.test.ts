import { afterEach, describe, expect, it, vi } from 'vitest';
import { applyRederived, fetchRederivedHook } from '../rederiveHook';
import type { AdaptedScene } from '../../../services/firestore/types';

describe('applyRederived (#945)', () => {
  it('writes tiers and clip lengths and leaves every other field alone', () => {
    const scenes = [
      { sceneTitle: 'A', sceneTier: 'standard', clips: [{ action: 'x', estimatedDurationSeconds: 8 }] },
      { sceneTitle: 'B', sceneTier: 'core', clips: [{ action: 'y', estimatedDurationSeconds: 10 }, { action: 'z' }] },
    ] as unknown as AdaptedScene[];

    const out = applyRederived(scenes, {
      sceneTiers: ['core', 'standard'],
      clipDurations: [[5], [8, null]],
    });

    expect(out[0]).toMatchObject({ sceneTitle: 'A', sceneTier: 'core' });
    expect(out[0].clips?.[0].estimatedDurationSeconds).toBe(5);
    expect(out[1].sceneTier).toBe('standard');
    expect(out[1].clips?.[0].estimatedDurationSeconds).toBe(8);
    expect(out[1].clips?.[1]).toEqual({ action: 'z' });
  });
});

describe('fetchRederivedHook (#945)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('names the edited scene so the backend leaves every other scene alone', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ sceneTiers: [], clipDurations: [], budget: { totalDurationSeconds: 28, budgetOvershoot: 0 } }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const scenes = [{ hookType: 'opening_hook', clips: [] }] as unknown as AdaptedScene[];

    const out = await fetchRederivedHook(scenes, 30, [0]);

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.changedSceneIndexes).toEqual([0]);
    expect(body.targetDurationSeconds).toBe(30);
    expect(out.budget?.totalDurationSeconds).toBe(28);
  });
});
