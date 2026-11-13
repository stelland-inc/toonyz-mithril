// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// ── Mocks: auth context, router, Firestore services ─────────────────────────
const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const auth = {
  user: null as null | { id: string },
  isAuthenticated: false,
  login: vi.fn(),
  register: vi.fn(),
};
vi.mock('@/components/Mithril/auth', () => ({ useMithrilAuth: () => auth }));

const createProject = vi.fn();
vi.mock('@/components/Mithril/services/firestore', () => ({ createProject: (...a: unknown[]) => createProject(...a) }));
const savePipelineSettings = vi.fn();
vi.mock('@/components/Mithril/services/firestore/pipelineSettings', () => ({
  savePipelineSettings: (...a: unknown[]) => savePipelineSettings(...a),
}));

import { useLandingFlows } from '../hooks/useLandingFlows';

const t = (key: string) => key as never;
const flush = () => act(async () => {});

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  auth.user = null;
  auth.isAuthenticated = false;
  createProject.mockResolvedValue('proj-1');
  savePipelineSettings.mockResolvedValue(undefined);
});

describe('homepage flows (ported behavior)', () => {
  it('opens the intro on mount; Trailer opens the quick-start, Series goes to /mithril/video', () => {
    const { result } = renderHook(() => useLandingFlows(t));
    expect(result.current.intro.open).toBe(true);

    act(() => result.current.intro.chooseTrailer());
    expect(result.current.intro.open).toBe(false);
    expect(result.current.quickstart.open).toBe(true);

    act(() => result.current.intro.chooseSeries());
    expect(push).toHaveBeenCalledWith('/mithril/video');
  });

  it('rejects an empty story without opening sign-in', () => {
    const { result } = renderHook(() => useLandingFlows(t));
    act(() => result.current.quickstart.submit());
    expect(result.current.quickstart.submitError).toBe('mithril_home_error_no_text');
    expect(result.current.auth.open).toBe(false);
  });

  it('requires a genre (#920) before sign-in or project creation', async () => {
    auth.user = { id: 'u1' };
    auth.isAuthenticated = true;
    const { result } = renderHook(() => useLandingFlows(t));
    act(() => result.current.quickstart.setStoryText('story'));
    act(() => result.current.quickstart.submit());
    await flush();
    expect(result.current.quickstart.submitError).toBe('genre_select_required');
    expect(result.current.auth.open).toBe(false);
    expect(createProject).not.toHaveBeenCalled();
  });

  it('signed out: submit opens sign-in, then continues project creation once signed in', async () => {
    const { result, rerender } = renderHook(() => useLandingFlows(t));
    act(() => {
      result.current.quickstart.setStoryText('  A guardian of four beasts  ');
      result.current.quickstart.setGenre('battle_fantasy');
      result.current.quickstart.setModel('veo3');
      result.current.quickstart.setTargetDuration('90s');
      result.current.quickstart.setAspectRatio('4:3');
      result.current.quickstart.changeEpisodeCount('60');
      result.current.quickstart.setCustomInstruction(' moody ');
    });
    act(() => result.current.quickstart.selectDirectingStyle('cinematic'));
    act(() => result.current.quickstart.submit());

    expect(result.current.auth.open).toBe(true);
    expect(createProject).not.toHaveBeenCalled();

    // login() succeeds → the auth context now has a user
    auth.login.mockResolvedValue({ success: true });
    act(() => {
      result.current.auth.setEmail('a@b.test');
      result.current.auth.setPassword('password1');
    });
    await act(async () => result.current.auth.submit());
    expect(auth.login).toHaveBeenCalledWith('a@b.test', 'password1');
    expect(result.current.auth.open).toBe(false);

    auth.user = { id: 'user-9' };
    auth.isAuthenticated = true;
    rerender();
    await flush();

    expect(createProject).toHaveBeenCalledWith({
      name: 'A guardian of four beasts',
      projectType: 'webnovel-trailer',
      ownerId: 'user-9',
      styleId: 'cinematic',
    });
    expect(savePipelineSettings).toHaveBeenCalledWith('proj-1', {
      targetDuration: '90s',
      videoProvider: 'veo3',
      aspectRatio: '16:9',
      genreHint: 'battle_fantasy',
      episodeCount: 50,
      customInstruction: 'moody',
    });
    expect(JSON.parse(sessionStorage.getItem('mithril_quickstart_text_proj-1') ?? 'null')).toEqual({
      text: '  A guardian of four beasts  ',
      fileName: 'Story text',
    });
    expect(push).toHaveBeenCalledWith('/mithril/quickstart?project=proj-1');
  });

  it('signed in: creates immediately; a failure shows the error and re-enables submit', async () => {
    auth.user = { id: 'u1' };
    auth.isAuthenticated = true;
    createProject.mockRejectedValue(new Error('firestore down'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const { result } = renderHook(() => useLandingFlows(t));

    act(() => {
      result.current.quickstart.setStoryText('story');
      result.current.quickstart.setGenre('drama');
    });
    act(() => result.current.quickstart.submit());
    await flush();

    expect(result.current.auth.open).toBe(false);
    expect(result.current.quickstart.submitError).toBe('mithril_home_error_project_create');
    expect(result.current.quickstart.submitting).toBe(false);
    expect(push).not.toHaveBeenCalled();
  });

  it('a single chapter does not save an episode count; picking a style pack clears the directing style', async () => {
    auth.user = { id: 'u1' };
    auth.isAuthenticated = true;
    const { result } = renderHook(() => useLandingFlows(t));
    act(() => {
      result.current.quickstart.setStoryText('story');
      result.current.quickstart.setGenre('romance');
      result.current.quickstart.setUploadType('chapter');
      result.current.quickstart.selectDirectingStyle('cinematic');
    });
    act(() => result.current.quickstart.selectVisualStyle('vintage' as never));
    expect(result.current.quickstart.directingStyleId).toBeUndefined();

    act(() => result.current.quickstart.submit());
    await flush();
    expect(createProject.mock.calls[0][0].styleId).toBe('vintage');
    expect(savePipelineSettings.mock.calls[0][1]).not.toHaveProperty('episodeCount');
  });

  it('sign-up always ends in pending approval without signing in', async () => {
    auth.register.mockResolvedValue({ success: true, pendingApproval: true });
    const { result } = renderHook(() => useLandingFlows(t));
    act(() => result.current.auth.switchMode('register'));
    act(() => {
      result.current.auth.setDisplayName('Narin');
      result.current.auth.setEmail('n@b.test');
      result.current.auth.setPassword('short');
    });
    await act(async () => result.current.auth.submit());
    expect(result.current.auth.error).toBe('mithril_home_error_register_password_length');

    act(() => result.current.auth.setPassword('longenough'));
    await act(async () => result.current.auth.submit());
    expect(auth.register).toHaveBeenCalledWith('n@b.test', 'longenough', 'Narin');
    expect(result.current.auth.registerSubmitted).toBe(true);
    expect(auth.login).not.toHaveBeenCalled();
  });

  it('routes through the injected navigate (page transition) and can delay the intro', async () => {
    vi.useFakeTimers();
    try {
      const navigate = vi.fn();
      auth.user = { id: 'u1' };
      auth.isAuthenticated = true;
      const { result } = renderHook(() => useLandingFlows(t, { navigate, introDelayMs: 1200 }));

      expect(result.current.intro.open).toBe(false);
      act(() => vi.advanceTimersByTime(1199));
      expect(result.current.intro.open).toBe(false);
      act(() => vi.advanceTimersByTime(1));
      expect(result.current.intro.open).toBe(true);

      act(() => result.current.intro.chooseSeries());
      expect(navigate).toHaveBeenCalledWith('/mithril/video');

      act(() => {
        result.current.quickstart.setStoryText('story');
        result.current.quickstart.setGenre('comedy');
      });
      act(() => result.current.quickstart.submit());
      await act(async () => {
        await vi.runAllTimersAsync();
      });
      expect(navigate).toHaveBeenCalledWith('/mithril/quickstart?project=proj-1');
      expect(push).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('closing sign-in resets its fields', () => {
    const { result } = renderHook(() => useLandingFlows(t));
    act(() => {
      result.current.auth.switchMode('register');
      result.current.auth.setEmail('x@y.test');
      result.current.auth.setDisplayName('X');
    });
    act(() => result.current.auth.close());
    expect(result.current.auth.mode).toBe('login');
    expect(result.current.auth.email).toBe('');
    expect(result.current.auth.displayName).toBe('');
  });
});
