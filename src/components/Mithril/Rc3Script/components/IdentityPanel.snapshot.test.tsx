// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 9): the form a card sent to Save (its "sent" mark).
 * F8-1: a save that failed is fully handled once the panel has rendered after it; from then on its mark no longer
 * holds a clean form against an unrelated later record (which a clean form follows, as fix passes 5–7 do). Records
 * that arrive while the save is on its way, or with its failure (the read after a 409), are still judged with it, so
 * an edit made during the save is never silently replaced (N1).
 * F8-2: only a save the hook accepted and sent records a mark; a press the hook refuses (a second press in the same
 * turn) records nothing, so the first save is still recognised as the card's own when it is stored.
 * The real identity hook and real panels, wired as the sheets page wires them; only the network calls are stand-ins.
 * Every test checks the form shown and the save request actually sent (form and base version).
 */
const api = vi.hoisted(() => ({
  fetchRc3Identity: vi.fn(),
  saveRc3IdentityRecord: vi.fn(),
  cutRc3Crops: vi.fn(),
  decideRc3Crops: vi.fn(),
}));
vi.mock('@/lib/rc3/rc3Identity', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3Identity')>()),
  ...api,
}));

import { useRc3Identity, type UseRc3Identity } from '../hooks/useRc3Identity';
import { IdentityPanel } from './IdentityPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const OTHERS = [
  { id: 'C_T', label: 'Pia (teen)' },
  { id: 'C_C', label: 'Pia (child)' },
];
const A = 'C_P';
const B = 'C_X';
const listOf = (records: Rc3IdentityList['records']): Rc3IdentityList => ({ rows: [], records, findings: [] });
const rec = (inheritsFrom: string | null, version: number, extra: Partial<Rc3IdentityRecord> = {}): Rc3IdentityRecord => ({
  inheritsFrom,
  ageNote: '',
  constraints: [],
  version,
  ...extra,
});
/** The form as Save sends it (the record without its version). */
const form = (inheritsFrom: string | null, ageNote = '', constraints: Rc3IdentityRecord['constraints'] = []) => ({
  inheritsFrom,
  ageNote,
  constraints,
});
const refused = (message: string, code: string) => Object.assign(new Error(message), { code });
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

let latest: UseRc3Identity;
function Page({ projectId, refreshKey, cards }: { projectId: string; refreshKey: string; cards: string[] }) {
  const identity = useRc3Identity(projectId, true, refreshKey);
  latest = identity;
  return (
    <>
      {cards.map((id) => (
        <IdentityPanel key={id} entityId={id} drawn others={OTHERS} identity={identity} />
      ))}
    </>
  );
}
let shownProps = { projectId: 'p1', refreshKey: 'k1', cards: [A] };
const page = (props: Partial<typeof shownProps> = {}) => {
  shownProps = { ...shownProps, ...props };
  return (
    <LanguageProvider>
      <Page {...shownProps} />
    </LanguageProvider>
  );
};

const card = (id: string) => within(screen.getByTestId(`identity-${id}`));
const selectOf = (id = A) => screen.getByTestId(`identity-variant-${id}`) as HTMLSelectElement;
const ageOf = (id = A) => screen.getByTestId(`identity-age-${id}`) as HTMLInputElement;
const faceOf = (id = A) => screen.getByTestId(`identity-face-hidden-${id}`) as HTMLInputElement;
const saveOf = (id = A) => card(id).getByText(t('rc3_identity_save')) as HTMLButtonElement;
const choose = (base: string, id = A) => fireEvent.change(selectOf(id), { target: { value: base } });
const typeAge = (value: string, id = A) => fireEvent.change(ageOf(id), { target: { value } });
const unsavedOn = (id = A) => card(id).queryByText(t('studio_form_unsaved')) !== null;
const conflictOn = (id = A) => screen.queryByTestId(`identity-conflict-${id}`);
const errorOn = (id = A) => screen.queryByTestId(`identity-error-${id}`)?.textContent ?? null;
/** Every save request sent so far, as [card, form, base version]. */
const sent = () => api.saveRc3IdentityRecord.mock.calls.map((c) => [c[1], c[2], c[3]]);

