// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { FakeStep3Store, ageState, fact, person } from '../utils/step3RecordsFake.testkit';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * PV12-F1: an outfit that says something is carried gets a quiet note, in plain words, that a carried thing can change
 * hands during a scene and is better kept as its own accessory. It blocks nothing and offers no button. On the real
 * hook and API client, against the fake of the K-2 routes.
 */

type Lang = 'ko' | 'en';
const NOTE = 'rc3_s3rec_outfit_carries' as TranslationKey;
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);
const note = (lang: Lang) => interpolate(t(NOTE, lang), { field: t('rc3_s3rec_field_accessories', lang) });

let store: FakeStep3Store;

function Harness() {
  const records = useRc3Step3Records('proj1', true);
  return <Step3CharacterRecords records={records} />;
}

function show(lang: Lang = 'en') {
  window.localStorage.setItem('language_override', lang);
  return render(
    <LanguageProvider>
      <Harness />
    </LanguageProvider>
  );
}

beforeEach(() => {
  store = new FakeStep3Store('u1');
  store.add(
    person('chr_taeo', { ko: '태오', en: 'Taeo' }, [
      ageState('st_now', 'adult', {
        outfit: fact('design', { ko: '검은 망토, 은검을 들고 있다', en: 'black cloak; carries a silver sword' }, { by: 'owner:u1' }),
      }),
    ])
  );
  store.add(
    person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [
      ageState('st_now', 'teenager', { outfit: fact('design', { ko: '교복', en: 'school uniform' }, { by: 'owner:u1' }) }),
    ])
  );
  vi.stubGlobal('fetch', vi.fn(store.fetch));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const cardOf = async (name: string) => (await screen.findByRole('heading', { name })).closest('article') as HTMLElement;
const outfitRow = (card: HTMLElement) => card.querySelector('[data-testid="step3-version"] [data-field="outfit"]') as HTMLElement;

describe('an outfit that names something carried', () => {
  it.fails.each(['en', 'ko'] as Lang[])('gets a quiet note in plain words, and nothing is blocked (%s)', async (lang) => {
    show(lang);
    const row = outfitRow(await cardOf(lang === 'ko' ? '태오' : 'Taeo'));
    const shown = within(row).getByTestId('step3-carried-note');
    expect(shown.textContent).toBe(note(lang));
    expect(within(shown).queryByRole('button')).toBeNull();
    expect(within(row).getByRole('button', { name: t('rc3_s3rec_change', lang) })).toBeTruthy();
  });

  it.each(['en', 'ko'] as Lang[])('is not noted when the outfit carries nothing (%s)', async (lang) => {
    show(lang);
    const row = outfitRow(await cardOf(lang === 'ko' ? '하윤' : 'Hayun'));
    expect(within(row).queryByTestId('step3-carried-note')).toBeNull();
  });
});
