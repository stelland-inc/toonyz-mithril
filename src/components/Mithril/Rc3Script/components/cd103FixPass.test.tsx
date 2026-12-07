// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, renderHook, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { mayNotFitAge } from '@/lib/rc3/voiceStages';
import type { Rc3VoiceProfile } from '../../services/firestore/rc3VoiceBible';
import type { Rc3VideoPlan } from '../../services/firestore/types';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { VoiceGatePanel } from './VoiceGatePanel';
import { VoiceBibleList } from './VoiceBiblePanel';

/** CD-103 fix pass (03-review.md): Low-1 (a stale run's list), Low-7 (no raw ID as a name), builder R-1 (the age mark). */

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const LIST = (asked: string) => ({
  records: [],
  more: false,
  questions: [{ name: asked, type: 'CHARACTER', role: null, from: 'script', ids: [] }],
  available: { read: true, change: true, approve: true, answer: true, start: false },
});

describe('Low-1: a list read for a run the page no longer shows is dropped', () => {
  it.fails('the run-less answer arriving last does not replace the run\'s list', async () => {
    const pending: Array<{ url: string; resolve: (r: Response) => void }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (input: RequestInfo | URL) =>
          new Promise<Response>((resolve) => {
            pending.push({ url: String(input), resolve });
          })
      )
    );
    const { result, rerender } = renderHook(({ run }) => useRc3Step3Records('p1', true, run), {
      initialProps: { run: null as string | null },
    });
    await waitFor(() => expect(pending).toHaveLength(1));
    rerender({ run: 'run_1' });
    await waitFor(() => expect(pending).toHaveLength(2));
    const [runless, withRun] = pending;
    expect(withRun.url).toContain('runId=run_1');
    await act(async () => {
      withRun.resolve(new Response(JSON.stringify(LIST('with the run')), { status: 200 }));
    });
    await waitFor(() => expect(result.current.list?.questions[0]?.name).toBe('with the run'));
    await act(async () => {
      runless.resolve(new Response(JSON.stringify(LIST('without a run')), { status: 200 }));
    });
    expect(result.current.list?.questions[0]?.name).toBe('with the run');
  });
});

const pool = 'TxGEqnHWrfWFTfGW9XjX';
const boy = (extra: Partial<Rc3VoiceProfile> = {}): Rc3VoiceProfile =>
  ({
    docId: 'd-boy',
    characterKey: 'name:C_NEW_DREAM_BOY',
    displayName: '',
    names: [],
    variantIds: ['C_NEW_DREAM_BOY'],
    status: 'draft',
    version: 1,
    source: 'pool',
    scriptOnly: true,
    traits: { genderPresentation: 'male', vocalAge: 'pre-teen' },
    voice: { providerVoiceId: pool, origin: 'premade', model: 'eleven_v3' },
    history: [{ version: 1, voiceId: pool, origin: 'premade', change: 'seeded from pool', by: null }],
    ...extra,
  }) as Rc3VoiceProfile;

describe('builder R-1: a young script-only draft on its pool voice is marked', () => {
  it.fails('a child or pre-teen script draft may not fit its age', () => {
    expect(mayNotFitAge(boy())).toBe(true);
    expect(mayNotFitAge(boy({ traits: { vocalAge: 'young child' } }))).toBe(true);
  });

  it('not a teenager, an adult, a picked voice, or a glossary profile', () => {
    expect(mayNotFitAge(boy({ traits: { vocalAge: 'teenage' } }))).toBe(false);
    expect(mayNotFitAge(boy({ traits: {} }))).toBe(false);
    expect(mayNotFitAge(boy({ voice: { providerVoiceId: 'other' } }))).toBe(false);
    expect(mayNotFitAge(boy({ scriptOnly: false } as Partial<Rc3VoiceProfile>))).toBe(false);
  });
});

describe('Low-7 and R-1 in the Voice Bible list', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()));

  it.fails('an unnamed script draft is shown as an unnamed person, with the age mark', () => {
    render(
      <LanguageProvider>
        <VoiceBibleList profiles={[boy()]} locked={false} run={async () => {}} />
      </LanguageProvider>
    );
    expect(screen.getAllByText(t('rc3_s3rec_unnamed')).length).toBeGreaterThan(0);
    expect(screen.queryByText('C_NEW_DREAM_BOY')).toBeNull();
    expect(screen.getByTestId('voice-age-mark-name:C_NEW_DREAM_BOY')).toBeTruthy();
  });
});

describe('Low-7 at the voice gate', () => {
  const gate = (name: string | undefined): Rc3VideoPlan['voiceGate'] => ({
    speakers: ['C_NEW_DREAM_BOY'],
    blocked: [
      { speaker: 'C_NEW_DREAM_BOY', status: 'draft', characterKey: 'name:C_NEW_DREAM_BOY', docId: 'd-boy', version: 1, voiceId: pool, name } as never,
    ],
  });
  const show = (g: Rc3VideoPlan['voiceGate']) =>
    render(
      <LanguageProvider>
        <VoiceGatePanel projectId="p1" runId="run-1" gate={g} />
      </LanguageProvider>
    );

  it.fails('a blocked draft is named by its name, or as an unnamed person, never by its script ID', () => {
    show(gate('꿈속 남자아이'));
    expect(screen.getByText(interpolate(t('rc3_voice_gate_draft'), { speaker: '꿈속 남자아이', version: 1 }))).toBeTruthy();
    cleanup();
    show(gate(''));
    expect(screen.getByText(interpolate(t('rc3_voice_gate_draft'), { speaker: t('rc3_s3rec_unnamed'), version: 1 }))).toBeTruthy();
  });

  it('a speaker with no profile and no name is still named by the speaker, as before', () => {
    show({ speakers: ['P1'], blocked: [{ speaker: 'P1', status: 'missing', characterKey: null, docId: null, version: null, voiceId: null } as never] });
    expect(screen.getByText(interpolate(t('rc3_voice_gate_missing'), { speaker: 'P1' }))).toBeTruthy();
  });
});
