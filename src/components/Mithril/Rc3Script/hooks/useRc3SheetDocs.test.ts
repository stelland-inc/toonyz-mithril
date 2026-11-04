// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { BackgroundDocument, PropDocument } from '../../services/firestore/types';

const m = vi.hoisted(() => ({
  subscribeToProps: vi.fn(),
  subscribeToBackgrounds: vi.fn(),
}));
vi.mock('../../services/firestore/propDesigner', () => ({ subscribeToProps: m.subscribeToProps }));
vi.mock('../../services/firestore/bgSheet', () => ({
  subscribeToBackgrounds: m.subscribeToBackgrounds,
}));

import { useRc3SheetDocs } from './useRc3SheetDocs';

let emitProps: (docs: PropDocument[]) => void;
let emitBackgrounds: (docs: BackgroundDocument[]) => void;
const stopProps = vi.fn();
const stopBackgrounds = vi.fn();

beforeEach(() => {
  stopProps.mockReset();
  stopBackgrounds.mockReset();
  m.subscribeToProps.mockImplementation((_project: string, cb: typeof emitProps) => {
    emitProps = cb;
    return stopProps;
  });
  m.subscribeToBackgrounds.mockImplementation((_project: string, cb: typeof emitBackgrounds) => {
    emitBackgrounds = cb;
    return stopBackgrounds;
  });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const prop = (id: string) => ({ id, name: id, category: 'character' }) as PropDocument;
const bg = (id: string) => ({ id, name: id, angles: [] }) as unknown as BackgroundDocument;

describe('useRc3SheetDocs', () => {
  it('is not loaded until both lists arrive', () => {
    const { result } = renderHook(() => useRc3SheetDocs('p1'));
    expect(result.current).toEqual({ props: [], backgrounds: [], loaded: false });

    act(() => emitProps([prop('a')]));
    expect(result.current.loaded).toBe(false);

    act(() => emitBackgrounds([bg('b')]));
    expect(result.current.loaded).toBe(true);
    expect(result.current.props.map((p) => p.id)).toEqual(['a']);
    expect(result.current.backgrounds.map((b) => b.id)).toEqual(['b']);
  });

  it('updates after a later snapshot', () => {
    const { result } = renderHook(() => useRc3SheetDocs('p1'));
    act(() => {
      emitProps([prop('a')]);
      emitBackgrounds([]);
    });
    act(() => emitProps([prop('a'), prop('c')]));
    expect(result.current.props.map((p) => p.id)).toEqual(['a', 'c']);
  });

  it('unsubscribes both listeners on unmount', () => {
    const { unmount } = renderHook(() => useRc3SheetDocs('p1'));
    unmount();
    expect(stopProps).toHaveBeenCalledTimes(1);
    expect(stopBackgrounds).toHaveBeenCalledTimes(1);
  });

  it('resubscribes and resets when the project changes', () => {
    const { result, rerender } = renderHook(({ id }) => useRc3SheetDocs(id), {
      initialProps: { id: 'p1' as string | null },
    });
    act(() => {
      emitProps([prop('a')]);
      emitBackgrounds([bg('b')]);
    });
    expect(result.current.loaded).toBe(true);

    rerender({ id: 'p2' });
    expect(stopProps).toHaveBeenCalledTimes(1);
    expect(stopBackgrounds).toHaveBeenCalledTimes(1);
    expect(m.subscribeToProps).toHaveBeenLastCalledWith('p2', expect.any(Function));
    expect(result.current).toEqual({ props: [], backgrounds: [], loaded: false });
  });

  it('does not subscribe without a project or when disabled', () => {
    renderHook(() => useRc3SheetDocs(null));
    renderHook(() => useRc3SheetDocs('p1', false));
    expect(m.subscribeToProps).not.toHaveBeenCalled();
    expect(m.subscribeToBackgrounds).not.toHaveBeenCalled();
  });
});
