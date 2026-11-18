// @vitest-environment jsdom
import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { rc3AutomaticVoice, rc3CharacterVoices } from '@/lib/rc3/voices';

const subscribeRc3Voices = vi.fn();
vi.mock('../../services/firestore/propDesigner', () => ({
  subscribeRc3Voices: (...args: unknown[]) => subscribeRc3Voices(...args),
  saveRc3Voice: vi.fn(),
  getProps: vi.fn(async () => []),
}));
vi.mock('../../services/firestore/idConverter', () => ({
  getIdConverter: vi.fn(async () => ({
    glossary: [{ variants: [{ id: 'C_A', gender: 'male', description: '' }] }],
  })),
}));

import type { Rc3Run } from '../../services/firestore/types';
import { useRc3SpeakerVoices } from './useRc3SpeakerVoices';

const run = {
  id: 'r1',
  script: {
    scenes: [{ scene_id: 'S1', beats: [{ beat_id: 'B1', kind: 'dialogue', actor_refs: ['C_A'], text: 'hi' }] }],
  },
} as unknown as Rc3Run;

const male = rc3CharacterVoices('male');

describe('useRc3SpeakerVoices (#1033)', () => {
  let emit: (picks: Record<string, string>) => void;

  beforeEach(() => {
    subscribeRc3Voices.mockReset().mockImplementation((_p: string, cb: (p: Record<string, string>) => void) => {
      emit = cb;
      return vi.fn();
    });
  });
  afterEach(cleanup);

  it('is null until the picks, props and glossary have all loaded', async () => {
    const { result } = renderHook(() => useRc3SpeakerVoices('p1', run));
    expect(result.current).toBeNull();
    emit({});
    await waitFor(() => expect(result.current).not.toBeNull());
  });

  it('gives a speaker the automatic voice, then the PD pick, and names it', async () => {
    const { result } = renderHook(() => useRc3SpeakerVoices('p1', run));
    emit({});
    await waitFor(() => expect(result.current).not.toBeNull());
    expect(result.current?.voices.C_A).toBe(rc3AutomaticVoice('C_A', 'male'));

    const other = male.find((v) => v.id !== rc3AutomaticVoice('C_A', 'male')) ?? male[0];
    emit({ C_A: other.id });
    await waitFor(() => expect(result.current?.voices.C_A).toBe(other.id));
    expect(result.current?.picks).toEqual({ C_A: other.id });
    expect(result.current?.nameOf(other.id)).toBe(other.name);
    expect(result.current?.nameOf('nope')).toBeNull();
  });

  it('does nothing without a project or run', () => {
    const { result } = renderHook(() => useRc3SpeakerVoices(null, null));
    expect(result.current).toBeNull();
  });
});
