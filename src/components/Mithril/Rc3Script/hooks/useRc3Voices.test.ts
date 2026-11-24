// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { rc3AutomaticVoice, rc3CharacterVoices } from '@/lib/rc3/voices';

const subscribeRc3Voices = vi.fn();
const saveRc3Voice = vi.fn();
vi.mock('../../services/firestore/propDesigner', () => ({
  subscribeRc3Voices: (...args: unknown[]) => subscribeRc3Voices(...args),
  saveRc3Voice: (...args: unknown[]) => saveRc3Voice(...args),
}));

import { useRc3Voices } from './useRc3Voices';

const male = rc3CharacterVoices('male')[0].id;

describe('useRc3Voices', () => {
  let emit: (picks: Record<string, string>) => void;
  const unsubscribe = vi.fn();

  beforeEach(() => {
    subscribeRc3Voices.mockReset();
    saveRc3Voice.mockReset();
    unsubscribe.mockReset();
    subscribeRc3Voices.mockImplementation((_p: string, cb: (p: Record<string, string>) => void) => {
      emit = cb;
      return unsubscribe;
    });
  });
  afterEach(cleanup);

  it('is automatic until the picks load, then shows the PD pick as Picked', () => {
    const { result } = renderHook(() => useRc3Voices('p1'));
    expect(result.current.loaded).toBe(false);
    expect(result.current.voiceFor('C_A_PRESENT')).toEqual({
      voiceId: rc3AutomaticVoice('C_A_PRESENT'),
      picked: false,
    });

    act(() => emit({ C_A_PRESENT: male }));
    expect(result.current.loaded).toBe(true);
    expect(result.current.voiceFor('C_A_PRESENT')).toEqual({ voiceId: male, picked: true });
    expect(result.current.voiceFor('C_B_PRESENT').picked).toBe(false);
  });

  it('treats a stale pick as automatic', () => {
    const { result } = renderHook(() => useRc3Voices('p1'));
    act(() => emit({ C_A_PRESENT: 'gone' }));
    expect(result.current.voiceFor('C_A_PRESENT')).toEqual({
      voiceId: rc3AutomaticVoice('C_A_PRESENT'),
      picked: false,
    });
  });

  it('uses the description cue for an unknown gender', () => {
    const { result } = renderHook(() => useRc3Voices('p1'));
    expect(result.current.voiceFor('C_A_PRESENT', null, '20대 여성').voiceId).toBe(
      rc3AutomaticVoice('C_A_PRESENT', 'female')
    );
  });

  it('saves a pick and a reset for the project', async () => {
    const { result } = renderHook(() => useRc3Voices('p1'));
    await result.current.pick('C_A_PRESENT', male);
    await result.current.pick('C_A_PRESENT', null);
    expect(saveRc3Voice.mock.calls).toEqual([
      ['p1', 'C_A_PRESENT', male],
      ['p1', 'C_A_PRESENT', null],
    ]);
  });

  it('does not subscribe without a project and unsubscribes on unmount', () => {
    renderHook(() => useRc3Voices(null));
    expect(subscribeRc3Voices).not.toHaveBeenCalled();
    const { unmount } = renderHook(() => useRc3Voices('p1'));
    unmount();
    expect(unsubscribe).toHaveBeenCalled();
  });

  it('drops the picks of another project while the new one loads', () => {
    const { result, rerender } = renderHook(({ id }) => useRc3Voices(id), { initialProps: { id: 'p1' } });
    act(() => emit({ C_A_PRESENT: male }));
    rerender({ id: 'p2' });
    expect(result.current.loaded).toBe(false);
    expect(result.current.voiceFor('C_A_PRESENT').picked).toBe(false);
  });
});
