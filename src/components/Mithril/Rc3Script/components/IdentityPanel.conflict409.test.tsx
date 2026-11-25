// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, F9-1): a save refused with 409 (the record was saved again since the form started) is not resolved
 * until a newer record has been judged against the form that was sent. If the read the hook makes after the 409 fails,
 * or is overtaken by a later read, the card's sent mark stays; the next record newer than the save's base (a "Read
 * again", a background read) is then judged with it: a change the PD made during the save, even a change back to the
 * value saved before, is kept and shown as a conflict, never silently replaced. A read that brings the unchanged base
 * version resolves nothing. Other failures (network, 500, the other 422s) keep fix pass 9's behaviour.
 * The real identity hook and real panels, wired as the sheets page wires them (a card's panel is not rendered while
 * identity assets are off); only the network calls are stand-ins. Every test checks the form shown and the save request
 * actually sent (form and base version).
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
const STALE = () => refused('RECORD_CHANGED', 'record_changed');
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
/** As the sheets page: one hook for every card; the panels are not rendered while identity assets are off. */
function Page({ projectId, enabled, refreshKey, cards }: { projectId: string; enabled: boolean; refreshKey: string; cards: string[] }) {
  const identity = useRc3Identity(projectId, enabled, refreshKey);
  latest = identity;
  if (!enabled) return null;
  return (
    <>
      {cards.map((id) => (
        <IdentityPanel key={id} entityId={id} drawn others={OTHERS} identity={identity} />
      ))}
    </>
  );
}
let shownProps = { projectId: 'p1', enabled: true, refreshKey: 'k1', cards: [A] };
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
const readAgain = (id = A) => screen.getByTestId(`identity-reload-${id}`);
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
  const view = render(page({ projectId: 'p1', enabled: true, refreshKey: 'k1', cards }));
  await ready(records, cards);
  return view;
}
/** A sheet was drawn elsewhere: the page reads the list again (a new refreshKey); it answers `answer`. */
async function backgroundRead(view: ReturnType<typeof render>, answer: Rc3IdentityList | Promise<Rc3IdentityList>) {
  if (answer instanceof Promise) api.fetchRc3Identity.mockReturnValueOnce(answer);
  else api.fetchRc3Identity.mockResolvedValueOnce(answer);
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
async function saveAgain(expected: ReturnType<typeof form>, base: number, id = A, others: Rc3IdentityList['records'] = {}) {
  api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec(expected.inheritsFrom, base + 1, expected) });
  api.fetchRc3Identity.mockResolvedValueOnce(listOf({ ...others, [id]: rec(expected.inheritsFrom, base + 1, expected) }));
  await act(async () => fireEvent.click(saveOf(id)));
  expect(sent().at(-1)).toEqual([id, expected, base]);
}

/**
 * The F9-1 setup: saved C_T v3; the PD chooses C_C and presses Save; while the save is on its way the PD chooses C_T
 * again; the server refuses with 409; the read the hook makes after the 409 fails.
 */
async function refusedAndReadFailed(records: Rc3IdentityList['records'] = { [A]: rec('C_T', 3) }, cards = [A]) {
  const view = await open(records, cards);
  choose('C_C');
  const reply = pressSave();
  choose('C_T');
  api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
  await act(async () => reply.reject(STALE()));
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
  shownProps = { projectId: 'p1', enabled: true, refreshKey: 'k1', cards: [A] };
});
afterEach(cleanup);

