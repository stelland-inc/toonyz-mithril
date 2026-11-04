// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { EMPTY_RC3_SELECTION, useRc3Selection } from './useRc3Selection';

afterEach(cleanup);

describe('useRc3Selection', () => {
  it('starts empty', () => {
    const { result } = renderHook(() => useRc3Selection('p1'));
    expect(result.current.rc3Selection).toEqual(EMPTY_RC3_SELECTION);
  });

  it('merges patches and keeps them across renders', () => {
    const { result, rerender } = renderHook(() => useRc3Selection('p1'));
    act(() => result.current.setRc3Selection({ runId: 'r1' }));
    act(() => result.current.setRc3Selection({ directionId: 'd1' }));
    rerender();
    expect(result.current.rc3Selection).toEqual({ partIndex: null, runId: 'r1', directionId: 'd1', storyboardId: null });
  });

  it('resets when the project changes, and never leaks back', () => {
    const { result, rerender } = renderHook(({ id }) => useRc3Selection(id), { initialProps: { id: 'p1' as string | null } });
    act(() => result.current.setRc3Selection({ runId: 'r1' }));
    rerender({ id: 'p2' });
    expect(result.current.rc3Selection).toEqual(EMPTY_RC3_SELECTION);
    act(() => result.current.setRc3Selection({ storyboardId: 's2' }));
    expect(result.current.rc3Selection).toEqual({ partIndex: null, runId: null, directionId: null, storyboardId: 's2' });
    rerender({ id: 'p1' });
    expect(result.current.rc3Selection).toEqual(EMPTY_RC3_SELECTION);
  });
});
