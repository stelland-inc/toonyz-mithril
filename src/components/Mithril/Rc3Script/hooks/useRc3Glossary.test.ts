// @vitest-environment jsdom
import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const getIdConverter = vi.fn();
vi.mock('../../services/firestore/idConverter', () => ({
  getIdConverter: (...args: unknown[]) => getIdConverter(...args),
}));

import { useRc3Glossary } from './useRc3Glossary';

const entity = (id: string) => ({ id, type: 'CHARACTER', display_name: id }) as never;

describe('useRc3Glossary', () => {
  beforeEach(() => {
    getIdConverter.mockReset();
  });
  afterEach(cleanup);

  it('returns the glossary once loaded', async () => {
    getIdConverter.mockResolvedValue({ glossary: [entity('E_A')] });
    const { result } = renderHook(() => useRc3Glossary('p1'));
    expect(result.current).toBeNull();
    await waitFor(() => expect(result.current).toEqual([entity('E_A')]));
  });

  it('returns null and does not read without a project id', () => {
    const { result } = renderHook(() => useRc3Glossary(null));
    expect(result.current).toBeNull();
    expect(getIdConverter).not.toHaveBeenCalled();
  });

  it('returns null when the doc is missing', async () => {
    getIdConverter.mockResolvedValue(null);
    const { result } = renderHook(() => useRc3Glossary('p1'));
    await waitFor(() => expect(getIdConverter).toHaveBeenCalled());
    expect(result.current).toBeNull();
  });

  it('returns null and logs when the read fails', async () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    getIdConverter.mockRejectedValue(new Error('boom'));
    const { result } = renderHook(() => useRc3Glossary('p1'));
    await waitFor(() => expect(spy).toHaveBeenCalled());
    expect(result.current).toBeNull();
    spy.mockRestore();
  });

  it('refetches on project change only, and hides the old project meanwhile', async () => {
    getIdConverter.mockImplementation(async (id: string) => ({ glossary: [entity(`E_${id}`)] }));
    const { result, rerender } = renderHook(({ id }) => useRc3Glossary(id), { initialProps: { id: 'p1' } });
    await waitFor(() => expect(result.current).toEqual([entity('E_p1')]));

    rerender({ id: 'p1' });
    expect(getIdConverter).toHaveBeenCalledTimes(1);

    rerender({ id: 'p2' });
    expect(result.current).toBeNull();
    await waitFor(() => expect(result.current).toEqual([entity('E_p2')]));
    expect(getIdConverter).toHaveBeenCalledTimes(2);
  });
});
