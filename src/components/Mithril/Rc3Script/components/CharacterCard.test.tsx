// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { ToastProvider } from '@/hooks/use-toast';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { cardsByScriptId } from '../utils/step3Cards';
import { FakeStep3Store, ageState, fact, person, storyFact } from '../utils/step3RecordsFake.testkit';
import { CharacterCard } from './CharacterCard';

/**
 * Owner decisions 2026-12-19: the one card beside a character's picture. The story's facts are on it; the rest is typed
 * or guessed by AI; one press approves it; and a change to a decided card asks "this card, or a new version?".
 * On the real hook and API client, against the fake of the record routes.
 */

const t = (key: TranslationKey) => translate(key, 'en');
const design = (en: string) => fact('design', { en }, { by: 'owner:u1' });
const full = {
  apparentAge: design('17'), hairColour: storyFact({ en: 'black' }, 'black hair'), hairStyle: design('long'),
  eyes: design('brown'), build: design('slim'), outfit: design('uniform'),
};

let store: FakeStep3Store;
const approved = vi.fn();

function Harness({ versions = true, notes }: { versions?: boolean; notes?: string[] }) {
  const records = useRc3Step3Records('proj1', true);
  const cards = cardsByScriptId(records.list);
  const card = cards.get('A');
  return card ? <CharacterCard card={card} cards={cards} records={records} projectId="proj1" versions={versions} notes={notes} onApproved={approved} /> : null;
}
function show(props: { versions?: boolean; notes?: string[] } = {}) {
  window.localStorage.setItem('language_override', 'en');
  return render(<LanguageProvider><ToastProvider><Harness {...props} /></ToastProvider></LanguageProvider>);
}
const card = () => screen.findByTestId('character-card');
const row = (el: HTMLElement, field: string) => el.querySelector(`[data-field="${field}"]`) as HTMLElement;
const sent = (action: string) => store.requests.filter((r) => r.path.endsWith(`/${action}`)).map((r) => r.body as { ops?: unknown });

function add(look: Parameters<typeof ageState>[2], isApproved = false) {
  store.add(person('chr_a', { en: 'Ana' }, [ageState('st_now', 'teenager', look)]), { approved: isApproved });
  store.uses = { chr_a: { st_now: ['A'] } };
}

