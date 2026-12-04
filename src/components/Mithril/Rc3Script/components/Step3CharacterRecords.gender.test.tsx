// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { FakeStep3Store, ageState, fact, person, storyFact } from '../utils/step3RecordsFake.testkit';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * Coordinator decision C4: the person's gender on the character page. It is chosen from a list (never typed), kept once
 * for the person ("Same at every age"), and sent as the exact text the server keeps; a version shows its own only when
 * it has one. On the real hook and API client, against the fake of the K-2 routes.
 */

type Lang = 'ko' | 'en';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);
const FEMALE = { ko: '여성', en: 'female' };
const MALE = { ko: '남성', en: 'male' };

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
  store.add(person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [ageState('st_now', 'teenager', { apparentAge: fact('design', { ko: '17세' }, { by: 'owner:u1' }) })]));
  vi.stubGlobal('fetch', vi.fn(store.fetch));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const cardOf = async (name: string) => (await screen.findByRole('heading', { name })).closest('article') as HTMLElement;
const sharedGender = (card: HTMLElement, lang: Lang = 'en') => {
  const row = within(card).getByRole('region', { name: t('rc3_s3rec_shared_title', lang) }).querySelector('[data-field="gender"]') as HTMLElement;
  expect(row.textContent).toContain(t('rc3_s3rec_field_gender', lang));
  return row;
};
const originOf = (row: HTMLElement) => within(row).getByTestId('step3-origin').textContent;
const sentOps = () => store.requests.filter((r) => r.path.endsWith('/change')).map((r) => (r.body as { ops: unknown[] }).ops);

