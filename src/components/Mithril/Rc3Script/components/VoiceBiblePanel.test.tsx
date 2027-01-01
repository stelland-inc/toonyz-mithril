// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { TTS_VOICES } from '@/utils/voiceAssignment';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const mockSubscribe = vi.fn();
const mockCall = vi.fn();
const flags = { design: false, language: false };

vi.mock('../../services/firestore/rc3VoiceBible', () => ({
  subscribeToRc3VoiceBible: (...args: unknown[]) => mockSubscribe(...args),
}));

vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return {
    ...actual,
    callVoiceBible: (...args: unknown[]) => mockCall(...args),
    isRc3VoiceDesignEnabled: () => flags.design,
    isRc3VoiceLanguageEnabled: () => flags.language,
  };
});

import { VoiceBibleError } from '@/lib/rc3/rc3VoiceBible';
import { VoiceBiblePanel } from './VoiceBiblePanel';

const female = TTS_VOICES.filter((v) => v.gender === 'female');
const narin = {
  docId: 'd-narin',
  characterKey: 'name:Narin',
  displayName: 'Narin',
  role: 'main',
  status: 'draft',
  version: 2,
  voice: { providerVoiceId: female[0].id, origin: 'premade', model: 'eleven_v3' },
  traits: { genderPresentation: 'female', vocalAge: 'teenage' },
  languages: { primary: 'ko', secondary: ['en'] },
  history: [
    { version: 1, voiceId: 'x', origin: 'premade', change: 'seeded from pool', by: null },
    { version: 2, voiceId: female[0].id, origin: 'premade', change: 'picked by the PD', by: 'PD Kim' },
  ],
  designPreviews: [
    { generatedVoiceId: 'g0', url: 'https://cdn/g0.mp3' },
    { generatedVoiceId: 'g1', url: 'https://cdn/g1.mp3' },
  ],
};
const suwan = {
  docId: 'd-suwan',
  characterKey: 'master:C001',
  displayName: 'Suwan',
  status: 'approved',
  version: 1,
  approvedBy: 'PD Kim',
  voice: { providerVoiceId: 'v-designed', origin: 'designed' },
  references: [{ assetKey: 'k', url: 'https://cdn/ref.mp3', lang: 'ko', delivery: 'neutral' }],
};

const show = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }) =>
  render(
    <LanguageProvider>
      <VoiceBiblePanel projectId="p1" seriesId="s1" approver={approver} />
    </LanguageProvider>
  );

beforeEach(() => {
  flags.design = false;
  flags.language = false;
  mockSubscribe.mockReset().mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
    cb([narin, suwan]);
    return () => {};
  });
  mockCall.mockReset().mockResolvedValue({});
});
afterEach(cleanup);

