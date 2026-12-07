// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { FakeStep3Store, ageState, person } from '../utils/step3RecordsFake.testkit';
import type { Step3Question } from '../utils/step3RecordsApi';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * First records (finding M1V-D1, CD-79): with no record yet, the character page offers one action that makes the
 * project's first records from what it already has (`POST /api/rc3-step3-records/start`), then shows the records and the
 * resolver's questions through the M1-9 components. Run on the real hook and API client against the routes' fake.
 */

type Lang = 'ko' | 'en';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);

let store: FakeStep3Store;

function Harness({ enabled = true }: { enabled?: boolean }) {
  const records = useRc3Step3Records('proj1', enabled);
  return <Step3CharacterRecords records={records} />;
}

function show(lang: Lang = 'en', enabled = true) {
  window.localStorage.setItem('language_override', lang);
  return render(
    <LanguageProvider>
      <Harness enabled={enabled} />
    </LanguageProvider>
  );
}

/** What the server makes of QA-S1's first run: 하윤 and 미라, and a question about a second 태오 ID. */
function toStart(questions: Step3Question[] = []) {
  store.toStart = {
    records: [
      person('chr_hayun', { ko: '하윤' }, [ageState('st_teen', 'teenager', {}, 'card_hayun')], { role: { value: 'main', origin: 'glossary' } }),
      person('chr_mira', { ko: '미라' }, [ageState('st_mid', 'middle_aged')]),
    ],
    questions,
  };
}

const TAEO: Step3Question = {
  name: '태오', type: 'CHARACTER', role: 'supporting', from: 'glossary',
  ids: [
    { id: 'C_TAEO_KID', ageCategory: 'young_child', why: 'NO_MATCH', candidates: [] },
    { id: 'C_TAEO', ageCategory: 'young_adult', why: 'NO_MATCH', candidates: [] },
  ],
};

const starts = () => store.requests.filter((r) => r.path === '/api/rc3-step3-records/start');

beforeEach(() => {
  store = new FakeStep3Store('u1');
  vi.stubGlobal('fetch', vi.fn(store.fetch));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the empty page offers one action', () => {
  it.each(['en', 'ko'] as Lang[])('no record yet: the action, in plain words (%s)', async (lang) => {
    show(lang);
    const panel = await screen.findByTestId('step3-start');
    expect(panel.textContent).toContain(t('rc3_s3rec_start_intro', lang));
    expect(within(panel).getByRole('button', { name: t('rc3_s3rec_start', lang) })).toBeTruthy();
    expect(screen.queryByText(t('rc3_s3rec_empty', lang))).toBeNull();
    expect(starts()).toEqual([]); // nothing is made before the person asks
  });

  it('where the server says this person may not start (FRR-5), no action is offered and the page reads as before', async () => {
    store.startAllowed = false;
    show();
    expect(await screen.findByText(t('rc3_s3rec_empty'))).toBeTruthy();
    expect(screen.queryByTestId('step3-start')).toBeNull();
  });

  it('with a record there, no action is offered', async () => {
    store.add(person('chr_hayun', { ko: '하윤' }, [ageState('st_teen', 'teenager')]));
    show();
    await screen.findAllByTestId('step3-person');
    expect(screen.queryByTestId('step3-start')).toBeNull();
  });

  it('with the page switch off, nothing is fetched and nothing is drawn', async () => {
    show('en', false);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(store.requests).toEqual([]);
    expect(screen.queryByTestId('step3-start')).toBeNull();
  });
});

