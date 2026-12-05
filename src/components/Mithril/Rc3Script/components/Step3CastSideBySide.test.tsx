// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { castRefreshKey, useRc3Step3Cast } from '../hooks/useRc3Step3Cast';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { FakeStep3Store, ageState, fact, person, storyFact } from '../utils/step3RecordsFake.testkit';
import type { Step3Facts } from '../utils/step3RecordsApi';
import { Step3CastSideBySide, sceneWords } from './Step3CastSideBySide';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * S3-207 (G-03): the cast side by side on the character page, on the real hooks and API client, against the fake of the
 * K-2 routes (`step3RecordsFake.testkit.ts`, which answers `GET /cast` as the route does). The cast is synthetic
 * (하윤, 미라, 도겸).
 */

type Lang = 'ko' | 'en';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);
const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const suggestion = (ko: string) => fact('suggested', { ko });

let store: FakeStep3Store;

function Harness({ enabled = true, runId = 'run00001', withCast = true }: { enabled?: boolean; runId?: string | null; withCast?: boolean }) {
  const records = useRc3Step3Records('proj1', enabled);
  const refresh = castRefreshKey(records.list, records.decided);
  const cast = useRc3Step3Cast('proj1', runId, enabled && records.list !== null, refresh);
  return (
    <Step3CharacterRecords
      records={records}
      cast={
        withCast ? (
          <Step3CastSideBySide records={records.list?.records ?? []} cast={cast} sceneLabels={{ S01_SCHOOL: 'School — day' }} />
        ) : undefined
      }
    />
  );
}

function show(lang: Lang = 'en', props: Parameters<typeof Harness>[0] = {}) {
  window.localStorage.setItem('language_override', lang);
  return render(
    <LanguageProvider>
      <Harness {...props} />
    </LanguageProvider>
  );
}

/** 하윤 and 미라 look alike (black, long straight hair, slim, teenagers, no outfit, no mark); 도겸 is tall. */
const ALIKE: Step3Facts = {
  hairColour: storyFact({ ko: '검은 머리' }, '검은 머리'),
  hairStyle: design('긴 생머리'),
  build: suggestion('마른 체형'),
  eyes: design('갈색 눈'),
};

function seed() {
  store.add(person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [ageState('st_now', 'teenager', ALIKE)]));
  store.add(person('chr_mira', { ko: '미라', en: 'Mira' }, [ageState('st_now', 'teenager', { ...ALIKE, eyes: design('파란 눈') })]));
  store.add(
    person('chr_dogyeom', { ko: '도겸', en: 'Dogyeom' }, [
      ageState('st_now', 'teenager', { ...ALIKE, build: design('큰 키'), outfit: design('교복') }),
      ageState('st_child', 'young_child', {}),
    ])
  );
  store.castScenes = [
    { sceneId: 'S01_SCHOOL', number: 1, cast: [{ recordKey: 'chr_hayun', stateKeys: ['st_now'] }, { recordKey: 'chr_mira', stateKeys: ['st_now'] }, { recordKey: 'chr_dogyeom', stateKeys: ['st_now'] }] },
    { sceneId: 'S02_HOME', number: 2, cast: [{ recordKey: 'chr_mira', stateKeys: [] }] },
    { sceneId: 'S03_STATION', number: 3, cast: [{ recordKey: 'chr_mira', stateKeys: ['st_now'] }, { recordKey: 'chr_hayun', stateKeys: [] }] },
  ];
}