/** The cards are ready once each form shows its saved record (fix pass 9, F8-3). */
async function ready(records: Rc3IdentityList['records'], cards: string[]) {
  await waitFor(() => {
    for (const id of cards) {
      const record = records[id];
      expect(selectOf(id).value).toBe(record?.inheritsFrom ?? '');
      expect(faceOf(id).checked).toBe(isFaceHidden(record));
      if (record?.inheritsFrom) expect(ageOf(id).value).toBe(record.ageNote);
      expect(unsavedOn(id)).toBe(false);
      expect(conflictOn(id)).toBeNull();
    }
  });
}
async function open(records: Rc3IdentityList['records'], cards = [A]) {
  api.fetchRc3Identity.mockResolvedValueOnce(listOf(records));
  const view = render(page({ projectId: 'p1', refreshKey: 'k1', cards }));
  await ready(records, cards);
  return view;
}
/** A sheet was drawn elsewhere: the page reads the list again (a new refreshKey), and it answers `records`. */
async function backgroundRead(view: ReturnType<typeof render>, records: Rc3IdentityList['records']) {
  api.fetchRc3Identity.mockResolvedValueOnce(listOf(records));
  await act(async () => view.rerender(page({ refreshKey: `${shownProps.refreshKey}+` })));
}
/** Press Save on a card; the save stays on its way until the test answers it. */
function pressSave(id = A) {
  const reply = deferred<{ record: Rc3IdentityRecord }>();
  api.saveRc3IdentityRecord.mockReturnValueOnce(reply.promise);
  fireEvent.click(saveOf(id));
  return reply;
}
/** The next save sends the form now, on `base`, and is stored. */
async function saveAgain(expected: ReturnType<typeof form>, base: number, id = A) {
  api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec(expected.inheritsFrom, base + 1, expected) });
  api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [id]: rec(expected.inheritsFrom, base + 1, expected) }));
  await act(async () => fireEvent.click(saveOf(id)));
  expect(sent().at(-1)).toEqual([id, expected, base]);
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
  shownProps = { projectId: 'p1', refreshKey: 'k1', cards: [A] };
});
afterEach(cleanup);

describe('F8-1: a failed save, then a clean form and a newer record from elsewhere (fix pass 9)', () => {
  const failures: Array<[string, () => Error, Rc3IdentityRecord | null, () => string]> = [
    ['a network failure', () => new Error('Failed to fetch'), null, () => 'Failed to fetch'],
    ['a 500', () => Object.assign(new Error('Internal Server Error'), { status: 500 }), null, () => 'Internal Server Error'],
    [
      'a 422 whose read afterwards brings no newer record',
      () => refused('INHERITS_FROM_UNKNOWN', 'invalid_record'),
      rec('C_T', 3),
      () => t('rc3_identity_error_unknown_base'),
    ],
  ];

  it.each(failures)('the reproduced case with %s: the clean form follows v4; no conflict; the next save is on v4', async (_, error, readAfter, message) => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    if (readAfter) api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: readAfter }));
    await act(async () => reply.reject(error()));
    expect(errorOn()).toBe(message());
    expect(sent()).toEqual([[A, form('C_C'), 3]]);
    choose('C_T');
    expect(unsavedOn()).toBe(false);
    await backgroundRead(view, { [A]: rec('C_T', 4, { ageNote: 'other' }) });
    expect(conflictOn()).toBeNull();
    expect(unsavedOn()).toBe(false);
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('other');
    expect(saveOf().disabled).toBe(true);
    typeAge('mine');
    await saveAgain(form('C_T', 'mine'), 4);
  });

  it('a failed save, a read of the same record, then v4: the clean form follows v4', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    await act(async () => reply.reject(new Error('Failed to fetch')));
    choose('C_T');
    await backgroundRead(view, { [A]: rec('C_T', 3) });
    expect(unsavedOn()).toBe(false);
    await backgroundRead(view, { [A]: rec('C_C', 4, { ageNote: 'other' }) });
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('C_C');
    expect(ageOf().value).toBe('other');
    expect(unsavedOn()).toBe(false);
  });

  it('a failed save with its edit still in the form, then v4: a conflict over the edit (Keep saves it on v4)', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    await act(async () => reply.reject(new Error('Failed to fetch')));
    await backgroundRead(view, { [A]: rec('C_T', 4, { ageNote: 'other' }) });
    expect(selectOf().value).toBe('C_C');
    expect(conflictOn()?.textContent).toContain('other');
    expect(saveOf().disabled).toBe(true);
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_C'), 4);
  });

  it('the same, and Use the saved settings: the form follows v4', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    await act(async () => reply.reject(new Error('Failed to fetch')));
    await backgroundRead(view, { [A]: rec('C_T', 4, { ageNote: 'other' }) });
    fireEvent.click(screen.getByTestId(`identity-conflict-discard-${A}`));
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('other');
    expect(unsavedOn()).toBe(false);
    expect(conflictOn()).toBeNull();
  });
});

