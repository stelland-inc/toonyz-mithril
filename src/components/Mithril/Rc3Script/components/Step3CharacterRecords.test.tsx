// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { TRANSLATIONS, interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { FakeStep3Store, ageState, fact, person, storyFact } from '../utils/step3RecordsFake.testkit';
import { ORIGIN_KEYS, Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * Stream G wave 1 (S3-201, M1-9): the character page on the Step 3 records, on the real hook and API client, against the
 * contract-faithful fake of the K-2 routes (`step3RecordsFake.testkit.ts`). Approve and answer are proven against the
 * fake only: the real routes answer `not_available_yet` until Store Phases 5 and 3 (shown here too, with the fake's
 * phases off). The cast is QA-S1's synthetic one (하윤, 미라).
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

const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const suggestion = (ko: string) => fact('suggested', { ko });

/** 하윤: today with a story fact, designs, a suggestion and a missing outfit; as a child with a drawn sheet. 미라: ready. */
function seed() {
  store.add(
    person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [
      ageState(
        'st_now',
        'teenager',
        {
          apparentAge: design('17세'),
          hairColour: storyFact({ ko: '긴 검은 머리' }, '긴 검은 머리'),
          hairStyle: design('긴 생머리'),
          eyes: storyFact({ ko: '짙은 갈색 눈' }, '짙은 갈색 눈'),
          build: suggestion('마른 체형'),
          skin: suggestion('밝은 피부'),
        },
        'card_hayun_now'
      ),
      ageState('st_child', 'young_child', {}, 'card_hayun_child'),
    ], { role: { value: 'main', origin: 'glossary' } })
  );
  store.add(
    person('chr_mira', { ko: '미라', en: 'Mira' }, [
      ageState('st_now', 'middle_aged', {
        apparentAge: design('45세'), hairColour: design('검은 머리'), hairStyle: design('단정히 묶은 머리'),
        eyes: design('검은 눈'), build: design('보통 체형'), outfit: design('앞치마'),
      }),
    ])
  );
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

const cardOf = async (name: string) => {
  const heading = await screen.findByRole('heading', { name });
  return heading.closest('article') as HTMLElement;
};
const rowOf = (card: HTMLElement, field: string) =>
  card.querySelector(`[data-testid="step3-version"] [data-field="${field}"]`) as HTMLElement;
const originOf = (row: HTMLElement) => within(row).getByTestId('step3-origin').textContent;

describe('every value shows its origin', () => {
  it.each(['en', 'ko'] as Lang[])('each row of a version carries one of the origin words (%s)', async (lang) => {
    show(lang);
    const card = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    const rows = Array.from(card.querySelectorAll<HTMLElement>('[data-testid="step3-version"] [data-testid="step3-fact-row"]'));
    expect(rows).toHaveLength(8);
    const words = new Set(Object.values(ORIGIN_KEYS).map((key) => t(key, lang)));
    for (const row of rows) expect(words).toContain(originOf(row));
    expect(originOf(rowOf(card, 'hairColour'))).toBe(t('rc3_s3rec_origin_stated', lang));
    expect(originOf(rowOf(card, 'apparentAge'))).toBe(t('rc3_s3rec_origin_design', lang));
    expect(originOf(rowOf(card, 'build'))).toBe(t('rc3_s3rec_origin_suggestion', lang));
    expect(originOf(rowOf(card, 'outfit'))).toBe(t('rc3_s3rec_origin_not_stated', lang));
    expect(within(rowOf(card, 'hairColour')).getByText(interpolate(t('rc3_s3rec_quote', lang), { quote: '긴 검은 머리' }))).toBeTruthy();
  });

  it('a shared trait is labelled "shared across ages (your rule)", never "from the story"', async () => {
    store.records.get('chr_hayun')!.content.shared = { eyes: storyFact({ ko: '짙은 갈색 눈' }, '짙은 갈색 눈') };
    show();
    const card = await cardOf('Hayun');
    fireEvent.click(within(card).getByRole('tab', { name: new RegExp(t(stageKey('young_child'))) }));
    expect(originOf(rowOf(card, 'eyes'))).toBe(t('rc3_s3rec_origin_shared'));
    expect(within(card).getByRole('region', { name: t('rc3_s3rec_shared_title') })).toBeTruthy();
  });
});

describe('readiness', () => {
  it('a version with a required field missing is not marked ready, and says what to decide', async () => {
    show();
    const card = await cardOf('Hayun');
    const version = within(card).getByTestId('step3-version');
    expect(version.dataset.readiness).toBe('needsInformation');
    expect(within(card).getByTestId('step3-version-status').textContent).toContain(t('rc3_s3rec_ready_needs'));
    expect(within(card).getByTestId('step3-version-status').textContent).toContain(
      interpolate(t('rc3_s3rec_missing'), { fields: [t('rc3_s3rec_field_build'), t('rc3_s3rec_field_outfit')].join(', ') })
    );
    expect(within(card).getByTestId('step3-person-status').textContent).toBe(t('rc3_s3rec_ready_needs'));
    expect(within(card).queryByText(t('rc3_s3rec_ready_ready'), { selector: '[data-testid="step3-version-status"]' })).toBeNull();
    const mira = await cardOf('Mira');
    expect(within(mira).getByTestId('step3-version').dataset.readiness).toBe('ready');
    expect(within(mira).getByTestId('step3-person-status').textContent).toBe(t('rc3_s3rec_ready_ready'));
  });

  it('typing the missing value and accepting the suggestion makes the version a proposal to review, then ready', async () => {
    show();
    let card = await cardOf('Hayun');
    fireEvent.click(within(rowOf(card, 'outfit')).getByRole('button', { name: t('rc3_s3rec_decide') }));
    fireEvent.change(within(rowOf(card, 'outfit')).getByLabelText(t('rc3_s3rec_field_outfit')), { target: { value: '  교복 ' } });
    fireEvent.click(within(rowOf(card, 'outfit')).getByRole('button', { name: t('rc3_s3rec_save') }));
    await waitFor(() => expect(originOf(rowOf(card, 'outfit'))).toBe(t('rc3_s3rec_origin_design')));
    const sent = store.requests.find((r) => r.path.endsWith('/change'))!.body as Record<string, unknown>;
    expect(sent).toMatchObject({ projectId: 'proj1', recordKey: 'chr_hayun', decisions: 1, ops: [{ op: 'design', where: 'states.st_now.outfit', text: { en: '교복' } }] });
    expect(sent).not.toHaveProperty('by');
    expect(String(sent.requestId)).toMatch(/^page_[A-Za-z0-9_-]{8,}$/);
    expect(store.records.get('chr_hayun')!.content.states![0].appearance.outfit).toMatchObject({ origin: 'design', by: 'owner:u1' });

    card = await cardOf('Hayun');
    expect(within(card).getByTestId('step3-version').dataset.readiness).toBe('needsInformation'); // the build is a suggestion
    fireEvent.click(within(rowOf(card, 'build')).getByRole('button', { name: t('rc3_s3rec_accept') }));
    await waitFor(() => expect(within(card).getByTestId('step3-version').dataset.readiness).toBe('toReview'));
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_accept_all') }));
    await waitFor(() => expect(within(card).getByTestId('step3-version').dataset.readiness).toBe('ready'));
    expect(store.records.get('chr_hayun')!.content.states![0].appearance.skin).toMatchObject({ origin: 'design', suggestedBy: 'script:import' });
  });
});

describe("the PD's corrections are facts of the person's record (D7)", () => {
  it('editing a suggestion makes it the PD\'s design; rejecting one leaves it not stated', async () => {
    show('ko');
    const card = await cardOf('하윤');
    fireEvent.click(within(rowOf(card, 'build')).getByRole('button', { name: t('rc3_s3rec_edit', 'ko') }));
    const input = within(rowOf(card, 'build')).getByLabelText(t('rc3_s3rec_field_build', 'ko')) as HTMLInputElement;
    expect(input.value).toBe('마른 체형');
    fireEvent.change(input, { target: { value: '마르고 키 큰 체형' } });
    fireEvent.click(within(rowOf(card, 'build')).getByRole('button', { name: t('rc3_s3rec_save', 'ko') }));
    await waitFor(() => expect(originOf(rowOf(card, 'build'))).toBe(t('rc3_s3rec_origin_design', 'ko')));
    expect(store.records.get('chr_hayun')!.content.states![0].appearance.build).toMatchObject({ text: { ko: '마르고 키 큰 체형' }, suggestedBy: 'script:import' });
    fireEvent.click(within(rowOf(card, 'skin')).getByRole('button', { name: t('rc3_s3rec_reject', 'ko') }));
    await waitFor(() => expect(originOf(rowOf(card, 'skin'))).toBe(t('rc3_s3rec_origin_not_stated', 'ko')));
  });

  it('a design that differs from a story fact needs a reason, and the story value stays shown beside it', async () => {
    show();
    const card = await cardOf('Hayun');
    fireEvent.click(within(rowOf(card, 'hairColour')).getByRole('button', { name: t('rc3_s3rec_differ') }));
    const row = rowOf(card, 'hairColour');
    fireEvent.change(within(row).getByLabelText(t('rc3_s3rec_field_hairColour')), { target: { value: 'silver' } });
    const save = within(row).getByRole('button', { name: t('rc3_s3rec_save') }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(within(row).getByLabelText(t('rc3_s3rec_reason_label')), { target: { value: 'series look' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(originOf(rowOf(card, 'hairColour'))).toBe(t('rc3_s3rec_origin_differs')));
    const after = rowOf(card, 'hairColour');
    expect(after.textContent).toContain('silver');
    expect(after.textContent).toContain(interpolate(t('rc3_s3rec_story_value'), { value: '긴 검은 머리' }));
    expect(after.textContent).toContain(interpolate(t('rc3_s3rec_reason'), { reason: 'series look' }));
    const stored = store.records.get('chr_hayun')!.content.states![0].appearance.hairColour as { text: unknown; origin: string };
    expect(stored).toMatchObject({ origin: 'source', text: { ko: '긴 검은 머리' } });
  });

  it('a change from an older reading is not saved, and the page says so and shows what is there now', async () => {
    show();
    const card = await cardOf('Hayun');
    store.records.get('chr_hayun')!.decisions += 1; // someone else decided meanwhile
    fireEvent.click(within(rowOf(card, 'build')).getByRole('button', { name: t('rc3_s3rec_accept') }));
    expect(await within(card).findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_changed'));
    expect(store.records.get('chr_hayun')!.content.states![0].appearance.build).toMatchObject({ origin: 'suggested' });
  });
});

describe('approving (proven against the fake; the real route waits for Store Phase 5)', () => {
  it('approving a version writes an approval of that version, with its number, and the card says so', async () => {
    show();
    const card = await cardOf('Mira');
    // M1-3 RECORD_FIRST: the first approval of a person carries its own part, and the page says so beforehand.
    expect(within(card).getByTestId('step3-approve-with-person').textContent).toBe(t('rc3_s3rec_approve_with_person'));
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_approve_version') }));
    await waitFor(() => expect(store.approvals).toHaveLength(1));
    expect(store.approvals[0]).toEqual({ recordKey: 'chr_mira', version: 1, parts: ['record', 'state_st_now'], by: 'owner:u1' });
    const sent = store.requests.find((r) => r.path.endsWith('/approve'))!.body;
    expect(sent).toMatchObject({ recordKey: 'chr_mira', version: 1, named: ['record', 'state_st_now'], decisions: 1 });
    await waitFor(() =>
      expect(within(card).getByTestId('step3-version-approval').textContent).toBe(interpolate(t('rc3_s3rec_approved'), { version: 1 }))
    );
    expect(within(card).queryByRole('button', { name: t('rc3_s3rec_approve_version') })).toBeNull();
    expect(within(card).queryByRole('button', { name: t('rc3_s3rec_approve_person') })).toBeNull();
  });

  it("a person's own part alone, then a version after it: each its own approval with its own number", async () => {
    show();
    const card = await cardOf('Hayun');
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_approve_person') }));
    await waitFor(() => expect(store.approvals).toEqual([{ recordKey: 'chr_hayun', version: 1, parts: ['record'], by: 'owner:u1' }]));
    await waitFor(() => expect(within(card).queryByTestId('step3-approve-with-person')).toBeNull());
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_approve_version') }));
    await waitFor(() => expect(store.approvals).toHaveLength(2));
    expect(store.approvals[1]).toEqual({ recordKey: 'chr_hayun', version: 2, parts: ['state_st_now'], by: 'owner:u1' });
  });

  it('the fake keeps M1-3 RECORD_FIRST: a version alone, before its person was ever approved, is refused', async () => {
    const before = store.list().records.find((r) => r.recordKey === 'chr_mira')!;
    const response = await store.fetch('/api/rc3-step3-records/approve', {
      method: 'POST',
      body: JSON.stringify({ recordKey: 'chr_mira', decisions: before.decisions, version: 1, named: ['state_st_now'], requestId: 'page_x1234567' }),
    });
    expect([response.status, (await response.json()).code]).toEqual([409, 'record_first']);
    expect(store.approvals).toEqual([]);
  });

  it('a version changed after its approval says so and can be approved again', async () => {
    store.add(person('chr_dogyeom', { ko: '도겸', en: 'Dogyeom' }, [ageState('st_now', 'young_adult', { outfit: suggestion('후드티') })]), { approved: true });
    show();
    const card = await cardOf('Dogyeom');
    expect(within(card).getByTestId('step3-version-approval').textContent).toBe(interpolate(t('rc3_s3rec_approved'), { version: 1 }));
    fireEvent.click(within(rowOf(card, 'outfit')).getByRole('button', { name: t('rc3_s3rec_accept') }));
    await waitFor(() => expect(within(card).getByTestId('step3-version-approval').textContent).toBe(t('rc3_s3rec_changed')));
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_approve_version') }));
    await waitFor(() => expect(store.approvals).toEqual([{ recordKey: 'chr_dogyeom', version: 2, parts: ['state_st_now'], by: 'owner:u1' }]));
  });

  it('while approving is not available yet (the real route today), nothing is approved and the page says so', async () => {
    store.phase5 = false;
    show('ko');
    const card = await cardOf('미라');
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_approve_version', 'ko') }));
    expect(await within(card).findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_not_available', 'ko'));
    expect(store.approvals).toEqual([]);
    expect(within(card).getByTestId('step3-version-approval').textContent).toBe(t('rc3_s3rec_not_approved', 'ko'));
  });
});

describe('questions on the page (M1-9; proven against the fake; the real route waits for Store Phase 3)', () => {
  const question = () => ({
    name: '하윤', type: 'CHARACTER', role: 'main', from: 'glossary',
    ids: [
      { id: 'C_HAYUN_CHILD', ageCategory: 'young_child', why: 'SAME_ID_OTHER_NAME', candidates: [{ recordKey: 'chr_hayun', stateKey: 'st_child', why: 'same_name' }] },
      { id: 'C_HAYUN_TEEN2', ageCategory: 'teenager', why: 'SEVERAL_STATES', candidates: [{ recordKey: 'chr_hayun', stateKey: null, why: 'same_name' }] },
    ],
  });

  it('"Is this the same as …?" names the person and the version, never an ID', async () => {
    store.questions = [question()];
    show('ko');
    const panel = await screen.findByTestId('step3-questions');
    const items = within(panel).getAllByTestId('step3-question');
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain(
      interpolate(t('rc3_s3rec_q_same_as', 'ko'), {
        name: '하윤', age: t(stageKey('young_child'), 'ko'),
        candidate: interpolate(t('rc3_s3rec_candidate', 'ko'), { name: '하윤', version: t(stageKey('young_child'), 'ko') }),
      })
    );
    expect(items[1].textContent).toContain(interpolate(t('rc3_s3rec_candidate_new_version', 'ko'), { name: '하윤' }));
  });

  it('answering "yes" resolves the question in the record: the ID is attached and the sheet stays attached', async () => {
    store.questions = [question()];
    show();
    const panel = await screen.findByTestId('step3-questions');
    const first = within(panel).getAllByTestId('step3-question')[0];
    fireEvent.click(within(first).getByRole('button', { name: t('rc3_s3rec_q_yes') }));
    await waitFor(() => expect(store.links.get('C_HAYUN_CHILD')).toEqual({ recordKey: 'chr_hayun', stateKey: 'st_child' }));
    expect(store.requests.find((r) => r.path.endsWith('/answer'))!.body).toMatchObject({
      // FR-F1 (first records): the Store finds the question by all of its IDs; the reply names the one it is about
      questionIds: ['C_HAYUN_CHILD', 'C_HAYUN_TEEN2'], reply: { answer: 'same', recordKey: 'chr_hayun', states: { C_HAYUN_CHILD: 'st_child' } },
    });
    await waitFor(() => expect(within(screen.getByTestId('step3-questions')).getAllByTestId('step3-question')).toHaveLength(1));
    const child = store.records.get('chr_hayun')!.content.states!.find((s) => s.stateKey === 'st_child')!;
    expect(child.sheet).toEqual({ cardId: 'card_hayun_child' });
  });

  it('"yes" where no version matches adds a new version to the person; the last answer clears the questions', async () => {
    store.questions = [{ ...question(), ids: [question().ids[1]] }];
    show();
    const panel = await screen.findByTestId('step3-questions');
    fireEvent.click(within(panel).getByRole('button', { name: t('rc3_s3rec_q_yes') }));
    await waitFor(() => expect(screen.queryByTestId('step3-questions')).toBeNull());
    const card = await cardOf('Hayun');
    expect(within(card).getAllByRole('tab')).toHaveLength(3);
    expect(store.answers).toEqual([{ id: 'C_HAYUN_TEEN2', answer: 'same', recordKey: 'chr_hayun', stateKey: 'st_chayunteen2' }]);
  });

  it('"no" takes that person off the question and the question stays; "new character" makes a person', async () => {
    store.questions = [{ ...question(), ids: [question().ids[0]] }];
    show();
    let panel = await screen.findByTestId('step3-questions');
    fireEvent.click(within(panel).getByRole('button', { name: t('rc3_s3rec_q_no') }));
    await waitFor(() => expect(store.answers).toHaveLength(1));
    panel = await screen.findByTestId('step3-questions');
    await waitFor(() =>
      expect(within(panel).getByTestId('step3-question').textContent).toContain(
        interpolate(t('rc3_s3rec_q_none'), { name: '하윤', age: t(stageKey('young_child')) })
      )
    );
    fireEvent.click(within(panel).getByRole('button', { name: t('rc3_s3rec_q_new') }));
    await waitFor(() => expect(screen.queryByTestId('step3-questions')).toBeNull());
    expect(screen.getAllByTestId('step3-person')).toHaveLength(3);
  });

  it('while answering is not available yet (the real route today), the question stays and the page says so', async () => {
    store.phase3 = false;
    store.questions = [question()];
    show();
    const panel = await screen.findByTestId('step3-questions');
    fireEvent.click(within(panel).getAllByRole('button', { name: t('rc3_s3rec_q_yes') })[0]);
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_not_available'));
    expect(within(screen.getByTestId('step3-questions')).getAllByTestId('step3-question')).toHaveLength(2);
    expect(store.links.size).toBe(0);
  });
});

describe('plain words', () => {
  // A key, an ID, or a stored word (an origin, a life stage, a part's name). Plain English words such as "design" are copy.
  const RAW = /chr_|st_now|st_child|card_|C_HAYUN|state_|\b(teenager|young_child|middle_aged|young_adult|source|suggested|unknown|notStated|toReview|needsInformation)\b/;
  /** Each text node apart, so that two texts side by side never hide a word between them. */
  const texts = (root: Node): string[] => {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const out: string[] = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) out.push(node.nodeValue ?? '');
    return out;
  };

  it('the check sees a raw word in one text node', () => {
    const div = document.createElement('div');
    div.innerHTML = '<span>Hayun</span><span>teenager</span>';
    expect(texts(div).some((text) => RAW.test(text))).toBe(true);
    expect(RAW.test(div.textContent ?? '')).toBe(false);
  });

  it.each(['en', 'ko'] as Lang[])('no raw ID, key or stored value in any text, label or title (%s)', async (lang) => {
    store.questions = [
      { name: '하윤', type: 'CHARACTER', role: 'main', from: 'glossary', ids: [{ id: 'C_HAYUN_CHILD', ageCategory: 'young_child', why: 'NO_MATCH', candidates: [{ recordKey: 'chr_hayun', stateKey: 'st_child', why: 'same_name' }] }] },
    ];
    show(lang);
    const card = await cardOf(lang === 'ko' ? '하윤' : 'Hayun');
    for (const tab of within(card).getAllByRole('tab')) {
      fireEvent.click(tab);
      fireEvent.click(within(card).getAllByRole('button', { name: t('rc3_s3rec_decide', lang) })[0]);
      const root = screen.getByTestId('step3-records');
      const shown = [
        ...texts(root),
        ...Array.from(root.querySelectorAll('[aria-label],[title],[alt],[placeholder]')).flatMap((el) =>
          ['aria-label', 'title', 'alt', 'placeholder'].map((a) => el.getAttribute(a) ?? '')
        ),
      ];
      for (const text of shown) expect(text).not.toMatch(RAW);
      fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_cancel', lang) }));
    }
  });

  it('every word of the page has a Korean and an English row, and they differ where words are used', () => {
    const keys = Object.keys(TRANSLATIONS).filter((k) => k.startsWith('rc3_s3rec_')) as TranslationKey[];
    expect(keys.length).toBeGreaterThan(60);
    for (const key of keys) {
      expect(translate(key, 'ko'), key).not.toBe('');
      expect(translate(key, 'en'), key).not.toBe('');
      expect((TRANSLATIONS[key] as Record<string, string>).ko, key).toBeTruthy();
    }
    const same = keys.filter((k) => translate(k, 'ko') === translate(k, 'en'));
    // CC-5: the outfit's name beside its age is a pattern only ("{age} · {outfit}"), the same in both languages.
    expect(same.sort()).toEqual(['rc3_s3rec_candidate', 'rc3_s3rec_no_value', 'rc3_s3rec_outfit_version', 'rc3_s3rec_value_label']);
  });

  it('a record that cannot be read is counted, not shown; with none there is a plain note', async () => {
    store.records.clear();
    const realFetch = store.fetch;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const response = await realFetch(input, init);
      const data = await response.json();
      data.records.push({ recordKey: 'chr_bad', readable: false, changeable: false, content: null, approvedVersion: null, pendingVersion: null, decisions: 0, waiting: [], approvedParts: [] });
      return new Response(JSON.stringify(data), { status: 200 });
    }));
    show();
    expect(await screen.findByText(t('rc3_s3rec_empty'))).toBeTruthy();
    expect(screen.getByText(interpolate(t('rc3_s3rec_unreadable'), { count: 1 }))).toBeTruthy();
  });

  it('a list that could not be read says so and can be read again', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500 })));
    show();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain(t('rc3_s3rec_read_failed'));
    vi.stubGlobal('fetch', vi.fn(store.fetch));
    await act(async () => fireEvent.click(within(alert).getByRole('button', { name: t('rc3_s3rec_read_again') })));
    expect(await cardOf('Hayun')).toBeTruthy();
  });
});

