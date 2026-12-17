// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { EMPTY_RC3_SELECTION, useRc3Selection } from './useRc3Selection';

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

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
    expect(result.current.rc3Selection).toEqual({ partIndex: null, runId: 'r1', directionId: 'd1', storyboardId: null, planId: null, focusBeat: null, focusVoice: null });
  });

  it('resets when the project changes, never leaks into another project, and gets each project its own picks back', () => {
    const { result, rerender } = renderHook(({ id }) => useRc3Selection(id), { initialProps: { id: 'p1' as string | null } });
    act(() => result.current.setRc3Selection({ runId: 'r1' }));
    rerender({ id: 'p2' });
    expect(result.current.rc3Selection).toEqual(EMPTY_RC3_SELECTION);
    act(() => result.current.setRc3Selection({ storyboardId: 's2' }));
    expect(result.current.rc3Selection).toEqual({ partIndex: null, runId: null, directionId: null, storyboardId: 's2', planId: null, focusBeat: null, focusVoice: null });
    rerender({ id: 'p1' });
    expect(result.current.rc3Selection).toEqual({ ...EMPTY_RC3_SELECTION, runId: 'r1' });
    rerender({ id: 'p2' });
    expect(result.current.rc3Selection).toEqual({ ...EMPTY_RC3_SELECTION, storyboardId: 's2' });
  });

  it('keeps the part and the picks across a reload, but not the one-shot focus', () => {
    const first = renderHook(() => useRc3Selection('p1'));
    act(() => first.result.current.setRc3Selection({ partIndex: 1, runId: 'r1', directionId: 'd1', storyboardId: 's1', planId: 'pl1' }));
    act(() => first.result.current.setRc3Selection({ focusBeat: { runId: 'r1', beatId: 'B1' } }));
    first.unmount();
    const reloaded = renderHook(() => useRc3Selection('p1'));
    expect(reloaded.result.current.rc3Selection).toEqual({
      partIndex: 1,
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      planId: 'pl1',
      focusBeat: null,
      focusVoice: null,
    });
  });

  it('starts from the picks kept for a project that loads after the page', () => {
    const first = renderHook(() => useRc3Selection('p1'));
    act(() => first.result.current.setRc3Selection({ runId: 'r1' }));
    first.unmount();
    const { result, rerender } = renderHook(({ id }) => useRc3Selection(id), { initialProps: { id: null as string | null } });
    expect(result.current.rc3Selection).toEqual(EMPTY_RC3_SELECTION);
    rerender({ id: 'p1' });
    expect(result.current.rc3Selection.runId).toBe('r1');
    act(() => result.current.setRc3Selection({ directionId: 'd1' }));
    expect(result.current.rc3Selection).toMatchObject({ runId: 'r1', directionId: 'd1' });
  });

  it('keeps a picked plan until its run, direction or storyboard changes (#1017 D2)', () => {
    const { result } = renderHook(() => useRc3Selection('p1'));
    act(() => result.current.setRc3Selection({ runId: 'r1', directionId: 'd1', storyboardId: 's1' }));
    act(() => result.current.setRc3Selection({ planId: 'plan1' }));
    act(() => result.current.setRc3Selection({ storyboardId: 's1' })); // same value
    expect(result.current.rc3Selection.planId).toBe('plan1');
    act(() => result.current.setRc3Selection({ storyboardId: 's2' }));
    expect(result.current.rc3Selection.planId).toBeNull();
    act(() => result.current.setRc3Selection({ planId: 'plan2' }));
    act(() => result.current.setRc3Selection({ directionId: 'd2' }));
    expect(result.current.rc3Selection.planId).toBeNull();
    act(() => result.current.setRc3Selection({ planId: 'plan3' }));
    act(() => result.current.setRc3Selection({ runId: 'r2' }));
    expect(result.current.rc3Selection.planId).toBeNull();
  });

  it('a patch that sets a plan with its parents keeps that plan', () => {
    const { result } = renderHook(() => useRc3Selection('p1'));
    act(() => result.current.setRc3Selection({ storyboardId: 's9', planId: 'plan9' }));
    expect(result.current.rc3Selection.planId).toBe('plan9');
  });
});

describe('focusBeat (#1030 R8)', () => {
  it('is kept with the plan pick and cleared by a null patch', () => {
    const { result } = renderHook(() => useRc3Selection('p1'));
    act(() => result.current.setRc3Selection({ runId: 'r1', planId: 'pl1' }));
    act(() => result.current.setRc3Selection({ focusBeat: { runId: 'r1', beatId: 'B2' } }));
    expect(result.current.rc3Selection.focusBeat).toEqual({ runId: 'r1', beatId: 'B2' });
    expect(result.current.rc3Selection.planId).toBe('pl1');
    act(() => result.current.setRc3Selection({ focusBeat: null }));
    expect(result.current.rc3Selection.focusBeat).toBeNull();
  });
});

describe('focusVoice (#1033 D12)', () => {
  it('is kept with the run pick and cleared by a null patch', () => {
    const { result } = renderHook(() => useRc3Selection('p1'));
    act(() => result.current.setRc3Selection({ runId: 'r1' }));
    act(() => result.current.setRc3Selection({ focusVoice: { variantId: 'C_A' } }));
    expect(result.current.rc3Selection.focusVoice).toEqual({ variantId: 'C_A' });
    expect(result.current.rc3Selection.runId).toBe('r1');
    act(() => result.current.setRc3Selection({ focusVoice: null }));
    expect(result.current.rc3Selection.focusVoice).toBeNull();
  });
});
