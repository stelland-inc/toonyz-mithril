// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean glossary names, and approved Korean UI strings pinned on purpose */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { TTS_VOICES } from '@/utils/voiceAssignment';

/**
 * Step 3 raw-ID follow-up, owner decision Q8 (plan STEP3_RAW_ID_FOLLOWUP_PLAN_2026-11-26, group I): on Step 3's voice
 * and place panels, I1 (the card's name on its voice row), I2 (a voice not in the list by a word, never its ID), I4
 * (language names, not codes) and I10 (the translated placeholder). Display only: every option keeps its value, and
 * what a choice sends is what it sent before.
 */

const mockSubscribeBible = vi.fn();
const mockSubscribeLexicon = vi.fn();
const mockCall = vi.fn();
const mockSubscribeCast = vi.fn();
const mockSetCast = vi.fn();
const callRc3World = vi.fn();
const flags = { language: false };

vi.mock('../../services/firestore/rc3VoiceBible', () => ({
  subscribeToRc3VoiceBible: (...args: unknown[]) => mockSubscribeBible(...args),
  subscribeToRc3Lexicon: (...args: unknown[]) => mockSubscribeLexicon(...args),
}));
vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return {
    ...actual,
    callVoiceBible: (...args: unknown[]) => mockCall(...args),
    isRc3VoiceDesignEnabled: () => false,
    isRc3VoiceLanguageEnabled: () => flags.language,
  };
});
vi.mock('../../services/firestore/rc3VoiceCast', () => ({
  subscribeToRc3VoiceCast: (...args: unknown[]) => mockSubscribeCast(...args),
  setRc3CastVoice: (...args: unknown[]) => mockSetCast(...args),
}));
vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import { BackgroundViewsPanel } from './BackgroundViewsPanel';
import { CharacterVoice } from './CharacterVoice';
import { PronunciationPanel } from './PronunciationPanel';
import { VoiceBiblePanel } from './VoiceBiblePanel';
import { VoiceCastPanel } from './VoiceCastPanel';

type Lang = 'ko' | 'en';
const t = (key: Parameters<typeof translate>[0], lang: Lang = 'ko') => translate(key, lang);
const ID_PATTERN = /\b[CILP]_[A-Z0-9_]+\b/;
const female = TTS_VOICES.filter((v) => v.gender === 'female');
const male = TTS_VOICES.filter((v) => v.gender === 'male');
const UNLISTED = 'v-unlisted-21m00Tcm4TlvDq8ikWAM';

const profile = (over: Record<string, unknown> = {}) => ({
  docId: 'd-narin',
  characterKey: 'name:C_NARIN_PRETEEN',
  // The backend's fallback when the glossary has no name: the variant ID itself.
  displayName: 'C_NARIN_PRETEEN',
  status: 'draft',
  version: 2,
  voice: { providerVoiceId: female[0].id, origin: 'premade', model: 'eleven_v3' },
  traits: { genderPresentation: 'female' },
  languages: { primary: 'ko', secondary: ['en'] },
  ...over,
});

const approver = { id: 'u1', name: 'PD Kim' };
const wrap = (node: React.ReactNode, lang: Lang) => {
  window.localStorage.setItem('language_override', lang);
  return render(<LanguageProvider>{node}</LanguageProvider>);
};

