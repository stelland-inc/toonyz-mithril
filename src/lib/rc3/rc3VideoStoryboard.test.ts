import { describe, expect, it } from 'vitest';
import { isVideoStoryboardProject } from './rc3VideoStoryboard';
import type { Rc3ServerConfig } from './useRc3Config';

describe('isVideoStoryboardProject', () => {
  const on = { videoStoryboard: true } as Rc3ServerConfig;

  it('needs both switches', () => {
    expect(isVideoStoryboardProject({ videoStoryboard: true }, on)).toBe(true);
    expect(isVideoStoryboardProject({ videoStoryboard: true }, {} as Rc3ServerConfig)).toBe(false);
    expect(isVideoStoryboardProject({ videoStoryboard: true }, null)).toBe(false);
    expect(isVideoStoryboardProject({}, on)).toBe(false);
    expect(isVideoStoryboardProject(null, on)).toBe(false);
  });
});
