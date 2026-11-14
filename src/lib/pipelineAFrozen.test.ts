import { afterEach, describe, expect, it, vi } from 'vitest';
import { getAvailableProjectTypes } from '@/components/Mithril/config/projectTypes';
import { PIPELINE_A_TYPES } from './pipelineAFrozen';

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('Pipeline A frozen (audit P3.3)', () => {
  it('keeps the picker as it is by default', () => {
    expect(getAvailableProjectTypes()).toContain('webnovel-trailer');
  });

  it('stops offering Pipeline A types when frozen and RC3 is off', () => {
    vi.stubEnv('NEXT_PUBLIC_PIPELINE_A_FROZEN', 'true');
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'false');
    const types = getAvailableProjectTypes();
    for (const type of PIPELINE_A_TYPES) expect(types).not.toContain(type);
    expect(types).toContain('manga-to-video');
  });

  it('keeps them when RC3 is on, since creating one makes an RC3 project', () => {
    vi.stubEnv('NEXT_PUBLIC_PIPELINE_A_FROZEN', 'true');
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    expect(getAvailableProjectTypes()).toContain('webnovel-trailer');
  });
});