describe('F9-1: a 409 whose read afterwards fails or is overtaken stays unresolved until a newer record is judged', () => {
  it('1. the reproduced case: 409, the read after it fails, Read again brings v4 → C_T kept, a conflict; Keep saves C_T on v4', async () => {
    await refusedAndReadFailed();
    expect(errorOn()).toBe(t('rc3_identity_error_changed'));
    expect(latest.listState).toBe('stale');
    // Nothing newer has been read yet: the form equals the saved v3, and there is nothing to judge.
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()).toBeNull();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(readAgain()));
    expect(latest.listState).toBe('ready');
    expect(latest.list?.records[A]?.version).toBe(4);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    expect(unsavedOn()).toBe(true);
    expect(saveOf().disabled).toBe(true);
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_T'), 4);
    expect(sent()).toEqual([
      [A, form('C_C'), 3],
      [A, form('C_T'), 4],
    ]);
  });

  it('2. the read after the 409 still on its way; a later read brings v4 first; then the earlier read fails → the conflict stays', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    const reread = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(reread.promise);
    await act(async () => reply.reject(STALE()));
    await backgroundRead(view, listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    await act(async () => reread.reject(new Error('offline')));
    expect(latest.list?.records[A]?.version).toBe(4);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_T'), 4);
  });

  it('2b. the read after the 409 is overtaken by a later read that answers only after the save settled → still a conflict', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    const reread = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(reread.promise);
    await act(async () => reply.reject(STALE()));
    const later = deferred<Rc3IdentityList>();
    await backgroundRead(view, later.promise);
    // The first read answers, but a later one was asked for: it is not applied, and the save settles.
    await act(async () => reread.resolve(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) })));
    expect(latest.busy).toEqual([]);
    expect(conflictOn()).toBeNull();
    await act(async () => later.resolve(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) })));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    expect(unsavedOn()).toBe(true);
  });

  it('3. an older read answering after a newer one never erases the conflict or puts the older record back', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    const reread = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(reread.promise);
    await act(async () => reply.reject(STALE()));
    await backgroundRead(view, listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    expect(conflictOn()?.textContent).toContain('tab 2');
    await act(async () => reread.resolve(listOf({ [A]: rec('C_T', 3) })));
    expect(latest.list?.records[A]?.version).toBe(4);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_T'), 4);
  });

  it('4. a read that brings the unchanged v3 resolves nothing: the next newer record is still judged as a conflict', async () => {
    const view = await refusedAndReadFailed();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 3) }));
    await act(async () => fireEvent.click(readAgain()));
    expect(latest.listState).toBe('ready');
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()).toBeNull();
    await backgroundRead(view, listOf({ [A]: rec(null, 4, { ageNote: 'tab 2' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
    expect(unsavedOn()).toBe(true);
  });

  it('5a. the conflict resolved with Keep: the next save sends the PD\'s form on v4 and is stored; then nothing is unsaved', async () => {
    await refusedAndReadFailed();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(readAgain()));
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    expect(conflictOn()).toBeNull();
    expect(saveOf().disabled).toBe(false);
    await saveAgain(form('C_T'), 4);
    expect(unsavedOn()).toBe(false);
    expect(conflictOn()).toBeNull();
  });

  it('5b. the conflict resolved with Use the saved settings: the form follows v4; a later edit is saved on v4', async () => {
    await refusedAndReadFailed();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(readAgain()));
    fireEvent.click(screen.getByTestId(`identity-conflict-discard-${A}`));
    expect(selectOf().value).toBe('C_C');
    expect(ageOf().value).toBe('tab 2');
    expect(unsavedOn()).toBe(false);
    typeAge('tab 2, edited');
    await saveAgain(form('C_C', 'tab 2, edited'), 4);
  });

  it('5c. once the newer record has been judged, the 409 is resolved: after Use the saved settings a later v5 is followed (no false conflict)', async () => {
    const view = await refusedAndReadFailed();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(readAgain()));
    fireEvent.click(screen.getByTestId(`identity-conflict-discard-${A}`));
    expect(unsavedOn()).toBe(false);
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5, { ageNote: 'tab 3' }) }));
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('tab 3');
    expect(unsavedOn()).toBe(false);
    typeAge('mine');
    await saveAgain(form('C_T', 'mine'), 5);
  });

  it('6. another card is not touched by A\'s unresolved 409: B saves and is recognised as its own; v4 for A conflicts on A only', async () => {
    const view = await refusedAndReadFailed({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    choose('C_C', B);
    const replyB = pressSave(B);
    typeAge('kid', B);
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 3), [B]: rec('C_C', 3) }));
    await act(async () => replyB.resolve({ record: rec('C_C', 3) }));
    expect(conflictOn(B)).toBeNull();
    expect(ageOf(B).value).toBe('kid');
    expect(unsavedOn(B)).toBe(true);
    await backgroundRead(view, listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }), [B]: rec('C_C', 3) }));
    expect(conflictOn()?.textContent).toContain('tab 2');
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn(B)).toBeNull();
    expect(ageOf(B).value).toBe('kid');
    await saveAgain(form('C_C', 'kid'), 3, B, { [A]: rec('C_C', 4, { ageNote: 'tab 2' }) });
  });

  it('7a. another project: the earlier project\'s unresolved 409 never holds the new project\'s clean form', async () => {
    const view = await refusedAndReadFailed();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 7) }));
    await act(async () => view.rerender(page({ projectId: 'p2' })));
    await ready({ [A]: rec('C_T', 7) }, [A]);
    expect(errorOn()).toBeNull();
    await backgroundRead(view, listOf({ [A]: rec(null, 8, { ageNote: 'p2 tab' }) }));
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('');
    expect(unsavedOn()).toBe(false);
  });

  it('7b. identity assets off and on again (the panel is not rendered while off): the new lifetime follows v4, untouched', async () => {
    const view = await refusedAndReadFailed();
    await act(async () => view.rerender(page({ enabled: false })));
    expect(screen.queryByTestId(`identity-${A}`)).toBeNull();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => view.rerender(page({ enabled: true })));
    await ready({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }, [A]);
    expect(errorOn()).toBeNull();
    typeAge('new');
    await saveAgain(form('C_C', 'new'), 4);
  });

  it('8a. a new save after the unresolved 409 replaces its context: its own 409 and read are judged with the new form', async () => {
    await refusedAndReadFailed();
    typeAge('x');
    const second = pressSave();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => second.reject(STALE()));
    expect(sent()).toEqual([
      [A, form('C_C'), 3],
      [A, form('C_T', 'x'), 3],
    ]);
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('x');
    expect(conflictOn()?.textContent).toContain('tab 2');
    fireEvent.click(screen.getByTestId(`identity-conflict-keep-${A}`));
    await saveAgain(form('C_T', 'x'), 4);
  });

  it('8b. an earlier project\'s save refused with 409 late never touches the later save of the same card: no false conflict', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const old = pressSave();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 7) }));
    await act(async () => view.rerender(page({ projectId: 'p2' })));
    await ready({ [A]: rec('C_T', 7) }, [A]);
    choose('C_C');
    const newer = pressSave();
    typeAge('typed meanwhile');
    await act(async () => old.reject(STALE()));
    expect(errorOn()).toBeNull();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 8) }));
    await act(async () => newer.resolve({ record: rec('C_C', 8) }));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('typed meanwhile');
    expect(unsavedOn()).toBe(true);
    await saveAgain(form('C_C', 'typed meanwhile'), 8);
  });
});