beforeEach(() => {
  store = new FakeStep3Store('u1');
  seed();
  vi.stubGlobal('fetch', vi.fn(store.fetch));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const section = () => screen.findByTestId('step3-cast');
const cardOf = async (name: string) => {
  const cast = await section();
  const heading = await within(cast).findByRole('heading', { name });
  return heading.closest('article') as HTMLElement;
};
const factOf = (card: HTMLElement, field: string) => card.querySelector(`[data-testid="step3-cast-fact"][data-field="${field}"]`) as HTMLElement;
const notesOf = (card: HTMLElement) => within(card).queryAllByTestId('step3-cast-alike').map((n) => n.textContent ?? '');
const castReads = () => store.requests.filter((r) => r.path === '/api/rc3-step3-records/cast');

describe('the cast side by side', () => {
  it.each(['en', 'ko'] as Lang[])('one compact card per person, with the key facts, their origin, readiness and approval (%s)', async (lang) => {
    show(lang);
    const cast = await section();
    expect(within(cast).getByRole('heading', { name: t('rc3_s3cast_title', lang) })).toBeTruthy();
    await waitFor(() => expect(within(cast).getAllByTestId('step3-cast-card')).toHaveLength(3));
    const hayun = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    expect(within(factOf(hayun, 'ageGroup')).getByText(t(stageKey('teenager'), lang))).toBeTruthy();
    expect(within(factOf(hayun, 'hairColour')).getByText('검은 머리')).toBeTruthy();
    expect(within(factOf(hayun, 'hairColour')).getByTestId('step3-cast-origin').textContent).toBe(t('rc3_s3rec_origin_stated', lang));
    expect(within(factOf(hayun, 'hairStyle')).getByTestId('step3-cast-origin').textContent).toBe(t('rc3_s3rec_origin_design', lang));
    expect(within(factOf(hayun, 'build')).getByTestId('step3-cast-origin').textContent).toBe(t('rc3_s3rec_origin_suggestion', lang));
    // Not decided: the age, the outfit; no marks yet.
    for (const field of ['apparentAge', 'outfit']) {
      expect(within(factOf(hayun, field)).getByTestId('step3-cast-not-decided').textContent).toBe(t('rc3_s3cast_not_decided', lang));
    }
    expect(within(factOf(hayun, 'marks')).getByTestId('step3-cast-no-marks').textContent).toBe(t('rc3_s3cast_no_marks', lang));
    expect(within(hayun).getByTestId('step3-cast-status').textContent).toBe(t('rc3_s3rec_ready_needs', lang));
    expect(within(hayun).getByTestId('step3-cast-version').textContent).toContain(t('rc3_s3rec_not_approved', lang));
  });

  it('a fact the story states two ways is "not decided yet", with the story\'s two statements named', async () => {
    store.records.get('chr_hayun')!.content.states![0].appearance.hairColour = {
      ...storyFact({ ko: '검은 머리' }, '검은 머리'),
      others: [{ kind: 'source', value: { text: { ko: '갈색 머리' }, origin: 'source', evidence: null }, by: 'm', at: 'x', reason: '', settled: false }],
    };
    show();
    const hayun = await cardOf('Hayun');
    const row = factOf(hayun, 'hairColour');
    expect(within(row).getByTestId('step3-cast-not-decided')).toBeTruthy();
    expect(within(row).getByTestId('step3-cast-origin').textContent).toBe(t('rc3_s3rec_origin_conflict'));
  });

  it('S207-R-M1: a mark the story states two ways is "not decided yet" with its origin, never "none yet"', async () => {
    store.records.get('chr_hayun')!.content.states![0].appearance.marks = [
      {
        ...storyFact({ ko: '흉터' }, '흉터'),
        others: [{ kind: 'source', value: { text: { ko: '점' }, origin: 'source', evidence: null }, by: 'm', at: 'x', reason: '', settled: false }],
      },
    ];
    show();
    const hayun = await cardOf('Hayun');
    const row = factOf(hayun, 'marks');
    expect(within(row).queryByTestId('step3-cast-no-marks')).toBeNull();
    expect(within(row).getByTestId('step3-cast-not-decided').textContent).toBe(t('rc3_s3cast_not_decided'));
    expect(within(row).getByTestId('step3-cast-origin').textContent).toBe(t('rc3_s3rec_origin_conflict'));
    // And Hayun's unknown mark raises no note with Mira.
    await waitFor(() => expect(screen.getByTestId('step3-cast-state').textContent).toBe(t('rc3_s3cast_none_alike')));
    expect(screen.queryAllByTestId('step3-cast-alike')).toEqual([]);
  });

  it('an approved version says so, and a lasting mark shared across ages is on every version', async () => {
    store.records.get('chr_dogyeom')!.content.shared = { marks: [design('왼쪽 뺨의 흉터')] };
    store.records.get('chr_dogyeom')!.approvedParts.add('state_st_now');
    store.records.get('chr_dogyeom')!.approvedVersion = 1;
    store.records.get('chr_dogyeom')!.waiting.delete('state_st_now');
    show();
    const dogyeom = await cardOf('Dogyeom');
    expect(within(dogyeom).getByTestId('step3-cast-version').textContent).toContain(interpolate(t('rc3_s3rec_approved'), { version: 1 }));
    expect(within(factOf(dogyeom, 'marks')).getByText('왼쪽 뺨의 흉터')).toBeTruthy();
    fireEvent.click(within(dogyeom).getByRole('button', { name: t(stageKey('young_child')) }));
    expect(within(dogyeom).getByRole('button', { name: t(stageKey('young_child')) }).getAttribute('aria-pressed')).toBe('true');
    expect(within(factOf(dogyeom, 'ageGroup')).getByText(t(stageKey('young_child')))).toBeTruthy();
    expect(within(factOf(dogyeom, 'marks')).getByText('왼쪽 뺨의 흉터')).toBeTruthy();
    expect(within(factOf(dogyeom, 'build')).getByTestId('step3-cast-not-decided')).toBeTruthy();
  });

  it('a person whose visual reference is a later version shows that version first', async () => {
    store.records.get('chr_dogyeom')!.content.visualReference = 'st_child';
    show();
    const dogyeom = await cardOf('Dogyeom');
    expect(within(dogyeom).getByRole('button', { name: t(stageKey('young_child')) }).getAttribute('aria-pressed')).toBe('true');
  });
});

describe('the look-alike note', () => {
  it.each(['en', 'ko'] as Lang[])('two people who share scenes and look alike: a note on both cards naming the scenes and the same facts (%s)', async (lang) => {
    show(lang);
    const hayun = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    await waitFor(() => expect(notesOf(hayun)).toHaveLength(1));
    const mira = await cardOf(lang === 'ko' ? '미라' : 'Mira');
    const dogyeom = await cardOf(lang === 'ko' ? '도겸' : 'Dogyeom');
    const facts = ['rc3_s3rec_field_hairColour', 'rc3_s3rec_field_hairStyle', 'rc3_s3rec_field_build', 'rc3_s3cast_age_group']
      .map((key) => t(key as TranslationKey, lang))
      .join(', ');
    const scenes = `${interpolate(t('rc3_s3cast_scene_named', lang), { number: 1, place: 'School — day' })}, ${interpolate(t('rc3_s3cast_scene', lang), { number: 3 })}`;
    const tail = [t('rc3_s3cast_alike_outfit_open', lang), t('rc3_s3cast_alike_marks_none', lang), t('rc3_s3cast_alike_fix', lang)].join(' ');
    expect(notesOf(hayun)).toEqual([
      `${interpolate(t('rc3_s3cast_alike', lang), { name: lang === 'ko' ? '미라' : 'Mira', scenes, facts })} ${tail}`,
    ]);
    expect(notesOf(mira)).toEqual([
      `${interpolate(t('rc3_s3cast_alike', lang), { name: lang === 'ko' ? '하윤' : 'Hayun', scenes, facts })} ${tail}`,
    ]);
    // 도겸 is in scene 1 too, but is tall and wears a uniform: no note.
    expect(notesOf(dogyeom)).toEqual([]);
    expect(hayun.getAttribute('data-alike')).toBe('yes');
    expect(dogyeom.getAttribute('data-alike')).toBe('no');
    expect(screen.getByTestId('step3-cast-state').textContent).toBe(interpolate(t('rc3_s3cast_alike_count', lang), { count: 1 }));
  });

  it('two look-alikes who never share a scene get no note, and the page says no one looks too much alike', async () => {
    store.castScenes = [
      { sceneId: 'S01_SCHOOL', number: 1, cast: [{ recordKey: 'chr_hayun', stateKeys: [] }, { recordKey: 'chr_dogyeom', stateKeys: [] }] },
      { sceneId: 'S02_HOME', number: 2, cast: [{ recordKey: 'chr_mira', stateKeys: [] }] },
    ];
    show();
    await waitFor(() => expect(screen.getByTestId('step3-cast-state').textContent).toBe(t('rc3_s3cast_none_alike')));
    expect(screen.queryAllByTestId('step3-cast-alike')).toEqual([]);
  });

  it('a different outfit tells them apart: no note', async () => {
    store.records.get('chr_mira')!.content.states![0].appearance.outfit = design('앞치마');
    store.records.get('chr_hayun')!.content.states![0].appearance.outfit = design('교복');
    show();
    await waitFor(() => expect(screen.getByTestId('step3-cast-state').textContent).toBe(t('rc3_s3cast_none_alike')));
  });

  it('more than two alike: each card has a note for each of the others', async () => {
    store.records.get('chr_dogyeom')!.content.states![0].appearance = { ...ALIKE };
    show();
    const dogyeom = await cardOf('Dogyeom');
    await waitFor(() => expect(notesOf(dogyeom)).toHaveLength(2));
    expect(notesOf(await cardOf('Hayun'))).toHaveLength(2);
    expect(notesOf(await cardOf('Mira'))).toHaveLength(2);
    // Dogyeom has two versions, so his note names the version it is about, and the others name his.
    expect(within(dogyeom).getAllByTestId('step3-cast-alike')[0].textContent).toContain(t(stageKey('teenager')));
    expect(notesOf(await cardOf('Hayun')).some((n) => n.includes(interpolate(t('rc3_s3rec_candidate'), { name: 'Dogyeom', version: t(stageKey('teenager')) })))).toBe(true);
    expect(screen.getByTestId('step3-cast-state').textContent).toBe(interpolate(t('rc3_s3cast_alike_count'), { count: 3 }));
  });

  it('names at most three scenes, then how many more', () => {
    const scenes = [1, 2, 3, 4, 5].map((number) => ({ sceneId: `S${number}`, number }));
    expect(sceneWords(scenes, {}, (key) => translate(key, 'en'))).toBe('Scene 1, Scene 2, Scene 3 and 2 more scenes');
    expect(sceneWords(scenes.slice(0, 1), { S1: 'Hall — night' }, (key) => translate(key, 'en'))).toBe('Scene 1 (Hall — night)');
    expect(sceneWords(scenes.slice(0, 3), {}, (key) => translate(key, 'ko'))).toBe('1번 장면, 2번 장면, 3번 장면');
  });

  it('it reads the run the page shows, writes nothing, and shows no ID', async () => {
    show();
    await waitFor(() => expect(screen.queryAllByTestId('step3-cast-alike')).toHaveLength(2));
    expect(castReads().map((r) => r.method)).toEqual(['GET']);
    expect(store.requests.every((r) => r.method === 'GET')).toBe(true);
    const fetched = (vi.mocked(fetch).mock.calls as Array<[RequestInfo | URL]>).map(([url]) => String(url));
    expect(fetched).toContain('/api/rc3-step3-records/cast?projectId=proj1&runId=run00001');
    const text = screen.getByTestId('step3-cast').textContent ?? '';
    for (const raw of ['chr_', 'st_now', 'S01_', 'S03_', 'run00001', 'recordKey']) expect(text).not.toContain(raw);
  });
});

describe('its states', () => {
  it('a cast that could not be read says so, offers to read again, and the cards stay', async () => {
    store.castRefusal = { status: 409, code: 'script_unreadable' };
    show();
    await waitFor(() => expect(screen.getByTestId('step3-cast-state').textContent).toContain(t('rc3_s3cast_failed')));
    expect(screen.getAllByTestId('step3-cast-card')).toHaveLength(3);
    store.castRefusal = null;
    fireEvent.click(within(screen.getByTestId('step3-cast-state')).getByRole('button', { name: t('rc3_s3rec_read_again') }));
    await waitFor(() => expect(screen.queryAllByTestId('step3-cast-alike')).toHaveLength(2));
  });

  it('with no run there is nothing to read the scenes of: no cast read, and the page says why', async () => {
    show('en', { runId: null });
    await waitFor(() => expect(screen.getAllByTestId('step3-cast-card')).toHaveLength(3));
    expect(screen.getByTestId('step3-cast-state').textContent).toBe(t('rc3_s3cast_no_run'));
    expect(castReads()).toEqual([]);
  });

  it('switched off: nothing is read and nothing is drawn', async () => {
    show('en', { enabled: false });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(store.requests).toEqual([]);
    expect(screen.queryByTestId('step3-cast')).toBeNull();
  });

  it('without the cast, the character page draws as before', async () => {
    show('en', { withCast: false });
    await screen.findAllByTestId('step3-person');
    expect(screen.queryByTestId('step3-cast')).toBeNull();
  });

  it('no person, no cast section', async () => {
    store = new FakeStep3Store('u1');
    vi.stubGlobal('fetch', vi.fn(store.fetch));
    show();
    await screen.findByTestId('step3-start'); // first records (CD-79): no record yet, so the page offers to make them
    expect(screen.queryByTestId('step3-cast')).toBeNull();
  });

  it('S207-R-L3: an answer that links an ID to an existing version reads the cast again', async () => {
    store.questions = [
      {
        name: '하윤', type: 'CHARACTER', role: 'main', from: 'glossary',
        ids: [{ id: 'C_HAYUN_2', ageCategory: 'teenager', why: 'SAME_ID_OTHER_NAME', candidates: [{ recordKey: 'chr_hayun', stateKey: 'st_now', why: 'same_name' }] }],
      },
    ];
    show();
    await waitFor(() => expect(castReads()).toHaveLength(1));
    const panel = await screen.findByTestId('step3-questions');
    fireEvent.click(within(panel).getByRole('button', { name: t('rc3_s3rec_q_yes') }));
    await waitFor(() => expect(store.answers).toHaveLength(1));
    await waitFor(() => expect(castReads()).toHaveLength(2));
  });

  it('a change on the page reads the cast again only when the records list changes what it is made of', async () => {
    show();
    await waitFor(() => expect(castReads()).toHaveLength(1));
    store.add(person('chr_taeo', { ko: '태오', en: 'Taeo' }, [ageState('st_now', 'young_adult', {})]));
    const hayun = (await screen.findByRole('heading', { name: 'Hayun', level: 4 })).closest('article') as HTMLElement;
    fireEvent.click(within(hayun.querySelector('[data-field="outfit"]') as HTMLElement).getByRole('button', { name: t('rc3_s3rec_decide') }));
    fireEvent.change(within(hayun).getByRole('textbox'), { target: { value: '교복' } });
    fireEvent.click(within(hayun).getByRole('button', { name: t('rc3_s3rec_save') }));
    await waitFor(() => expect(screen.getAllByTestId('step3-cast-card')).toHaveLength(4));
    await waitFor(() => expect(castReads()).toHaveLength(2));
    // Hayun now wears a uniform and Mira's outfit is not decided: an outfit on one side only tells nobody apart, so the
    // pair is still alike, and the card shows the new outfit.
    expect(screen.queryAllByTestId('step3-cast-alike')).toHaveLength(2);
    expect(within(factOf(await cardOf('Hayun'), 'outfit')).getByText('교복')).toBeTruthy();
  });
});
