import { afterEach, describe, expect, it, vi } from 'vitest';
import { ProjectDeletionUnavailableError } from '@/lib/projectDeletion';
import { clearAllProjectFiles, copyAllProjectFiles } from '../images';

describe('clearAllProjectFiles while project deletion is unavailable (D-4)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('throws before sending any request', async () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    await expect(clearAllProjectFiles('p1')).rejects.toBeInstanceOf(ProjectDeletionUnavailableError);
    expect(fetch).not.toHaveBeenCalled();
  });

  it('leaves copying files alone', async () => {
    const fetch = vi.fn(async () => ({ json: async () => ({ success: true, copiedCount: 2 }) }));
    vi.stubGlobal('fetch', fetch);
    await expect(copyAllProjectFiles('p1', 'p2')).resolves.toBe(2);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