describe('VoiceBiblePanel (audio V1)', () => {
  it('shows each profile with its status and version, and seeds drafts', async () => {
    mockCall.mockResolvedValue({ created: ['name:Eunho'] });
    show();
    expect(mockSubscribe).toHaveBeenCalledWith('p1', 's1', expect.any(Function));
    expect(screen.getByTestId('voice-status-name:Narin').textContent).toBe(
      interpolate(t('rc3_voice_bible_draft'), { version: 2 })
    );
    expect(screen.getByTestId('voice-status-master:C001').textContent).toBe(
      interpolate(t('rc3_voice_bible_approved'), { version: 1 })
    );
    expect(screen.getByTestId('voice-bible-counts').textContent).toBe(
      interpolate(t('rc3_voice_bible_counts'), { approved: 1, total: 2 })
    );
    // A designed voice is not in the premade list, so it is named as designed.
    expect((screen.getByTestId('voice-select-master:C001') as HTMLSelectElement).selectedOptions[0].textContent).toBe(
      t('rc3_voice_bible_designed_voice')
    );
    expect(screen.queryByTestId('voice-approve-master:C001')).toBeNull();
    fireEvent.click(screen.getByTestId('voice-bible-seed'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('seed', { projectId: 'p1' }));
    expect(await screen.findByText(interpolate(t('rc3_voice_bible_seeded'), { count: 1 }))).toBeTruthy();
  });

  it('sends a voice pick and an approval, and explains a shared voice', async () => {
    show();
    fireEvent.change(screen.getByTestId('voice-select-name:Narin'), { target: { value: female[1].id } });
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('voice', { projectId: 'p1', docId: 'd-narin', voiceId: female[1].id })
    );
    mockCall.mockRejectedValueOnce(new VoiceBibleError('Suwan already speaks with this voice', 'shared_voice'));
    fireEvent.click(screen.getByTestId('voice-approve-name:Narin'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('approve', { projectId: 'p1', docId: 'd-narin' }));
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc3_voice_bible_shared_voice'));
  });

  it.each([
    ['child_needs_designed_voice', 'rc3_voice_bible_child_voice'],
    ['design_blocked', 'rc3_voice_bible_design_blocked'],
    ['voice_limit', 'rc3_voice_bible_voice_limit'],
  ] as const)('explains the voice service refusal %s in plain words', async (code, key) => {
    show();
    mockCall.mockRejectedValueOnce(new VoiceBibleError('refused', code));
    fireEvent.click(screen.getByTestId('voice-approve-name:Narin'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('approve', { projectId: 'p1', docId: 'd-narin' }));
    expect((await screen.findByRole('alert')).textContent).toBe(t(key));
  });

  it('saves traits with the primary language and lists the history newest first', async () => {
    show();
    fireEvent.change(screen.getByTestId('voice-trait-name:Narin-pitch'), { target: { value: 'mid-high' } });
    fireEvent.change(screen.getByTestId('voice-language-name:Narin'), { target: { value: 'en' } });
    fireEvent.change(screen.getByTestId('voice-expressiveness-name:Narin'), { target: { value: 'creative' } });
    fireEvent.click(screen.getByTestId('voice-traits-save-name:Narin'));
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('traits', {
        projectId: 'p1',
        docId: 'd-narin',
        traits: { genderPresentation: 'female', vocalAge: 'teenage', pitch: 'mid-high' },
        languages: { primary: 'en', secondary: ['en'] },
        expressiveness: 'creative',
      })
    );
    const history = screen.getByTestId('voice-history-name:Narin').querySelectorAll('li');
    expect(history[0].textContent).toBe(
      interpolate(t('rc3_voice_bible_history_entry'), { version: 2, origin: 'premade', change: 'picked by the PD', by: 'PD Kim' })
    );
  });

  it('offers Voice Design only with its gate, and picks a preview', async () => {
    show();
    expect(screen.queryByTestId('voice-design-name:Narin')).toBeNull();
    cleanup();
    flags.design = true;
    show();
    fireEvent.change(screen.getByTestId('voice-design-text-name:Narin'), { target: { value: 'hello' } });
    fireEvent.click(screen.getByTestId('voice-design-run-name:Narin'));
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('design', { projectId: 'p1', docId: 'd-narin', previewText: 'hello' })
    );
    fireEvent.click(screen.getByTestId('voice-design-pick-g1'));
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('pick', { projectId: 'p1', docId: 'd-narin', generatedVoiceId: 'g1' })
    );
  });

  it('sets a voice per language and makes and approves reference samples, with the language gate (audio V3)', async () => {
    show();
    expect(screen.queryByTestId('voice-languages-name:Narin')).toBeNull();
    cleanup();
    flags.language = true;
    mockSubscribe.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([{ ...narin, references: [{ assetKey: 'ref-en', url: 'https://cdn/ref.mp3', lang: 'en', delivery: 'neutral' }] }]);
      return () => {};
    });
    show();
    fireEvent.change(screen.getByTestId('voice-language-voice-name:Narin-en'), { target: { value: female[1].id } });
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('voice', { projectId: 'p1', docId: 'd-narin', voiceId: female[1].id, lang: 'en' })
    );
    const make = screen.getByTestId('voice-sample-make-name:Narin') as HTMLButtonElement;
    expect(make.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('voice-sample-lang-name:Narin'), { target: { value: 'en' } });
    fireEvent.change(screen.getByTestId('voice-sample-text-name:Narin'), { target: { value: 'Hello, I am Narin.' } });
    fireEvent.click(make);
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('reference', {
        projectId: 'p1', docId: 'd-narin', lang: 'en', text: 'Hello, I am Narin.',
      })
    );
    fireEvent.click(screen.getByTestId('voice-reference-approve-ref-en'));
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('referenceApprove', { projectId: 'p1', docId: 'd-narin', assetKey: 'ref-en' })
    );
  });

  it('is read-only without an approver', () => {
    show(null);
    expect((screen.getByTestId('voice-bible-seed') as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId('voice-select-name:Narin') as HTMLSelectElement).disabled).toBe(true);
    expect((screen.getByTestId('voice-approve-name:Narin') as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('VoiceBiblePanel: a voice per age (VS)', () => {
  const base = {
    docId: 'd-hana', characterKey: 'name:Hana', displayName: 'Hana', role: 'main', status: 'draft', version: 1,
    voice: { providerVoiceId: female[0].id, origin: 'premade', model: 'eleven_v3' },
    variantIds: ['C_HANA_CHILD', 'C_HANA_PRESENT', 'C_HANA_CHILD_DREAM'],
  };
  const child = {
    docId: 'd-hana-child', characterKey: 'name:Hana#age:pre_teen', baseKey: 'name:Hana', stage: 'pre_teen',
    displayName: 'Hana', role: 'main', status: 'draft', version: 1, source: 'pool',
    voice: { providerVoiceId: female[1].id, origin: 'premade', model: 'eleven_v3' },
    history: [{ version: 1, voiceId: female[1].id, origin: 'premade', change: 'seeded from pool', by: null }],
    variantIds: ['C_HANA_CHILD_DREAM'],
  };
  const adult = {
    docId: 'd-hana-adult', characterKey: 'name:Hana#age:young_adult', baseKey: 'name:Hana', stage: 'young_adult',
    displayName: 'Hana', role: 'main', status: 'approved', version: 1, source: 'pool', approvedBy: 'PD Kim',
    voice: { providerVoiceId: female[2].id, origin: 'premade', model: 'eleven_v3' },
    history: [{ version: 1, voiceId: female[2].id, origin: 'premade', change: 'seeded from pool', by: null }],
    variantIds: ['C_HANA_PRESENT'],
  };

  beforeEach(() => {
    mockSubscribe.mockReset().mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([base, adult, child, suwan]);
      return () => {};
    });
  });

  it('shows one card per character with a row per age, youngest first, and the unknown age last', () => {
    show();
    const card = screen.getByTestId('voice-character-name:Hana');
    const names = Array.from(card.querySelectorAll('[data-testid^="voice-row-name-"]')).map((n) => n.textContent);
    expect(names).toEqual([t('rc3_voice_stage_pre_teen'), t('rc3_voice_stage_young_adult'), t('rc3_voice_stage_unknown')]);
    expect(screen.getByTestId('voice-character-counts-name:Hana').textContent).toBe(
      interpolate(t('rc3_voice_bible_counts'), { approved: 1, total: 3 })
    );
    // Each age is approved on its own.
    expect(screen.getByTestId('voice-approve-name:Hana#age:pre_teen')).toBeTruthy();
    expect(screen.queryByTestId('voice-approve-name:Hana#age:young_adult')).toBeNull();
    // A character with one profile still shows as before, outside any age card.
    expect(screen.queryByTestId('voice-character-master:C001')).toBeNull();
    expect(screen.getByTestId('voice-profile-master:C001')).toBeTruthy();
  });

  it('marks a young age still on its pool voice, and folds the unknown ids', () => {
    show();
    expect(screen.getByTestId('voice-age-mark-name:Hana#age:pre_teen').textContent).toBe(t('rc3_voice_stage_fit'));
    expect(screen.queryByTestId('voice-age-mark-name:Hana#age:young_adult')).toBeNull();
    expect(screen.queryByTestId('voice-age-mark-name:Hana')).toBeNull();
    // The ids are technical: folded (closed) by default, and only the id no age speaks for.
    const fold = screen.getByRole('button', { name: new RegExp(t('rc3_state_review_details')) });
    expect(fold.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(fold);
    expect(fold.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByTestId('voice-unknown-ids-name:Hana').textContent).toBe('C_HANA_CHILD');
  });

  it('as the series section, takes the given profiles and leaves out the ones the cards show (VC)', () => {
    mockSubscribe.mockClear();
    render(
      <LanguageProvider>
        <VoiceBiblePanel
          projectId="p1"
          seriesId="s1"
          approver={{ id: 'u1', name: 'PD Kim' }}
          profiles={[base, adult, child, suwan] as never}
          hidden={new Set(['d-hana-child', 'd-hana-adult', 'd-suwan'])}
        />
      </LanguageProvider>
    );
    expect(mockSubscribe).not.toHaveBeenCalled();
    expect(screen.getByTestId('voice-bible-on-cards').textContent).toBe(t('rc3_voice_cards_note'));
    expect(screen.queryByTestId('voice-profile-master:C001')).toBeNull();
    expect(screen.queryByTestId('voice-profile-name:Hana#age:pre_teen')).toBeNull();
    // Hana's unknown-age row stays, still labelled as such inside her card.
    expect(screen.getByTestId('voice-row-name-name:Hana').textContent).toBe(t('rc3_voice_stage_unknown'));
    expect(screen.getByTestId('voice-bible-counts').textContent).toBe(
      interpolate(t('rc3_voice_bible_counts'), { approved: 2, total: 4 })
    );
  });

  it('acts on the age’s own profile', async () => {
    show();
    fireEvent.click(screen.getByTestId('voice-approve-name:Hana#age:pre_teen'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('approve', { projectId: 'p1', docId: 'd-hana-child' }));
  });
});

describe('an old voice that is no longer offered (owner 2026-12-31)', () => {
  const DREW = '29vD33N1CtxCmqQRPOHJ';
  const old = { ...narin, voice: { ...narin.voice, providerVoiceId: DREW } };
  const list = (profile: unknown) =>
    mockSubscribe.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([profile]);
      return () => {};
    });

  it('is named, marked and not approvable; picking a listed voice sends it', async () => {
    list(old);
    show();
    const select = screen.getByTestId('voice-select-name:Narin') as HTMLSelectElement;
    expect(select.value).toBe(DREW);
    expect(select.selectedOptions[0].textContent).toBe(interpolate(t('rc3_voice_retired_option'), { name: 'Drew' }));
    expect(screen.getByTestId('voice-retired-name:Narin').textContent).toBe(t('rc3_voice_retired_note'));
    expect((screen.getByTestId('voice-approve-name:Narin') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(select, { target: { value: female[1].id } });
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('voice', { projectId: 'p1', docId: 'd-narin', voiceId: female[1].id })
    );
  });

  it('marks an approved profile and one language\'s own voice too', () => {
    list({ ...old, status: 'approved', approvedBy: 'PD Kim' });
    show();
    expect(screen.getByTestId('voice-retired-name:Narin')).toBeTruthy();
    cleanup();
    list({ ...narin, languageVoices: { en: { voiceId: DREW } } });
    show();
    expect(screen.getByTestId('voice-retired-name:Narin')).toBeTruthy();
  });

  it('a listed voice has no mark and is shown with its age group; the old ones are never offered', () => {
    list(narin);
    show();
    const select = screen.getByTestId('voice-select-name:Narin') as HTMLSelectElement;
    expect(screen.queryByTestId('voice-retired-name:Narin')).toBeNull();
    expect(select.selectedOptions[0].textContent).toBe(`${female[0].name} · ${t('rc3_voice_group_young')}`);
    expect(Array.from(select.options).map((o) => o.value)).not.toContain(DREW);
  });
});