describe('making the first records', () => {
  it('calls the start through the proxy with the project only, then shows the records and the questions', async () => {
    toStart([TAEO]);
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    expect(await screen.findAllByTestId('step3-person')).toHaveLength(2);
    expect(starts()).toEqual([{ path: '/api/rc3-step3-records/start', method: 'POST', body: { projectId: 'proj1' } }]);
    expect(screen.queryByTestId('step3-start')).toBeNull();
    const panel = await screen.findByTestId('step3-questions');
    expect(within(panel).getAllByTestId('step3-question')).toHaveLength(2); // one per ID of 태오's question
    // names and life stages only: no record key, state key, card or script ID is shown
    const text = document.body.textContent ?? '';
    for (const raw of ['chr_hayun', 'chr_mira', 'st_teen', 'card_hayun', 'C_TAEO', 'C_TAEO_KID']) expect(text).not.toContain(raw);
  });

  it('while it runs the action says so and cannot be pressed twice', async () => {
    toStart();
    let release: () => void = () => {};
    const real = store.fetch;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/start')) await new Promise<void>((resolve) => (release = resolve));
      return real(input, init);
    }));
    show('ko');
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start', 'ko') }));
    const running = await screen.findByRole('button', { name: t('rc3_s3rec_starting', 'ko') });
    expect(running).toHaveProperty('disabled', true);
    fireEvent.click(running);
    release();
    await screen.findAllByTestId('step3-person');
    expect(starts()).toHaveLength(1);
  });

  it('a script with no character found says so, and the action stays', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    expect(await screen.findByText(t('rc3_s3rec_start_nothing'))).toBeTruthy();
    expect(screen.getByTestId('step3-start')).toBeTruthy();
    expect(store.records.size).toBe(0);
  });

  it.each(['en', 'ko'] as Lang[])('a project in a series is told plainly that nothing was made (%s)', async (lang) => {
    toStart();
    store.startRefusal = { status: 409, code: 'series_gate_closed' };
    show(lang);
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start', lang) }));
    const panel = screen.getByTestId('step3-start');
    expect(await within(panel).findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_series', lang));
    expect(store.records.size).toBe(0);
    expect(screen.queryAllByRole('alert')).toHaveLength(1); // said once, in the panel, not as a question's failure
  });

  it('a person not listed as a writer is told so', async () => {
    store.notAWriter = true;
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    const panel = screen.getByTestId('step3-start');
    expect(await within(panel).findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_not_a_writer'));
  });
});

describe('answering a question of several IDs after the start (FR-F1)', () => {
  it('"new character" for one ID names all the question\'s IDs, makes one person, and the other ID stays asked', async () => {
    toStart([TAEO]);
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    const panel = await screen.findByTestId('step3-questions');
    const [kid] = within(panel).getAllByTestId('step3-question');
    fireEvent.click(within(kid).getByRole('button', { name: t('rc3_s3rec_q_new') }));
    await waitFor(() => expect(store.answers).toHaveLength(1));
    expect(store.requests.find((r) => r.path.endsWith('/answer'))!.body).toMatchObject({
      questionIds: ['C_TAEO_KID', 'C_TAEO'], reply: { answer: 'new', ids: ['C_TAEO_KID'] },
    });
    expect(store.answers[0]).toMatchObject({ id: 'C_TAEO_KID', answer: 'new' });
    await waitFor(() => expect(within(screen.getByTestId('step3-questions')).getAllByTestId('step3-question')).toHaveLength(1));
    expect(screen.getAllByTestId('step3-person')).toHaveLength(3);
  });

  it('"no" for one ID names all the question\'s IDs and only that ID', async () => {
    toStart([{ ...TAEO, ids: TAEO.ids.map((i) => ({ ...i, candidates: [{ recordKey: 'chr_hayun', stateKey: null, why: 'same_name' }] })) }]);
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    const panel = await screen.findByTestId('step3-questions');
    const [kid] = within(panel).getAllByTestId('step3-question');
    fireEvent.click(within(kid).getByRole('button', { name: t('rc3_s3rec_q_no') }));
    await waitFor(() => expect(store.answers).toHaveLength(1));
    expect(store.requests.find((r) => r.path.endsWith('/answer'))!.body).toMatchObject({
      questionIds: ['C_TAEO_KID', 'C_TAEO'], reply: { answer: 'not_same', recordKey: 'chr_hayun', ids: ['C_TAEO_KID'] },
    });
  });

  it('the fake refuses, as the Store does, an answer that names only some of the question\'s IDs', async () => {
    toStart([TAEO]);
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    await screen.findByTestId('step3-questions');
    const response = await fetch('/api/rc3-step3-records/answer', {
      method: 'POST',
      body: JSON.stringify({ projectId: 'proj1', requestId: 'page_x1234567', questionIds: ['C_TAEO'], reply: { answer: 'new' } }),
    });
    expect([response.status, (await response.json()).code]).toEqual([409, 'question_gone']);
    expect(store.answers).toEqual([]);
  });
});