describe('guards the page keeps', () => {
  it('one action at a time, also for two in the same tick', async () => {
    const { result } = renderHook(() => useRc3Step3Records('proj1', true));
    await waitFor(() => expect(result.current.list).not.toBeNull());
    const record = result.current.list!.records.find((r) => r.recordKey === 'chr_mira')!;
    let first: Promise<boolean> | undefined;
    let second: Promise<boolean> | undefined;
    await act(async () => {
      first = result.current.change(record, [{ op: 'reject', where: 'states.st_now.outfit' }], 'x');
      second = result.current.change(record, [{ op: 'reject', where: 'states.st_now.outfit' }], 'x');
      await Promise.all([first, second]);
    });
    expect(await second).toBe(false);
    expect(store.requests.filter((r) => r.path.endsWith('/change'))).toHaveLength(1);
    // Once it ended, the next one goes.
    await act(async () => {
      await result.current.change(record, [{ op: 'reject', where: 'states.st_now.outfit' }], 'x');
    });
    expect(store.requests.filter((r) => r.path.endsWith('/change'))).toHaveLength(2);
  });

  it('a record a newer version of Mithril saved is shown, says so, and offers no change', async () => {
    store.newerRules.add('chr_hayun');
    show();
    const card = await cardOf('Hayun');
    expect(within(card).getByText(t('rc3_s3rec_read_only'))).toBeTruthy();
    const buttons = within(card)
      .getAllByRole('button')
      .filter((b) => b.getAttribute('role') !== 'tab');
    expect(buttons.every((b) => (b as HTMLButtonElement).disabled)).toBe(true);
    expect(within(card).queryByRole('button', { name: t('rc3_s3rec_decide') })).toBeNull();
    const mira = await cardOf('Mira');
    expect((within(mira).getByRole('button', { name: t('rc3_s3rec_approve_version') }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('someone not on the server\'s writers list is told so in its own words, and nothing is saved', async () => {
    store.notAWriter = true;
    show('ko');
    const card = await cardOf('하윤');
    fireEvent.click(within(rowOf(card, 'build')).getByRole('button', { name: t('rc3_s3rec_accept', 'ko') }));
    expect(await within(card).findByRole('alert')).toHaveProperty('textContent', t('rc3_s3rec_fail_not_a_writer', 'ko'));
    expect(t('rc3_s3rec_fail_not_a_writer', 'ko')).not.toBe(t('rc3_s3rec_fail_not_allowed', 'ko'));
    expect(store.records.get('chr_hayun')!.content.states![0].appearance.build).toMatchObject({ origin: 'suggested' });
  });

  it('two versions of one life stage are told apart by number', async () => {
    store.add(person('chr_dogyeom', { ko: '도겸', en: 'Dogyeom' }, [ageState('st_a', 'teenager'), ageState('st_b', 'young_adult'), ageState('st_c', 'teenager')]));
    show();
    const card = await cardOf('Dogyeom');
    const tabs = within(card).getAllByRole('tab').map((tab) => tab.textContent ?? '');
    const teen = t(stageKey('teenager'));
    expect(tabs[0].startsWith(`${teen} (1)`)).toBe(true);
    expect(tabs[1].startsWith(t(stageKey('young_adult')))).toBe(true);
    expect(tabs[1]).not.toContain('(');
    expect(tabs[2].startsWith(`${teen} (2)`)).toBe(true);
  });
});

describe('with the page switch off', () => {
  it('nothing is read', async () => {
    const fetch = vi.fn(store.fetch);
    vi.stubGlobal('fetch', fetch);
    show('en', false);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(fetch).not.toHaveBeenCalled();
    expect(screen.queryByTestId('step3-person')).toBeNull();
  });
});
