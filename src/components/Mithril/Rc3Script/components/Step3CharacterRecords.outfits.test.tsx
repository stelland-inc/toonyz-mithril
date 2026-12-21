// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { FakeStep3Store, ageState, fact, person } from '../utils/step3RecordsFake.testkit';
import { Step3CharacterRecords, versionName } from './Step3CharacterRecords';

/**
 * CC-5 (owner decision D-CC-1, 2026-12-14): with the outfit switch the owner adds outfits to an age on the character
 * page, each one a version of its own that is approved on its own; a version that still needs information cannot be
 * approved. Off, the page is as before. On the real hook and API client, against the fake of the K-2 routes.
 */

type Lang = 'ko' | 'en';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);
const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });

let store: FakeStep3Store;

function Harness({ outfits }: { outfits?: boolean }) {
  const records = useRc3Step3Records('proj1', true);
  return <Step3CharacterRecords records={records} outfits={outfits} />;
}

function show(outfits: boolean | undefined, lang: Lang = 'en') {
  window.localStorage.setItem('language_override', lang);
  return render(
    <LanguageProvider>
      <Harness outfits={outfits} />
    </LanguageProvider>
  );
}

const ready = () => ({
  apparentAge: design('17세'),
  hairColour: design('흑발'),
  hairStyle: design('긴 생머리'),
  eyes: design('갈색 눈'),
  build: design('보통 체형'),
  outfit: design('교복'),
});

