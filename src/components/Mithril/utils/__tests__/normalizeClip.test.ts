import { describe, expect, it } from 'vitest';

import { normalizeClip } from '../normalizeClip';

describe('normalizeClip', () => {
  it('passes speaker and glossaryIdLeaks through (#938)', () => {
    const clip = normalizeClip({
      story: 's',
      speaker: 'C_SUWAN_PRESENT',
      glossaryIdLeaks: { dialogue: ['C_TAESEOP_PRESENT_POLICE'] },
    });
    expect(clip.speaker).toBe('C_SUWAN_PRESENT');
    expect(clip.glossaryIdLeaks).toEqual({ dialogue: ['C_TAESEOP_PRESENT_POLICE'] });
  });

  it('leaves them undefined on clips generated before #938', () => {
    const clip = normalizeClip({ story: 's', speaker: '' });
    expect(clip.speaker).toBeUndefined();
    expect(clip.glossaryIdLeaks).toBeUndefined();
  });
});