beforeEach(() => {
  flags.language = false;
  window.localStorage.clear();
  mockCall.mockReset().mockResolvedValue({});
  mockSubscribeBible.mockReset();
  mockSubscribeLexicon.mockReset();
  mockSubscribeCast.mockReset();
  mockSetCast.mockReset().mockResolvedValue(undefined);
  callRc3World.mockReset();
  vi.stubEnv('NEXT_PUBLIC_RC3_ZONE_VIEWS_ENABLED', 'true');
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe('I1: a card names its voice row by the card name', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) the row and the voice select carry the card name, never the stored ID; without it, as before`, () => {
      const name = lang === 'ko' ? '나린 (초등학생 무렵)' : '나린 (pre-teen)';
      wrap(<CharacterVoice projectId="p1" rowId="C_NARIN_PRETEEN" name={name} profile={profile() as never} sharedNames={[]} approver={approver} />, lang);
      expect(screen.getByTestId('voice-row-name-name:C_NARIN_PRETEEN').textContent).toBe(name);
      expect(screen.getByTestId('voice-select-name:C_NARIN_PRETEEN').getAttribute('aria-label')).toBe(name);
      expect(screen.getByTestId('character-voice-C_NARIN_PRETEEN').textContent).not.toMatch(ID_PATTERN);
      cleanup();
      // No name given (the series section): the stored name, exactly as before.
      wrap(<CharacterVoice projectId="p1" rowId="C_NARIN_PRETEEN" profile={profile() as never} sharedNames={[]} approver={approver} />, lang);
      expect(screen.getByTestId('voice-row-name-name:C_NARIN_PRETEEN').textContent).toBe('C_NARIN_PRETEEN');
    });
  }

  it('a profile with an age stage keeps its age word as the row name (unchanged); the select names card and age', () => {
    wrap(
      <CharacterVoice projectId="p1" rowId="C_NARIN_PRETEEN" name="나린 (초등학생 무렵)" profile={profile({ stage: 'pre_teen' }) as never} sharedNames={[]} approver={approver} />,
      'ko'
    );
    expect(screen.getByTestId('voice-row-name-name:C_NARIN_PRETEEN').textContent).toBe(t('rc3_voice_stage_pre_teen'));
    expect(screen.getByTestId('voice-select-name:C_NARIN_PRETEEN').getAttribute('aria-label')).toBe(
      `나린 (초등학생 무렵) · ${t('rc3_voice_stage_pre_teen')}`
    );
  });
});

describe('I1: the series voice section keeps the stored name (review L4)', () => {
  it('a profile no card shows is named by its displayName, as before', () => {
    mockSubscribeBible.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([profile({ displayName: 'Narin', characterKey: 'name:Narin' })]);
      return () => {};
    });
    wrap(<VoiceBiblePanel projectId="p1" seriesId="s1" approver={approver} />, 'ko');
    expect(screen.getByTestId('voice-row-name-name:Narin').textContent).toBe('Narin');
    expect(screen.getByTestId('voice-select-name:Narin').getAttribute('aria-label')).toBe('Narin');
  });
});

describe('I2: a voice not in the list is named by a word, and keeps its ID as the value', () => {
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) Voice Bible: the option reads the word, its value is the voice ID, and a choice sends what it sent before`, async () => {
      mockSubscribeBible.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
        cb([profile({ voice: { providerVoiceId: UNLISTED, origin: 'premade' } })]);
        return () => {};
      });
      wrap(<VoiceBiblePanel projectId="p1" seriesId="s1" approver={approver} />, lang);
      const select = screen.getByTestId('voice-select-name:C_NARIN_PRETEEN') as HTMLSelectElement;
      const unlisted = Array.from(select.options).find((o) => o.value === UNLISTED)!;
      expect(unlisted.textContent).toBe(t('rc3_voice_unlisted', lang));
      expect(select.value).toBe(UNLISTED);
      for (const option of Array.from(select.options)) expect(option.textContent).not.toContain(UNLISTED);
      fireEvent.change(select, { target: { value: female[1].id } });
      await waitFor(() => expect(mockCall).toHaveBeenCalledWith('voice', { projectId: 'p1', docId: 'd-narin', voiceId: female[1].id }));
    });
  }

  it('Voice Bible: a per-language voice not in the list reads the word too; its value is the ID', () => {
    flags.language = true;
    mockSubscribeBible.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([profile({ languageVoices: { en: { voiceId: UNLISTED } } })]);
      return () => {};
    });
    wrap(<VoiceBiblePanel projectId="p1" seriesId="s1" approver={approver} />, 'ko');
    const select = screen.getByTestId('voice-language-voice-name:C_NARIN_PRETEEN-en') as HTMLSelectElement;
    const own = Array.from(select.options).find((o) => o.value === UNLISTED)!;
    expect(own.textContent).toBe(t('rc3_voice_unlisted'));
    expect(select.value).toBe(UNLISTED);
  });

  it('Voice cast (Voice Bible off): the unlisted option reads the word; a pick saves the same voice ID as before', async () => {
    mockSubscribeCast.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([{ key: 'k1', identity: 'Eunho', voiceId: UNLISTED, gender: 'male' }]);
      return () => {};
    });
    wrap(<VoiceCastPanel projectId="p1" seriesId="s1" approver={approver} />, 'ko');
    const select = screen.getByTestId('voice-cast-Eunho') as HTMLSelectElement;
    const unlisted = Array.from(select.options).find((o) => o.value === UNLISTED)!;
    expect(unlisted.textContent).toBe(t('rc3_voice_unlisted'));
    fireEvent.change(select, { target: { value: male[1].id } });
    await waitFor(() => expect(mockSetCast).toHaveBeenCalledWith('p1', 's1', 'Eunho', male[1].id, 'PD Kim'));
  });
});

