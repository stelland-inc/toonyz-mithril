import { describe, expect, it } from 'vitest';
import type { Rc3VoiceProfile } from '../../services/firestore/rc3VoiceBible';
import { rc3VoiceChange } from './voiceVersion';

const profile = (extra: Partial<Rc3VoiceProfile> = {}): Rc3VoiceProfile => ({
  docId: 'vb1',
  characterKey: 'master:C_A',
  displayName: 'Narin',
  status: 'approved',
  version: 2,
  voice: { providerVoiceId: 'v2', expressiveness: 'robust' },
  ...extra,
});

const spoken = (version: number | null, extra: Record<string, unknown> = {}) => ({
  speaker: 'C_A',
  voiceId: 'v1',
  profile: { key: 'master:C_A', docId: 'vb1', version, expressiveness: 'robust', ...extra },
});

describe('rc3VoiceChange (owner decision R3)', () => {
  it('is null when the clip was spoken with the voice the Voice Bible has now', () => {
    expect(rc3VoiceChange(spoken(2), [profile()])).toBeNull();
  });

  it('names a newer version, by the profile document', () => {
    expect(rc3VoiceChange(spoken(1), [profile()])).toEqual({
      name: 'Narin', was: 1, now: 2, versionChanged: true, settingsChanged: false, approved: true,
    });
  });

  it('finds the profile by its character key when the document is not the one recorded', () => {
    const moved = profile({ docId: 'vb9' });
    expect(rc3VoiceChange(spoken(1), [moved])?.now).toBe(2);
    expect(rc3VoiceChange(spoken(1, { docId: null }), [moved])?.versionChanged).toBe(true);
  });

  it('tells a changed expressiveness, which changes the sound without a new version', () => {
    expect(rc3VoiceChange(spoken(2), [profile({ voice: { expressiveness: 'creative' } })])).toMatchObject({
      versionChanged: false, settingsChanged: true,
    });
    // A clip recorded before expressiveness was written down is not compared on it.
    const older = { speaker: 'C_A', profile: { docId: 'vb1', version: 2 } };
    expect(rc3VoiceChange(older, [profile({ voice: { expressiveness: 'creative' } })])).toBeNull();
  });

  it('says whether the newer voice is approved yet', () => {
    expect(rc3VoiceChange(spoken(1), [profile({ status: 'draft' })])?.approved).toBe(false);
  });

  it('is null when nothing can be told: no record, no version, or no such profile', () => {
    expect(rc3VoiceChange(null, [profile()])).toBeNull();
    expect(rc3VoiceChange({ speaker: 'C_A', voiceId: 'v1' }, [profile()])).toBeNull();
    expect(rc3VoiceChange(spoken(null), [profile()])).toBeNull();
    expect(rc3VoiceChange(spoken(1), [])).toBeNull();
    expect(rc3VoiceChange(spoken(1, { docId: 'gone', key: 'gone' }), [profile()])).toBeNull();
  });

  it('falls back to the speaker, then the key, for the name', () => {
    expect(rc3VoiceChange(spoken(1), [profile({ displayName: '' })])?.name).toBe('C_A');
    expect(rc3VoiceChange({ profile: { docId: 'vb1', version: 1 } }, [profile({ displayName: '' })])?.name).toBe(
      'master:C_A'
    );
  });
});