beforeEach(() => {
  store = new FakeStep3Store('u1');
  approved.mockClear();
  vi.stubGlobal('fetch', vi.fn(store.fetch));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('what the story does not say', () => {
  it('is named, and cannot be approved until it is decided; typing it fills everything in one form', async () => {
    const { hairStyle: _a, eyes: _b, ...rest } = full;
    add(rest);
    show();
    const el = await card();
    const open = within(el).getByTestId('character-card-open');
    expect(open.textContent).toContain(`${t('rc3_s3rec_field_hairStyle')}, ${t('rc3_s3rec_field_eyes')}`);
    expect((within(el).getByTestId('character-card-approve') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(open).getByRole('button', { name: t('rc3_card_myself') }));
    const form = within(el).getByTestId('character-card-form');
    fireEvent.change(within(form).getByLabelText(t('rc3_s3rec_field_hairStyle')), { target: { value: 'short bob' } });
    fireEvent.change(within(form).getByLabelText(t('rc3_s3rec_field_eyes')), { target: { value: 'green' } });
    fireEvent.click(within(form).getByRole('button', { name: t('rc3_s3rec_save') }));
    await waitFor(() => expect(sent('change')).toHaveLength(1));
    expect(sent('change')[0].ops).toEqual([
      { op: 'design', where: 'states.st_now.hairStyle', text: { en: 'short bob' } },
      { op: 'design', where: 'states.st_now.eyes', text: { en: 'green' } },
    ]);
    await waitFor(() => expect(within(el).queryByTestId('character-card-open')).toBeNull());
    expect((within(el).getByTestId('character-card-approve') as HTMLButtonElement).disabled).toBe(false);
  });

  it('is filled by AI: a guess that is kept already is free, without one the paid call goes for this card', async () => {
    const { eyes: _b, ...rest } = full;
    add(rest);
    show();
    fireEvent.click(within(await card()).getByTestId('character-card-ai'));
    await waitFor(() => expect(sent('fill')).toHaveLength(1));
    expect(sent('fill')[0]).toMatchObject({ recordKeys: ['chr_a'], guess: true });
    cleanup();

    store.requests.length = 0;
    store.fill = { fillId: 'f', status: 'done', startedAt: null, error: null, stated: 1, guessed: 1, guesses: { chr_a: { st_now: ['eyes'] } } };
    show();
    const el = await card();
    fireEvent.click(within(el).getByTestId('character-card-ai'));
    await waitFor(() => expect(row(el, 'eyes').textContent).toContain('guessed eyes'));
    expect(sent('fill')).toHaveLength(0);
    expect(within(row(el, 'eyes')).getByTestId('step3-origin').textContent).toBe(t('rc3_card_guess'));
    expect(within(row(el, 'eyes')).queryByRole('button', { name: t('rc3_s3rec_accept') })).toBeNull(); // the one Approve takes it
  });
});

describe('approving', () => {
  it('one press takes the guesses as shown, approves the card and hands the new list on', async () => {
    add({ ...full, eyes: fact('suggested', { en: 'green' }) });
    show();
    const el = await card();
    fireEvent.click(within(el).getByTestId('character-card-approve'));
    await waitFor(() => expect(approved).toHaveBeenCalledTimes(1));
    expect(store.approvals).toEqual([{ recordKey: 'chr_a', version: 1, parts: ['record', 'state_st_now'], by: 'owner:u1' }]);
    expect(cardsByScriptId(approved.mock.calls[0][0]).get('A')?.done).toBe(true);
    await waitFor(() => expect(el.dataset.done).toBe('true'));
    expect(within(el).queryByTestId('character-card-approve')).toBeNull();
  });
});

describe('a change to a decided card', () => {
  const edit = async (value: string) => {
    const el = await card();
    fireEvent.click(within(row(el, 'hairStyle')).getByRole('button', { name: t('rc3_s3rec_change') }));
    fireEvent.change(within(row(el, 'hairStyle')).getByLabelText(t('rc3_s3rec_field_hairStyle')), { target: { value } });
    fireEvent.click(within(row(el, 'hairStyle')).getByRole('button', { name: t('rc3_s3rec_save') }));
    return el;
  };

  it('asks first and writes nothing; "new version" keeps the old card and uses the new one here', async () => {
    add(full, true);
    show();
    await edit('cut short');
    const dialog = await screen.findByTestId('character-change-dialog');
    expect(sent('change')).toHaveLength(0);
    expect((within(dialog).getByLabelText(t('rc3_card_version_name')) as HTMLInputElement).value).toBe(t('rc3_card_version_hair'));
    fireEvent.click(within(dialog).getByRole('button', { name: t('rc3_card_change_new_button') }));
    await waitFor(() => expect(sent('use')).toHaveLength(1));
    expect(sent('change')[0].ops).toEqual([
      { op: 'addState', kind: 'condition', modifies: 'st_now', label: { en: t('rc3_card_version_hair') }, look: { hairStyle: { en: 'cut short' } } },
    ]);
    const states = store.pageRecord('chr_a').content!.states!;
    expect(states).toHaveLength(2);
    expect(states[0].appearance.hairStyle).toMatchObject({ text: { en: 'long' } });
    await waitFor(() => expect(screen.getAllByRole('tab')).toHaveLength(2));
    const el = await card();
    await waitFor(() => expect(row(el, 'hairStyle').textContent).toContain('cut short'));
    expect(row(el, 'eyes').textContent).toContain('brown'); // the rest comes from the same person
    expect(el.dataset.done).toBe('false');
  });

  it('"change this card" corrects it, and it needs approval again', async () => {
    add(full, true);
    show();
    const el = await edit('wavy');
    fireEvent.click(within(await screen.findByTestId('character-change-dialog')).getByRole('button', { name: t('rc3_card_change_same_button') }));
    await waitFor(() => expect(row(el, 'hairStyle').textContent).toContain('wavy'));
    expect(store.pageRecord('chr_a').content!.states).toHaveLength(1);
    await waitFor(() => expect(el.dataset.done).toBe('false'));
  });

  it('with versions off, or before the first approval, it is changed without a question', async () => {
    add(full, true);
    show({ versions: false });
    const el = await edit('wavy');
    await waitFor(() => expect(row(el, 'hairStyle').textContent).toContain('wavy'));
    expect(screen.queryByTestId('character-change-dialog')).toBeNull();
  });
});

it('says where a carried card came from, and who looks too much alike', async () => {
  add(full, true);
  store.carried = { chr_a: { title: 'One', episodeNumber: 2 } };
  show({ notes: ['Looks like Bea.'] });
  const el = await card();
  expect(within(el).getByTestId('character-card-carried').textContent).toContain('2');
  expect(el.textContent).toContain('Looks like Bea.');
});