beforeEach(() => {
  store = new FakeStep3Store('u1');
  store.add(person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [ageState('st_now', 'teenager', { apparentAge: design('17세') })]));
  store.add(person('chr_mira', { ko: '미라', en: 'Mira' }, [ageState('st_m', 'teenager', ready())]));
  vi.stubGlobal('fetch', vi.fn(store.fetch));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const cardOf = async (name: string) => (await screen.findByRole('heading', { name })).closest('article') as HTMLElement;
const changes = () => store.requests.filter((r) => r.path.endsWith('/change')).map((r) => (r.body as { ops: unknown[] }).ops);
const approves = () => store.requests.filter((r) => r.path.endsWith('/approve'));

describe('outfits of an age', () => {
  it.each([undefined, false])('off (%s), no outfit is offered and approval is as before', async (outfits) => {
    show(outfits);
    const card = await cardOf('Hayun');
    expect(within(card).queryByTestId('step3-outfit-add')).toBeNull();
    const approve = within(card).getByRole('button', { name: t('rc3_s3rec_approve_version') });
    expect((approve as HTMLButtonElement).disabled).toBe(false);
    expect(within(card).queryByTestId('step3-approve-needs-information')).toBeNull();
  });

  it.each(['en', 'ko'] as Lang[])('on, an outfit is added to the age with its name and what is worn (%s)', async (lang) => {
    show(true, lang);
    const card = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_outfit_add', lang) }));
    const form = within(card).getByTestId('step3-outfit-form');
    expect(form.textContent).toContain(t('rc3_s3rec_outfit_hint', lang));
    const save = within(form).getByRole('button', { name: t('rc3_s3rec_save', lang) }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // a name first
    fireEvent.change(within(form).getByLabelText(t('rc3_s3rec_outfit_name', lang)), { target: { value: ' 비옷 ' } });
    fireEvent.change(within(form).getByLabelText(t('rc3_s3rec_outfit_wearing', lang)), { target: { value: '노란 비옷' } });
    fireEvent.click(save);
    await waitFor(() => expect(changes()).toHaveLength(1));
    const text = (words: string) => ({ ko: words }); // Korean words stay Korean words, whatever the page's language is
    expect(changes()[0]).toEqual([{ op: 'addState', kind: 'outfit', modifies: 'st_now', label: text('비옷'), outfit: text('노란 비옷') }]);
    // the new version is named with its age, and takes what it does not say from it
    const age = t(stageKey('teenager'), lang);
    expect(age).not.toBe('');
    const name = interpolate(t('rc3_s3rec_outfit_version', lang), { age, outfit: '비옷' });
    const tab = await waitFor(() => {
      const found = within(card).getAllByRole('tab').find((el) => el.textContent?.startsWith(name));
      expect(found, name).toBeTruthy();
      return found as HTMLElement;
    });
    fireEvent.click(tab);
    const version = within(card).getByTestId('step3-version');
    const ageRow = version.querySelector('[data-field="apparentAge"]') as HTMLElement;
    expect(within(ageRow).getByTestId('step3-origin').textContent).toBe(t('rc3_s3rec_origin_from_age', lang));
    // it is never approved by being added
    expect(approves()).toHaveLength(0);
  });

  it('an outfit may be added without what is worn, and is cancelled without sending anything', async () => {
    show(true);
    const card = await cardOf('Hayun');
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_outfit_add') }));
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_cancel') }));
    expect(within(card).queryByTestId('step3-outfit-form')).toBeNull();
    expect(changes()).toHaveLength(0);
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_outfit_add') }));
    fireEvent.change(within(card).getByLabelText(t('rc3_s3rec_outfit_name')), { target: { value: 'Pyjamas' } });
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_save') }));
    await waitFor(() => expect(changes()).toHaveLength(1));
    expect(changes()[0]).toEqual([{ op: 'addState', kind: 'outfit', modifies: 'st_now', label: { en: 'Pyjamas' } }]);
  });

  it('a form sent with no name sends nothing and stays open', async () => {
    show(true);
    const card = await cardOf('Hayun');
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_outfit_add') }));
    fireEvent.change(within(card).getByLabelText(t('rc3_s3rec_outfit_name')), { target: { value: '   ' } });
    fireEvent.submit(within(card).getByTestId('step3-outfit-form')); // Enter in a field, the button aside
    expect(within(card).getByTestId('step3-outfit-form')).toBeTruthy();
    expect(changes()).toHaveLength(0);
  });

  it('an outfit of an age with no life stage is named with the age\'s own name', () => {
    const age = { ...ageState('st_spring', null), label: { en: 'Spring' } };
    const outfit = { ...ageState('out_1', null), kind: 'outfit' as const, modifies: 'st_spring', label: { en: 'Raincoat' } };
    const name = versionName({ state: outfit, age } as unknown as Parameters<typeof versionName>[0], 'en', (key) => t(key));
    expect(name).toBe(interpolate(t('rc3_s3rec_outfit_version'), { age: 'Spring', outfit: 'Raincoat' }));
  });

  it('only an age offers another outfit', async () => {
    store.add(
      person('chr_dogyeom', { ko: '도겸', en: 'Dogyeom' }, [
        { ...ageState('out_x', null), kind: 'outfit', modifies: 'st_d', label: { ko: '교복' } },
        ageState('st_d', 'adult', ready()),
      ])
    );
    show(true);
    const card = await cardOf('Dogyeom');
    expect(within(card).queryByTestId('step3-outfit-add')).toBeNull(); // the first tab is the outfit
    fireEvent.click(within(card).getAllByRole('tab')[1]);
    expect(within(card).getByTestId('step3-outfit-add')).toBeTruthy();
  });

  it('on, a version that needs information cannot be approved, and the page says why', async () => {
    show(true);
    const card = await cardOf('Hayun');
    const approve = within(card).getByRole('button', { name: t('rc3_s3rec_approve_version') }) as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    expect(within(card).getByTestId('step3-approve-needs-information').textContent).toBe(t('rc3_s3rec_approve_needs_information'));
    const mira = await cardOf('Mira');
    expect((within(mira).getByRole('button', { name: t('rc3_s3rec_approve_version') }) as HTMLButtonElement).disabled).toBe(false);
    expect(within(mira).queryByTestId('step3-approve-needs-information')).toBeNull();
  });

  it.each(['en', 'ko'] as Lang[])('review H-1: an outfit that uses its age, whose changes wait, is approved after the age (%s)', async (lang) => {
    store.add(person('chr_jun', { ko: '준', en: 'Jun' }, [
      ageState('st_j', 'teenager', ready()),
      { ...ageState('out_j1', null, { outfit: design('비옷') }), kind: 'outfit', label: { en: 'raincoat' }, modifies: 'st_j' },
    ]));
    show(true, lang);
    const jun = await cardOf(lang === 'ko' ? '준' : 'Jun');
    const approve = () => within(jun).getByRole('button', { name: t('rc3_s3rec_approve_version', lang) }) as HTMLButtonElement;
    expect(approve().disabled).toBe(false); // the age (the first tab)
    expect(within(jun).queryByTestId('step3-approve-age-first')).toBeNull();
    fireEvent.click(within(jun).getAllByRole('tab')[1]); // its outfit
    expect(approve().disabled).toBe(true);
    expect(within(jun).getByTestId('step3-approve-age-first').textContent).toBe(t('rc3_s3rec_approve_age_first', lang));
    expect(within(jun).queryByTestId('step3-approve-needs-information')).toBeNull();
  });

  it.each(['en', 'ko'] as Lang[])("spot-check: a version that uses shared traits with changes waiting is approved after them (%s)", async (lang) => {
    const { eyes, ...rest } = ready();
    store.add(person('chr_ara', { ko: '아라', en: 'Ara' }, [ageState('st_a', 'teenager', rest)], { shared: { eyes } }));
    const held = store.records.get('chr_ara')!;
    held.approvedParts.add('record'); // approved before; its changes wait again
    show(true, lang);
    const ara = await cardOf(lang === 'ko' ? '아라' : 'Ara');
    const approve = within(ara).getByRole('button', { name: t('rc3_s3rec_approve_version', lang) }) as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    expect(within(ara).getByTestId('step3-approve-person-first').textContent).toBe(t('rc3_s3rec_approve_person_first', lang));
    expect(within(ara).getByRole('button', { name: t('rc3_s3rec_approve_person', lang) })).toBeTruthy(); // the way forward
  });

  it.each(['en', 'ko'] as Lang[])("the server's refusal of an approval that needs information is said in plain words (%s)", async (lang) => {
    store.refuseNotReady = true;
    show(true, lang);
    const mira = await cardOf(lang === 'ko' ? '미라' : 'Mira');
    fireEvent.click(within(mira).getByRole('button', { name: t('rc3_s3rec_approve_version', lang) }));
    expect((await within(mira).findByRole('alert')).textContent).toBe(t('rc3_s3rec_fail_not_ready', lang));
  });
});
