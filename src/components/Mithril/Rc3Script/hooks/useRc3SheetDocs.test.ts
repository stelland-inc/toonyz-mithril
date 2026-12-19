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
// Step 3 M0 (S3-007): the server's switches as the page reads them; null (not loaded) unless a test sets them.
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null }));
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => rc3Config.value }));

import { useRc3SheetDocs } from './useRc3SheetDocs';

let emitProps: (docs: PropDocument[], answered?: boolean) => void;
let emitBackgrounds: (docs: BackgroundDocument[]) => void;
const stopProps = vi.fn();
const stopBackgrounds = vi.fn();

beforeEach(() => {
  rc3Config.value = null;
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

  it('is not loaded by a list the server has not answered for', () => {
    const { result } = renderHook(() => useRc3SheetDocs('p1'));
    act(() => {
      emitProps([], false);
      emitBackgrounds([bg('b')]);
    });
    expect(result.current.loaded).toBe(false);
    act(() => emitProps([prop('a')], true));
    expect(result.current.loaded).toBe(true);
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

describe('useRc3SheetDocs: sheet image pinning enforcement (S3-007 SW-1)', () => {
  it('returns exactly what it did before M0 while the config is not known yet', () => {
    const { result } = renderHook(() => useRc3SheetDocs('p1'));
    act(() => {
      emitProps([prop('a')]);
      emitBackgrounds([bg('b')]);
    });
    expect('pinImage' in result.current).toBe(false);
  });

  // O-10: the enforcement key, ANDed with the foundation switch; the foundation switch alone refuses nothing.
  it.each([
    [{ step3Foundation: false }, false],
    [{ step3Foundation: true }, false],
    [{ step3Foundation: false, step3SheetPin: false }, false],
    [{ step3Foundation: true, step3SheetPin: false }, false],
    [{ step3Foundation: false, step3SheetPin: true }, false],
    [{ step3SheetPin: true }, false],
    [{ step3Foundation: true, step3SheetPin: true }, true],
  ])('config %j: compares the pinned image: %s', (config, on) => {
    const { result, rerender } = renderHook(() => useRc3SheetDocs('p1'));
    act(() => {
      emitProps([prop('a')]);
      emitBackgrounds([bg('b')]);
    });
    rc3Config.value = config;
    rerender();
    if (on) {
      expect(result.current.pinImage).toBe(true);
    } else {
      expect('pinImage' in result.current).toBe(false);
    }
    expect(result.current.props.map((p) => p.id)).toEqual(['a']);
  });
});
