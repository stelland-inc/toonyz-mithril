// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { StyleProfile } from '../../services/firestore/types';

const m = vi.hoisted(() => ({ getStyleProfile: vi.fn(), saveStyleProfile: vi.fn() }));
vi.mock('../../services/firestore/propDesigner', () => ({
  getStyleProfile: m.getStyleProfile,
  saveStyleProfile: m.saveStyleProfile,
}));

import { useRc3StyleProfile } from './useRc3StyleProfile';

const profile = (version: number, anchors: string[] = ['https://cdn/a.webp']) =>
  ({ anchors, styleRules: 'flat', styleKeyword: 'webtoon', version }) as unknown as StyleProfile;

beforeEach(() => {
  vi.clearAllMocks();
  m.getStyleProfile.mockResolvedValue(null);
  m.saveStyleProfile.mockResolvedValue(undefined);
});
afterEach(cleanup);

describe('useRc3StyleProfile (#1002)', () => {
  it('loads the project profile once', async () => {
    m.getStyleProfile.mockResolvedValue(profile(1));
    const { result } = renderHook(() => useRc3StyleProfile('p1'));
    await waitFor(() => expect(result.current.profile).toEqual(profile(1)));
    expect(m.getStyleProfile).toHaveBeenCalledTimes(1);
    expect(m.getStyleProfile).toHaveBeenCalledWith('p1');
  });

  it('reloads when the project changes', async () => {
    m.getStyleProfile.mockImplementation(async (pid: string) => (pid === 'p1' ? profile(1) : profile(5, [])));
    const { result, rerender } = renderHook(({ pid }) => useRc3StyleProfile(pid), { initialProps: { pid: 'p1' } });
    await waitFor(() => expect(result.current.profile?.version).toBe(1));
    rerender({ pid: 'p2' });
    await waitFor(() => expect(result.current.profile?.version).toBe(5));
  });

  it('ignores a late read from the previous project', async () => {
    let resolveFirst: (p: StyleProfile) => void = () => {};
    m.getStyleProfile.mockImplementation((pid: string) =>
      pid === 'p1' ? new Promise<StyleProfile>((r) => (resolveFirst = r)) : Promise.resolve(profile(5, [])),
    );
    const { result, rerender } = renderHook(({ pid }) => useRc3StyleProfile(pid), { initialProps: { pid: 'p1' } });
    rerender({ pid: 'p2' });
    await waitFor(() => expect(result.current.profile?.version).toBe(5));
    await act(async () => resolveFirst(profile(1)));
    expect(result.current.profile?.version).toBe(5);
  });

  it('gives null when the read fails', async () => {
    m.getStyleProfile.mockRejectedValue(new Error('offline'));
    const { result } = renderHook(() => useRc3StyleProfile('p1'));
    await waitFor(() => expect(m.getStyleProfile).toHaveBeenCalled());
    expect(result.current.profile).toBeNull();
  });

  it('does nothing without a project', async () => {
    const { result } = renderHook(() => useRc3StyleProfile(null));
    await act(() => result.current.save(['a'], 'r', 's'));
    expect(m.getStyleProfile).not.toHaveBeenCalled();
    expect(m.saveStyleProfile).not.toHaveBeenCalled();
  });

  it('saves anchors, rules and the style text, then re-reads', async () => {
    const { result } = renderHook(() => useRc3StyleProfile('p1'));
    await waitFor(() => expect(m.getStyleProfile).toHaveBeenCalledTimes(1));
    m.getStyleProfile.mockResolvedValue(profile(2, ['https://cdn/new.webp']));
    await act(() => result.current.save(['https://cdn/new.webp'], 'flat fills', 'webtoon style'));
    expect(m.saveStyleProfile).toHaveBeenCalledWith('p1', {
      anchors: ['https://cdn/new.webp'],
      styleRules: 'flat fills',
      styleKeyword: 'webtoon style',
    });
    expect(result.current.profile?.version).toBe(2);
  });
});