describe('F9-1 does not change the other failures, or duplicate presses (fix pass 9 kept)', () => {
  const failures: Array<[string, () => Error, Rc3IdentityRecord | null]> = [
    ['a network failure', () => new Error('Failed to fetch'), null],
    ['a 500', () => Object.assign(new Error('Internal Server Error'), { status: 500 }), null],
    ['a 422 (a loop) whose read afterwards brings nothing new', () => refused('INHERITS_FROM_LOOP', 'invalid_record'), rec('C_T', 3)],
  ];

  it.each(failures)('9. %s, a change back, then v4: the clean form follows v4 (no false conflict); the next save is on v4', async (_, error, readAfter) => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    if (readAfter) api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: readAfter }));
    await act(async () => reply.reject(error()));
    choose('C_T');
    await backgroundRead(view, listOf({ [A]: rec('C_T', 4, { ageNote: 'other' }) }));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('other');
    expect(unsavedOn()).toBe(false);
    typeAge('mine');
    await saveAgain(form('C_T', 'mine'), 4);
  });

  it('10. two Save presses in one turn: one request; the stored save is the card\'s own; an edit during it stays', async () => {
    await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    choose('C_C');
    const reply = deferred<{ record: Rc3IdentityRecord }>();
    api.saveRc3IdentityRecord.mockReturnValueOnce(reply.promise);
    act(() => {
      fireEvent.click(saveOf());
      fireEvent.click(saveOf());
    });
    expect(sent()).toEqual([[A, form('C_C'), 3]]);
    typeAge('child');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4), [B]: rec('C_T', 2) }));
    await act(async () => reply.resolve({ record: rec('C_C', 4) }));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('child');
    expect(unsavedOn()).toBe(true);
    await saveAgain(form('C_C', 'child'), 4, A, { [B]: rec('C_T', 2) });
  });
});