const NONE_LEFT = { records: 0, links: 0, linksRefused: 0, questions: 0, places: 0, otherKind: 0, unmatched: 0 };

describe('a start that left something undone (FRR-1, FRR-2)', () => {
  it.each(['en', 'ko'] as Lang[])('says so in one line with a count, and offers to try again (%s)', async (lang) => {
    toStart();
    store.startLeaves = { ...NONE_LEFT, records: 2 };
    show(lang);
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start', lang) }));
    await screen.findAllByTestId('step3-person');
    const again = await screen.findByTestId('step3-start-again');
    expect(within(again).getByTestId('step3-start-partial').textContent).toBe(
      interpolate(t('rc3_s3rec_start_partial_records', lang), { count: 2 })
    );
    fireEvent.click(within(again).getByRole('button', { name: t('rc3_s3rec_start_again', lang) }));
    await waitFor(() => expect(starts()).toHaveLength(2));
    await waitFor(() => expect(screen.queryByTestId('step3-start-partial')).toBeNull());
  });

  it.each(['en', 'ko'] as Lang[])('each reason is its own line with its own count (FRR-8, CD-81) (%s)', async (lang) => {
    toStart();
    store.startLeaves = { records: 1, links: 2, linksRefused: 3, questions: 4, places: 5, otherKind: 6, unmatched: 7 };
    show(lang);
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start', lang) }));
    const block = await screen.findByTestId('step3-start-partial');
    expect([...block.querySelectorAll('p')].map((p) => p.textContent)).toEqual([
      interpolate(t('rc3_s3rec_start_partial_records', lang), { count: 1 }),
      interpolate(t('rc3_s3rec_start_partial_links', lang), { count: 2 }),
      interpolate(t('rc3_s3rec_start_partial_links_refused', lang), { count: 3 }),
      interpolate(t('rc3_s3rec_start_partial_questions', lang), { count: 4 }),
      interpolate(t('rc3_s3rec_start_partial_places', lang), { count: 5 }),
      interpolate(t('rc3_s3rec_start_partial_other_kind', lang), { count: 6 }),
      interpolate(t('rc3_s3rec_start_partial_unmatched', lang), { count: 7 }),
    ]);
    expect(block.textContent).not.toContain('C_');
  });

  it('what the next start cannot do is said apart, without "try again"', async () => {
    toStart();
    store.startLeaves = { ...NONE_LEFT, linksRefused: 3, questions: 2, places: 4, unmatched: 1 };
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    const block = await screen.findByTestId('step3-start-partial');
    expect([...block.querySelectorAll('p')].map((p) => p.textContent)).toEqual([
      interpolate(t('rc3_s3rec_start_partial_links_refused'), { count: 3 }),
      interpolate(t('rc3_s3rec_start_partial_questions'), { count: 2 }),
      interpolate(t('rc3_s3rec_start_partial_places'), { count: 4 }),
      interpolate(t('rc3_s3rec_start_partial_unmatched'), { count: 1 }),
    ]);
    for (const lang of ['en', 'ko'] as Lang[]) {
      for (const key of ['rc3_s3rec_start_partial_links_refused', 'rc3_s3rec_start_partial_places'] as const) {
        expect(t(key, lang)).not.toMatch(/Try again|다시 시도/);
      }
    }
    expect(t('rc3_s3rec_start_partial_questions')).not.toContain('Try again');
    expect(t('rc3_s3rec_start_partial_unmatched')).not.toContain('Try again');
    expect(t('rc3_s3rec_start_partial_other_kind')).not.toContain('Try again');
    expect(t('rc3_s3rec_start_partial_links')).toContain('Try again');
  });

  it.each([
    ['a count missing', { records: 0, questions: 1 }, [['rc3_s3rec_start_partial_questions', 1]]],
    ['the count before CD-81 (linkIds)', { records: 0, linkIds: 2, questions: 0 }, [['rc3_s3rec_start_partial_links', 2]]],
    ['a count that is no number', { records: 'x', links: null, places: 2.7 }, [['rc3_s3rec_start_partial_places', 2]]],
  ] as const)('reads %s as none, never NaN (PLR-5)', async (_, left, expected) => {
    toStart();
    store.startLeaves = left as unknown as typeof store.startLeaves;
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    const block = await screen.findByTestId('step3-start-partial');
    expect([...block.querySelectorAll('p')].map((p) => p.textContent)).toEqual(
      expected.map(([key, count]) => interpolate(t(key), { count }))
    );
    expect(block.textContent).not.toContain('NaN');
  });

  it('a start answer with no counts at all says nothing more (PLR-5)', async () => {
    toStart();
    store.startLeaves = undefined as unknown as typeof store.startLeaves;
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    await screen.findAllByTestId('step3-person');
    expect(screen.queryByTestId('step3-start-partial')).toBeNull();
  });

  it('the action with records there says plainly what it does (FRR-8)', () => {
    expect([t('rc3_s3rec_start_again', 'en'), t('rc3_s3rec_start_again', 'ko')]).toEqual([
      'Update the records from the script',
      '대본으로 기록 업데이트하기',
    ]);
  });

  it('the line is not shown while the start runs again', async () => {
    toStart();
    store.startLeaves = { ...NONE_LEFT, records: 2 };
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    const again = await screen.findByTestId('step3-start-again');
    expect(within(again).getByTestId('step3-start-partial')).toBeTruthy();
    let release: () => void = () => {};
    const real = store.fetch;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/start')) await new Promise<void>((resolve) => (release = resolve));
      return real(input, init);
    }));
    fireEvent.click(within(again).getByRole('button', { name: t('rc3_s3rec_start_again') }));
    await screen.findByRole('button', { name: t('rc3_s3rec_starting') });
    expect(screen.queryByTestId('step3-start-partial')).toBeNull();
    release();
    await screen.findByRole('button', { name: t('rc3_s3rec_start_again') });
  });

  it('a complete start says nothing more', async () => {
    toStart();
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start') }));
    await screen.findAllByTestId('step3-person');
    expect(screen.queryByTestId('step3-start-partial')).toBeNull();
  });

  it('with records there, the start is offered again only to who may start', async () => {
    store.add(person('chr_hayun', { ko: '하윤' }, [ageState('st_teen', 'teenager')]));
    show();
    expect(await screen.findByRole('button', { name: t('rc3_s3rec_start_again') })).toBeTruthy();
    cleanup();
    store.startAllowed = false;
    show();
    await screen.findAllByTestId('step3-person');
    expect(screen.queryByTestId('step3-start-again')).toBeNull();
  });

  it('a refusal of the start run again is said beside it', async () => {
    store.add(person('chr_hayun', { ko: '하윤' }, [ageState('st_teen', 'teenager')]));
    store.startRefusal = { status: 409, code: 'series_gate_closed' };
    show();
    fireEvent.click(await screen.findByRole('button', { name: t('rc3_s3rec_start_again') }));
    const again = screen.getByTestId('step3-start-again');
    expect(await within(again).findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_series'));
    expect(screen.queryAllByRole('alert')).toHaveLength(1);
  });
});