describe('the gender of a person', () => {
  it.each(['en', 'ko'] as Lang[])('is one row of what is the same at every age, not stated yet, to decide (%s)', async (lang) => {
    show(lang);
    const card = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    const row = sharedGender(card, lang);
    expect(row.dataset.field).toBe('gender');
    expect(originOf(row)).toBe(t('rc3_s3rec_origin_not_stated', lang));
    expect(within(row).queryByText(t('rc3_s3rec_required', lang))).toBeNull();
    expect(within(row).getByRole('button', { name: t('rc3_s3rec_decide', lang) })).toBeTruthy();
    // A version shows no gender row of its own while it has none.
    expect(card.querySelector('[data-testid="step3-version"] [data-field="gender"]')).toBeNull();
  });

  it.each([
    ['en', 'Female', FEMALE],
    ['ko', '남성', MALE],
  ] as const)('is chosen from a list, never typed, and the exact text is sent (%s)', async (lang, label, text) => {
    show(lang);
    const card = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    fireEvent.click(within(sharedGender(card, lang)).getByRole('button', { name: t('rc3_s3rec_decide', lang) }));
    const row = sharedGender(card, lang);
    expect(within(row).queryByRole('textbox')).toBeNull();
    const save = within(row).getByRole('button', { name: t('rc3_s3rec_save', lang) }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    const select = within(row).getByLabelText(interpolate(t('rc3_s3rec_value_label', lang), { field: t('rc3_s3rec_field_gender', lang) })) as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.text)).toEqual([
      t('rc3_s3rec_gender_choose', lang),
      t('rc3_s3rec_gender_female', lang),
      t('rc3_s3rec_gender_male', lang),
    ]);
    expect(select.options[0].disabled).toBe(true); // the placeholder is no choice
    fireEvent.change(select, { target: { value: text.en } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(originOf(sharedGender(card, lang))).toBe(t('rc3_s3rec_origin_design', lang)));
    expect(sentOps()).toEqual([[{ op: 'design', where: 'shared.gender', text }]]);
    expect(within(sharedGender(card, lang)).queryByRole('combobox')).toBeNull(); // the editor closes
    expect(sharedGender(card, lang).textContent).toContain(label);
    expect(store.records.get('chr_hayun')!.content.shared!.gender).toMatchObject({ origin: 'design', text, by: 'owner:u1' });
  });

  it('a design is changed by choosing again, starting from what it is', async () => {
    store.records.get('chr_hayun')!.content.shared = { gender: fact('design', FEMALE, { by: 'owner:u1' }) };
    show();
    const card = await cardOf('Hayun');
    expect(sharedGender(card).textContent).toContain('Female');
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_change') }));
    const select = within(sharedGender(card)).getByRole('combobox') as HTMLSelectElement;
    expect(select.value).toBe('female');
    fireEvent.change(select, { target: { value: 'male' } });
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_save') }));
    await waitFor(() => expect(sharedGender(card).textContent).toContain('Male'));
    expect(sentOps()).toEqual([[{ op: 'design', where: 'shared.gender', text: MALE }]]);
  });

  it('a suggestion is accepted as it is, or edited by choosing', async () => {
    store.records.get('chr_hayun')!.content.shared = { gender: fact('suggested', MALE) };
    show();
    const card = await cardOf('Hayun');
    expect(originOf(sharedGender(card))).toBe(t('rc3_s3rec_origin_suggestion'));
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_edit') }));
    const select = within(sharedGender(card)).getByRole('combobox') as HTMLSelectElement;
    expect(select.value).toBe('male');
    fireEvent.change(select, { target: { value: 'female' } });
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_save') }));
    await waitFor(() => expect(originOf(sharedGender(card))).toBe(t('rc3_s3rec_origin_design')));
    expect(sentOps()).toEqual([[{ op: 'accept', where: 'shared.gender', text: FEMALE }]]);
  });

  it('a design that differs from the story needs a reason; the story value stays beside it in the page words', async () => {
    store.records.get('chr_hayun')!.content.shared = { gender: storyFact(FEMALE, '그녀는 웃었다') };
    show();
    const card = await cardOf('Hayun');
    expect(sharedGender(card).textContent).toContain('Female');
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_differ') }));
    const row = sharedGender(card);
    fireEvent.change(within(row).getByRole('combobox'), { target: { value: 'male' } });
    const save = within(row).getByRole('button', { name: t('rc3_s3rec_save') }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(within(row).getByLabelText(t('rc3_s3rec_reason_label')), { target: { value: 'series look' } });
    fireEvent.click(save);
    await waitFor(() => expect(originOf(sharedGender(card))).toBe(t('rc3_s3rec_origin_differs')));
    expect(sentOps()).toEqual([[{ op: 'override', where: 'shared.gender', text: MALE, reason: 'series look' }]]);
    expect(sharedGender(card).textContent).toContain(interpolate(t('rc3_s3rec_story_value'), { value: 'Female' }));
  });

  it("a version's own gender is shown on that version, over the shared one", async () => {
    const record = store.records.get('chr_hayun')!;
    record.content.shared = { gender: fact('design', FEMALE, { by: 'owner:u1' }) };
    record.content.states![0].appearance.gender = fact('design', MALE, { by: 'owner:u1' });
    show('ko');
    const card = await cardOf('하윤');
    const own = card.querySelector('[data-testid="step3-version"] [data-field="gender"]') as HTMLElement;
    expect(own.textContent).toContain('남성');
    expect(originOf(own)).toBe(t('rc3_s3rec_origin_design', 'ko'));
    expect(sharedGender(card, 'ko').textContent).toContain('여성');
  });

  it("another field's text is shown as written, even when it is a gender's word", async () => {
    store.records.get('chr_hayun')!.content.states![0].appearance.build = fact('design', { en: 'male' }, { by: 'owner:u1' });
    show();
    const card = await cardOf('Hayun');
    const build = card.querySelector('[data-testid="step3-version"] [data-field="build"]') as HTMLElement;
    expect(build.textContent).toContain('male');
    expect(build.textContent).not.toContain('Male');
  });

  it('cancel sends nothing', async () => {
    show();
    const card = await cardOf('Hayun');
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_decide') }));
    fireEvent.change(within(sharedGender(card)).getByRole('combobox'), { target: { value: 'female' } });
    fireEvent.click(within(sharedGender(card)).getByRole('button', { name: t('rc3_s3rec_cancel') }));
    expect(within(sharedGender(card)).queryByRole('combobox')).toBeNull();
    expect(sentOps()).toEqual([]);
  });
});
