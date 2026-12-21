// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { revealWhenReady } from './fixTarget';
import { useFixReveal } from './useFixReveal';

it('opens the item once its rows have loaded, and only once', async () => {
  const opened = vi.fn();
  const { rerender } = renderHook(
    ({ rows }: { rows: string[] }) =>
      useFixReveal((id) => {
        if (!rows.includes(id)) return false;
        opened(id);
      }),
    { initialProps: { rows: [] as string[] } }
  );
  document.body.innerHTML = '<div data-fix-also="clip:failed" tabindex="-1"></div>';
  await act(async () => void (await revealWhenReady('clip:failed', 300, () => true)));
  expect(opened).not.toHaveBeenCalled();
  rerender({ rows: ['clip:failed'] });
  rerender({ rows: ['clip:failed'] });
  expect(opened.mock.calls).toEqual([['clip:failed']]);
});