describe('F8-1: what a failed save must still protect (N1, fix pass 9)', () => {
  it('409 after a change back during the save: the change stays, and the newer record is a conflict', async () => {
    await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec(null, 4, { ageNote: 'tab 2' }) }));
    await act(async () => reply.reject(refused('RECORD_CHANGED', 'record_changed')));
    expect(errorOn()).toBe(t('rc3_identity_error_changed'));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    expect(saveOf().disabled).toBe(true);
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_T'), 4);
  });

  it('409 with another edit still in the form: the edit stays, and the newer record is a conflict', async () => {
    await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    typeAge('child');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 4, { ageNote: 'tab 2' }) }));
    await act(async () => reply.reject(refused('RECORD_CHANGED', 'record_changed')));
    expect(selectOf().value).toBe('C_C');
    expect(ageOf().value).toBe('child');
    expect(conflictOn()?.textContent).toContain('tab 2');
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_C', 'child'), 4);
  });

  it('a newer record read while the save is on its way, then the save fails: still a conflict over the change back', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    await backgroundRead(view, { [A]: rec(null, 4, { ageNote: 'tab 2' }) });
    expect(conflictOn()?.textContent).toContain('tab 2');
    await act(async () => reply.reject(new Error('Failed to fetch')));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    expect(saveOf().disabled).toBe(true);
    fireEvent.click(screen.getByTestId(`identity-conflict-discard-${A}`));
    expect(selectOf().value).toBe('');
    expect(ageOf).toThrow();
    expect(unsavedOn()).toBe(false);
  });

  it('a read asked for during the save that answers after the failure: the clean form follows it', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    const late = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(late.promise);
    await act(async () => view.rerender(page({ refreshKey: 'k2' })));
    await act(async () => reply.reject(new Error('Failed to fetch')));
    choose('C_T');
    await act(async () => late.resolve(listOf({ [A]: rec('C_T', 4, { ageNote: 'other' }) })));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('other');
    expect(unsavedOn()).toBe(false);
  });

  it('a failed save is never taken for a stored one: another session stores exactly the form sent → a conflict over the later edit', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    await act(async () => reply.reject(new Error('Failed to fetch')));
    typeAge('child');
    // Version 4 with the very values this card sent (base + 1, same form): it is not this card's save, which failed.
    await backgroundRead(view, { [A]: rec('C_C', 4) });
    expect(conflictOn()).not.toBeNull();
    expect(ageOf().value).toBe('child');
    expect(unsavedOn()).toBe(true);
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_C', 'child'), 4);
  });
});

describe('F8-1: a new save after a failed one (fix pass 9)', () => {
  it('a failed save, then a new save of the same card: the new one is recognised as the card\'s own; an edit during it stays', async () => {
    await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const first = pressSave();
    await act(async () => first.reject(new Error('Failed to fetch')));
    const second = pressSave();
    typeAge('child');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4) }));
    await act(async () => second.resolve({ record: rec('C_C', 4) }));
    expect(sent()).toEqual([
      [A, form('C_C'), 3],
      [A, form('C_C'), 3],
    ]);
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('child');
    expect(unsavedOn()).toBe(true);
    await saveAgain(form('C_C', 'child'), 4);
  });

  it('an earlier lifetime\'s save failing late never retires the later save\'s mark: no false conflict', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const old = pressSave();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 7) }));
    await act(async () => view.rerender(page({ projectId: 'p2' })));
    await ready({ [A]: rec('C_T', 7) }, [A]);
    choose('C_C');
    const newer = pressSave();
    typeAge('typed meanwhile');
    await act(async () => old.reject(new Error('Failed to fetch')));
    expect(errorOn()).toBeNull();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 8) }));
    await act(async () => newer.resolve({ record: rec('C_C', 8) }));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('typed meanwhile');
    expect(unsavedOn()).toBe(true);
    await saveAgain(form('C_C', 'typed meanwhile'), 8);
  });
});

