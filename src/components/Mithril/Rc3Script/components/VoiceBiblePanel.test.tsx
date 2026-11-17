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
