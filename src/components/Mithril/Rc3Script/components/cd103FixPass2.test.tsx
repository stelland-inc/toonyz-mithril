// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { mayNotFitAge } from '@/lib/rc3/voiceStages';
import type { Rc3VoiceProfile } from '../../services/firestore/rc3VoiceBible';
import { VoiceBibleList } from './VoiceBiblePanel';

/** CD-103 second fix pass (05-spot-check.md): FP-Low-2 (teenagers marked too), FP-High-1 (the "may be the same" flag). */

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
beforeEach(() => vi.stubGlobal('fetch', vi.fn()));

const pool = 'TxGEqnHWrfWFTfGW9XjX';
const draft = (extra: Record<string, unknown> = {}): Rc3VoiceProfile =>
  ({
    docId: 'd-s2',
    characterKey: 'name:C_SOLDIER_2',
    displayName: 'Soldier',
    names: ['Soldier'],
    variantIds: ['C_SOLDIER_2'],
    status: 'draft',
    version: 1,
    source: 'pool',
    scriptOnly: true,
    traits: { genderPresentation: 'male' },
    voice: { providerVoiceId: pool, origin: 'premade', model: 'eleven_v3' },
    history: [{ version: 1, voiceId: pool, origin: 'premade', change: 'seeded from pool', by: null }],
    ...extra,
  }) as Rc3VoiceProfile;

describe('FP-Low-2: a teenage script draft on its pool voice is marked, as a teenager stage is (VS-9)', () => {
  it.fails('teenage', () => {
    expect(mayNotFitAge(draft({ traits: { vocalAge: 'teenage' } }))).toBe(true);
  });
});

describe('FP-High-1: a script draft that may be a known person says so', () => {
  it.fails('the flag names who it may be, in plain words', () => {
    render(
      <LanguageProvider>
        <VoiceBibleList profiles={[draft({ mayBeSameAs: ['Soldier'] })]} locked={false} run={async () => {}} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('voice-same-as-name:C_SOLDIER_2').textContent).toContain('Soldier');
  });

  it('no flag, no line', () => {
    render(
      <LanguageProvider>
        <VoiceBibleList profiles={[draft()]} locked={false} run={async () => {}} />
      </LanguageProvider>
    );
    expect(screen.queryByTestId('voice-same-as-name:C_SOLDIER_2')).toBeNull();
  });
});