describe('F8-2: two presses in one turn; only the save the hook sent records a mark (fix pass 9)', () => {
  /** Saves wait until the test answers them; `replies[i]` answers the i-th request. */
  let replies: Array<ReturnType<typeof deferred<{ record: Rc3IdentityRecord }>>>;
  beforeEach(() => {
    replies = [];
    api.saveRc3IdentityRecord.mockImplementation(() => {
      const reply = deferred<{ record: Rc3IdentityRecord }>();
      replies.push(reply);
      return reply.promise;
    });
  });

  it('two Save presses in one turn: one request; the stored save is the card\'s own (no false conflict); an edit during it stays', async () => {
    await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    choose('C_C');
    act(() => {
      fireEvent.click(saveOf());
      fireEvent.click(saveOf());
    });
    expect(sent()).toEqual([[A, form('C_C'), 3]]);
    expect(saveOf().disabled).toBe(true);
    typeAge('child');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4), [B]: rec('C_T', 2) }));
    await act(async () => replies[0].resolve({ record: rec('C_C', 4) }));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('child');
    expect(unsavedOn()).toBe(true);
    expect(saveOf().disabled).toBe(false);
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 5, { ageNote: 'child' }) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 5, { ageNote: 'child' }), [B]: rec('C_T', 2) }));
    await act(async () => fireEvent.click(saveOf()));
    expect(sent()).toEqual([
      [A, form('C_C'), 3],
      [A, form('C_C', 'child'), 4],
    ]);
  });

  it('two direct calls in one turn: the first is accepted (its onSent called once), the second refused before anything is recorded', async () => {
    await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    const onSent1 = vi.fn();
    const onSent2 = vi.fn();
    let first!: Promise<boolean>;
    let second!: Promise<boolean>;
    act(() => {
      first = latest.saveRecord(A, form('C_C'), 3, onSent1);
      second = latest.saveRecord(A, form('C_C'), 3, onSent2);
    });
    expect(onSent1).toHaveBeenCalledTimes(1);
    expect(onSent2).not.toHaveBeenCalled();
    expect(sent()).toEqual([[A, form('C_C'), 3]]);
    // Refused at once (a sent one would still be on its way; checked without waiting on it).
    expect(await Promise.race([second, Promise.resolve('still on its way')])).toBe(false);
    expect(latest.busy).toEqual([A]);
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4), [B]: rec('C_T', 2) }));
    await act(async () => replies[0].resolve({ record: rec('C_C', 4) }));
    expect(await first).toBe(true);
    expect(latest.busy).toEqual([]);
  });

  it('another card saves in the same turn: one request per card, each recognised as its own', async () => {
    await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    choose('C_C');
    choose('C_C', B);
    act(() => {
      fireEvent.click(saveOf());
      fireEvent.click(saveOf());
      fireEvent.click(saveOf(B));
    });
    expect(sent()).toEqual([
      [A, form('C_C'), 3],
      [B, form('C_C'), 2],
    ]);
    typeAge('child');
    typeAge('kid', B);
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 3), [B]: rec('C_C', 3) }));
    await act(async () => replies[1].resolve({ record: rec('C_C', 3) }));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4), [B]: rec('C_C', 3) }));
    await act(async () => replies[0].resolve({ record: rec('C_C', 4) }));
    for (const [id, age] of [[A, 'child'], [B, 'kid']] as const) {
      expect(conflictOn(id)).toBeNull();
      expect(ageOf(id).value).toBe(age);
      expect(unsavedOn(id)).toBe(true);
    }
  });

  it('a save that throws at once clears only its own card\'s mark: B stays busy, A can retry', async () => {
    await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    choose('C_C', B);
    fireEvent.click(saveOf(B));
    choose('C_C');
    api.saveRc3IdentityRecord.mockImplementationOnce(() => {
      throw new Error('boom');
    });
    await act(async () => fireEvent.click(saveOf()));
    expect(errorOn()).toBe('boom');
    expect(latest.busy).toEqual([B]);
    expect(saveOf().disabled).toBe(false);
    expect(saveOf(B).disabled).toBe(true);
    expect(unsavedOn()).toBe(true);
    fireEvent.click(saveOf());
    expect(sent()).toEqual([
      [B, form('C_C'), 2],
      [A, form('C_C'), 3],
      [A, form('C_C'), 3],
    ]);
    expect(latest.busy).toEqual([B, A]);
  });
});