describe('I4: voice languages by name; every value stays the code', () => {
  const NAMES: Record<Lang, string[]> = { ko: ['한국어', '영어', '일본어', '중국어'], en: ['Korean', 'English', 'Japanese', 'Chinese'] };
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) primary language, sample language, the per-language voice label and the reference line`, async () => {
      flags.language = true;
      mockSubscribeBible.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
        cb([profile({ references: [{ assetKey: 'ref-ko', url: 'https://cdn/ref.mp3', lang: 'ko', delivery: 'neutral' }] })]);
        return () => {};
      });
      wrap(<VoiceBiblePanel projectId="p1" seriesId="s1" approver={approver} />, lang);
      const primary = screen.getByTestId('voice-language-name:C_NARIN_PRETEEN') as HTMLSelectElement;
      expect(Array.from(primary.options).map((o) => o.value)).toEqual(['ko', 'en', 'ja', 'zh']);
      expect(Array.from(primary.options).map((o) => o.textContent)).toEqual(NAMES[lang]);
      const sample = screen.getByTestId('voice-sample-lang-name:C_NARIN_PRETEEN') as HTMLSelectElement;
      expect(Array.from(sample.options).map((o) => [o.value, o.textContent])).toEqual([
        ['ko', NAMES[lang][0]],
        ['en', NAMES[lang][1]],
      ]);
      const languages = screen.getByTestId('voice-languages-name:C_NARIN_PRETEEN');
      expect(languages.textContent).toContain(interpolate(t('rc3_voice_bible_language_voice', lang), { lang: NAMES[lang][1] }));
      expect(languages.textContent).not.toContain(interpolate(t('rc3_voice_bible_language_voice', lang), { lang: 'en' }));
      // The reference line names its language; "neutral", the only delivery the backend writes, is not shown.
      const page = document.body.textContent ?? '';
      expect(page).not.toContain('ko · neutral');
      expect(page).not.toContain('neutral');
      // A choice sends the code, as before.
      fireEvent.change(sample, { target: { value: 'en' } });
      fireEvent.change(screen.getByTestId('voice-sample-text-name:C_NARIN_PRETEEN'), { target: { value: 'Hello, I am Narin.' } });
      fireEvent.click(screen.getByTestId('voice-sample-make-name:C_NARIN_PRETEEN'));
      await waitFor(() =>
        expect(mockCall).toHaveBeenCalledWith('reference', { projectId: 'p1', docId: 'd-narin', lang: 'en', text: 'Hello, I am Narin.' })
      );
    });
  }

  it('pronunciation terms: the language options read names; values stay the codes', () => {
    mockSubscribeLexicon.mockImplementation((_p: string, _s: string | null, cb: (l: unknown) => void) => {
      cb({ version: 1, terms: [{ term: 'Eunho', lang: 'en', alias: null, ipa: null, source: 'pd' }] });
      return () => {};
    });
    wrap(<PronunciationPanel projectId="p1" seriesId="s1" approver={approver} />, 'ko');
    const select = screen.getAllByLabelText(t('rc3_voice_trait_language'))[0] as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value)).toEqual(['ko', 'en', 'ja', 'zh']);
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(['한국어', '영어', '일본어', '중국어']);
    expect(select.value).toBe('en');
  });
});

describe('I10: the new-view form placeholder is translated', () => {
  // Owner correction of F-1 (2026-11-26): the Korean placeholder says to write in English, as the panel's note does, and
  // gives the English example; the English placeholder is the example itself. Display only: the box stays empty.
  const PLACEHOLDER: Record<Lang, string> = {
    ko: '영어로 입력하세요 (예: The hallway outside the apartment door)',
    en: 'The hallway outside the apartment door',
  };
  for (const lang of ['ko', 'en'] as const) {
    it(`(${lang}) reads exactly the approved text; the box's value stays empty`, async () => {
      callRc3World.mockResolvedValue({ backgroundId: 'bg1', mediumImageRef: 'https://cdn/m.webp', costUsd: 0.039, views: [] });
      wrap(<BackgroundViewsPanel projectId="p1" backgroundId="bg1" />, lang);
      const box = (await screen.findByTestId('bg-view-new-description')) as HTMLTextAreaElement;
      expect(box.getAttribute('placeholder')).toBe(PLACEHOLDER[lang]);
      expect(box.getAttribute('placeholder')).toBe(t('rc3_bg_views_description_placeholder', lang));
      expect(box.value).toBe('');
    });
  }

  it('a drawn view sends the description typed, never the placeholder', async () => {
    callRc3World.mockResolvedValue({ backgroundId: 'bg1', mediumImageRef: 'https://cdn/m.webp', costUsd: 0.039, views: [] });
    wrap(<BackgroundViewsPanel projectId="p1" backgroundId="bg1" />, 'ko');
    fireEvent.change(await screen.findByTestId('bg-view-new-name'), { target: { value: 'stairwell' } });
    fireEvent.change(screen.getByTestId('bg-view-new-description'), { target: { value: 'The stairwell outside the flat' } });
    fireEvent.click(screen.getByTestId('bg-view-new-draw'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('backgroundViews', expect.objectContaining({ decision: 'draw', description: 'The stairwell outside the flat' }))
    );
    expect(JSON.stringify(callRc3World.mock.calls)).not.toContain(PLACEHOLDER.ko);
    // Not even the placeholder's Korean instruction word reaches the request.
    expect(JSON.stringify(callRc3World.mock.calls)).not.toContain('영어로');
  });
});
