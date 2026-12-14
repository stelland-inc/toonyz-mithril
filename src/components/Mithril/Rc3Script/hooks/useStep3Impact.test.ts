// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { Step3Impact } from '@/lib/rc4/step3Impact';
import { useStep3Impact } from './useStep3Impact';

/**
 * CC-14 review H-1: right after an approval (a new `refresh`), the earlier answer is not shown while the new one is
 * read, so the page never says "up to date" about a direction an approval has just made out of date.
 */

const current: Step3Impact = { status: 'current', changed: [], used: { chr_a: 1 } };
const changed: Step3Impact = { status: 'changed', changed: ['chr_a'], used: { chr_a: 1 } };

let answers: Array<(value: Step3Impact) => void>;

beforeEach(() => {
  answers = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          answers.push((value) => resolve(new Response(JSON.stringify(value))));
        })
    )
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('useStep3Impact', () => {
  it('after a refresh, the earlier answer is hidden until the new one is read', async () => {
    const { result, rerender } = renderHook(
      ({ refresh, directionId }: { refresh: number; directionId: string | null }) =>
        useStep3Impact('proj1', 'run1', directionId, true, refresh),
      { initialProps: { refresh: 0, directionId: 'dir1' } }
    );
    expect(result.current).toBeNull();
    await act(async () => answers[0](current));
    await waitFor(() => expect(result.current).toEqual(current));

    rerender({ refresh: 1, directionId: 'dir1' });
    // The approval's new read has not answered yet: nothing is said.
    expect(result.current).toBeNull();
    expect(answers).toHaveLength(2);
    await act(async () => answers[1](changed));
    await waitFor(() => expect(result.current).toEqual(changed));
  });

  it('an answer for another direction is never shown, and an answer that lands late is dropped', async () => {
    const { result, rerender } = renderHook(
      ({ directionId }: { directionId: string | null }) => useStep3Impact('proj1', 'run1', directionId, true, 0),
      { initialProps: { directionId: 'dir1' as string | null } }
    );
    rerender({ directionId: 'dir2' });
    // The first direction's answer lands after the switch: it is not shown.
    await act(async () => answers[0](current));
    expect(result.current).toBeNull();
    await act(async () => answers[1](changed));
    await waitFor(() => expect(result.current).toEqual(changed));
    rerender({ directionId: null });
    expect(result.current).toBeNull();
  });

  it('switched off, nothing is read and nothing is said', () => {
    const { result } = renderHook(() => useStep3Impact('proj1', 'run1', 'dir1', false, 0));
    expect(result.current).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });
});
