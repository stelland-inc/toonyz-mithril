import { describe, expect, it } from 'vitest';

import { rc3VoiceImpact } from './voiceImpact';

const clip = (voice: unknown, lipsyncStatus?: string) => ({ lipsyncVoice: voice, lipsyncStatus }) as never;

describe('rc3VoiceImpact', () => {
  it('counts the clips that speak the character in another voice, split by lip-sync', () => {
    const clips = [
      clip({ speaker: 'C_A', voiceId: 'v1' }, 'applied'),
      clip([{ speaker: 'C_A', voiceId: 'v1' }, { speaker: 'C_B', voiceId: 'v2' }], 'fallback'),
      clip({ speaker: 'C_A', voiceId: 'v9' }, 'applied'), // already in the new voice
      clip({ speaker: 'C_B', voiceId: 'v2' }, 'applied'), // another character
      clip(null), // silent clip
      clip(undefined), // no record
    ];
    expect(rc3VoiceImpact(clips, 'C_A', 'v9')).toEqual({ total: 2, lipsync: 1, mux: 1 });
  });

  it('is empty without clips', () => {
    expect(rc3VoiceImpact([], 'C_A', 'v9')).toEqual({ total: 0, lipsync: 0, mux: 0 });
  });
});
