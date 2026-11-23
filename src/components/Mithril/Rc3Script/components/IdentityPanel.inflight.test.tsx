// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 8, N1): edits the PD makes while this card's own save is on its way. Three forms meet when
 * the save is stored: the record saved before it, the form sent, and the form now. The record the server stored is the
 * new saved record (and its version the next save's base); what the PD changed after pressing Save stays an unsaved
 * draft on it, field by field, even a change back to the value saved before. The real identity hook and the real panel,
 * wired as the sheets page wires them; only the network calls are stand-ins. Every test checks what is shown AND what
 * the next save sends.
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
const FACE: Rc3IdentityRecord['constraints'] = [{ kind: 'face_hidden' }];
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
function Card({ refreshKey }: { refreshKey: string }) {
  const identity = useRc3Identity('p1', true, refreshKey);
  latest = identity;
  return <IdentityPanel entityId="C_P" drawn others={OTHERS} identity={identity} />;
}
const page = (refreshKey = 'k1') => (
  <LanguageProvider>
    <Card refreshKey={refreshKey} />
  </LanguageProvider>
);

const select = () => screen.getByTestId('identity-variant-C_P') as HTMLSelectElement;
const age = () => screen.getByTestId('identity-age-C_P') as HTMLInputElement;
const face = () => screen.getByTestId('identity-face-hidden-C_P') as HTMLInputElement;
const save = () => screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
const unsaved = () => screen.queryByText(t('studio_form_unsaved')) !== null;
const conflictBox = () => screen.queryByTestId('identity-conflict-C_P');
const errorText = () => screen.queryByTestId('identity-error-C_P')?.textContent ?? null;
const sent = () => api.saveRc3IdentityRecord.mock.calls.map((c) => [c[2], c[3]]);

/**
 * Fix pass 9 (F8-3): a card is ready once its form shows the saved record, not merely once the card appears. The first
 * render with the list still holds the form from before the list arrived (no age field, a conflict box for a moment)
 * until the panel's sync runs; a test that typed into it then could lose the edit to that sync.
 */
async function ready(saved: Rc3IdentityRecord | undefined) {
  await waitFor(() => {
    expect(select().value).toBe(saved?.inheritsFrom ?? '');
    expect(face().checked).toBe(isFaceHidden(saved));
    if (saved?.inheritsFrom) expect(age().value).toBe(saved.ageNote);
    expect(unsaved()).toBe(false);
    expect(conflictBox()).toBeNull();
  });
}

async function open(records: Rc3IdentityList['records']) {
  api.fetchRc3Identity.mockResolvedValueOnce(listOf(records));
  const view = render(page());
  await ready(records.C_P);
  return view;
}

/** Press Save; the save stays on its way until the test answers it. */
function pressSave() {
  const reply = deferred<{ record: Rc3IdentityRecord }>();
  api.saveRc3IdentityRecord.mockReturnValueOnce(reply.promise);
  fireEvent.click(save());
  return reply;
}

/** The server stores the save (`stored`), and the read after it brings `readBack` (default: the stored record). */
async function stored(reply: ReturnType<typeof pressSave>, record: Rc3IdentityRecord, readBack = record) {
  api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: readBack }));
  await act(async () => reply.resolve({ record }));
}

/** The next save sends the form now, on `base`, and is stored. */
async function saveAgain(expected: ReturnType<typeof form>, base: number) {
  api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec(expected.inheritsFrom, base + 1, expected) });
  api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec(expected.inheritsFrom, base + 1, expected) }));
  await act(async () => fireEvent.click(save()));
  expect(sent().at(-1)).toEqual([expected, base]);
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
});
afterEach(cleanup);

describe('N1: edits made while this card\'s own save is on its way (fix pass 8, real hook + real panel)', () => {
  it('the reproduced case: C_T saved, C_C sent, C_T chosen again during the save → C_C saved (v4), C_T an unsaved draft', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    expect(save().disabled).toBe(true);
    fireEvent.change(select(), { target: { value: 'C_T' } });
    await stored(reply, rec('C_C', 4));
    expect(sent()).toEqual([[form('C_C'), 3]]);
    expect(latest.list?.records.C_P).toEqual(rec('C_C', 4));
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    expect(errorText()).toBeNull();
    expect(save().disabled).toBe(false);
    await saveAgain(form('C_T'), 4);
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(false);
  });

  it('the face rule ticked, sent, and unticked during the save: the stored rule is saved, the unticked box a draft', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.click(face());
    const reply = pressSave();
    fireEvent.click(face());
    expect(face().checked).toBe(false);
    await stored(reply, rec('C_T', 4, { constraints: FACE }));
    expect(sent()).toEqual([[form('C_T', '', FACE), 3]]);
    expect(face().checked).toBe(false);
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T'), 4);
  });

  it('the age note changed during the save stays as typed, on the stored version', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(age(), { target: { value: 'teen' } });
    const reply = pressSave();
    fireEvent.change(age(), { target: { value: 'teen, 15' } });
    await stored(reply, rec('C_T', 4, { ageNote: 'teen' }));
    expect(sent()).toEqual([[form('C_T', 'teen'), 3]]);
    expect(age().value).toBe('teen, 15');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T', 'teen, 15'), 4);
  });

  it('the age note emptied again during the save (its value before the save) stays empty, unsaved', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(age(), { target: { value: 'teen' } });
    const reply = pressSave();
    fireEvent.change(age(), { target: { value: '' } });
    await stored(reply, rec('C_T', 4, { ageNote: 'teen' }));
    expect(age().value).toBe('');
    expect(unsaved()).toBe(true);
    await saveAgain(form('C_T', ''), 4);
  });

  it('several fields changed during one save: each keeps the PD\'s value; the next save sends all of them on v4', async () => {
    await open({ C_P: rec('C_T', 3, { ageNote: 'teen' }) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    fireEvent.change(age(), { target: { value: 'child' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    fireEvent.change(age(), { target: { value: 'teen' } });
    fireEvent.click(face());
    await stored(reply, rec('C_C', 4, { ageNote: 'child' }));
    expect(sent()).toEqual([[form('C_C', 'child'), 3]]);
    expect(select().value).toBe('C_T');
    expect(age().value).toBe('teen');
    expect(face().checked).toBe(true);
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T', 'teen', FACE), 4);
  });

  it('several fields all changed back to the record saved before, during one save: all stay, unsaved, on v4', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    fireEvent.change(age(), { target: { value: 'child' } });
    fireEvent.click(face());
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    fireEvent.change(age(), { target: { value: '' } });
    fireEvent.click(face());
    await stored(reply, rec('C_C', 4, { ageNote: 'child', constraints: FACE }));
    expect(sent()).toEqual([[form('C_C', 'child', FACE), 3]]);
    expect(select().value).toBe('C_T');
    expect(age().value).toBe('');
    expect(face().checked).toBe(false);
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T'), 4);
  });

  it('only the changed field is kept: an untouched field takes the value the server stored (cleaned)', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(age(), { target: { value: '  teen  ' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_C' } });
    // The server trims the age note; the PD did not touch it after Save, so the stored value is shown.
    await stored(reply, rec('C_T', 4, { ageNote: 'teen' }));
    expect(select().value).toBe('C_C');
    expect(age().value).toBe('teen');
    expect(unsaved()).toBe(true);
    await saveAgain(form('C_C', 'teen'), 4);
  });

  it('a field changed during the save and then set to the value sent: nothing is left unsaved once stored', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: '' } });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    await stored(reply, rec('C_C', 4));
    expect(select().value).toBe('C_C');
    expect(unsaved()).toBe(false);
    expect(save().disabled).toBe(true);
    expect(conflictBox()).toBeNull();
  });

  it('no edit during the save: the stored record is shown as saved, as before', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    await stored(reply, rec('C_C', 4));
    expect(select().value).toBe('C_C');
    expect(unsaved()).toBe(false);
    expect(save().disabled).toBe(true);
  });
});

describe('N1: a save that is not stored keeps the form as it is now (fix pass 8)', () => {
  it('network failure: the form now (with the edit made during the save) stays, unsaved; the next save is on v3', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(age(), { target: { value: 'child' } });
    await act(async () => reply.reject(new Error('Request failed')));
    expect(errorText()).toBe('Request failed');
    expect(select().value).toBe('C_C');
    expect(age().value).toBe('child');
    expect(unsaved()).toBe(true);
    expect(latest.list?.records.C_P?.version).toBe(3);
    await saveAgain(form('C_C', 'child'), 3);
  });

  it('409 after a change back during the save: the change stays and the newer record is a conflict, never adopted silently', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    // Another tab saved version 4 meanwhile; this save is refused and the page reads the records again.
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec(null, 4, { ageNote: 'tab 2' }) }));
    await act(async () => reply.reject(refused('RECORD_CHANGED', 'record_changed')));
    expect(errorText()).toBe(t('rc3_identity_error_changed'));
    expect(select().value).toBe('C_T');
    expect(conflictBox()?.textContent).toContain('tab 2');
    expect(save().disabled).toBe(true);
    fireEvent.click(screen.getByTestId('identity-conflict-keep-C_P'));
    await saveAgain(form('C_T'), 4);
  });

  it('409 with an edit made during the save: the edit stays, the conflict asks the PD', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(age(), { target: { value: 'child' } });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 4, { ageNote: 'tab 2' }) }));
    await act(async () => reply.reject(refused('RECORD_CHANGED', 'record_changed')));
    expect(select().value).toBe('C_C');
    expect(age().value).toBe('child');
    expect(conflictBox()?.textContent).toContain('tab 2');
    fireEvent.click(screen.getByTestId('identity-conflict-discard-C_P'));
    expect(age().value).toBe('tab 2');
    expect(unsaved()).toBe(false);
  });

  it('422 (a loop) with an edit made during the save: the form now stays, worded, nothing saved', async () => {
    await open({ C_P: rec('C_T', 3), C_C: rec(null, 1) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(age(), { target: { value: 'child' } });
    // Another tab linked C_C to this card; the server refuses the loop, and the page reads the records again.
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 3), C_C: rec('C_P', 2) }));
    await act(async () => reply.reject(refused('INHERITS_FROM_LOOP', 'invalid_record')));
    expect(errorText()).toBe(t('rc3_identity_error_loop'));
    expect(select().value).toBe('C_C');
    expect(age().value).toBe('child');
    expect(unsaved()).toBe(true);
    expect(latest.list?.records.C_P?.version).toBe(3);
    expect(save().disabled).toBe(true);
  });
});

describe('N1: background reads around the save (fix pass 8)', () => {
  it('a background read that answers BEFORE the save\'s reply, with the stored record: the change back stays a draft', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    // A sheet was drawn elsewhere; the server already stored this save, so the read brings version 4.
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 4) }));
    await act(async () => view.rerender(page('k2')));
    expect(latest.list?.records.C_P?.version).toBe(4);
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await stored(reply, rec('C_C', 4));
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T'), 4);
  });

  it('a background read that answers BEFORE the reply with the record as it was (v3): nothing changes; then the save lands', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 3) }));
    await act(async () => view.rerender(page('k2')));
    expect(select().value).toBe('C_T');
    await stored(reply, rec('C_C', 4));
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T'), 4);
  });

  it('a background read that answers AFTER the reply (v4 again): the draft stays', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    await stored(reply, rec('C_C', 4));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 4) }));
    await act(async () => view.rerender(page('k2')));
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T'), 4);
  });

  it('the read after the save fails: the stored record (v4) is the basis; the change back stays a draft', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
    await act(async () => reply.resolve({ record: rec('C_C', 4) }));
    expect(latest.listState).toBe('stale');
    expect(select().value).toBe('C_T');
    expect(unsaved()).toBe(true);
    expect(conflictBox()).toBeNull();
    await saveAgain(form('C_T'), 4);
  });

  it('a newer record from another session arrives while the save is on its way: a conflict over the PD\'s form, never adopted', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    fireEvent.change(select(), { target: { value: 'C_T' } });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec(null, 4, { ageNote: 'tab 2' }) }));
    await act(async () => view.rerender(page('k2')));
    expect(select().value).toBe('C_T');
    expect(conflictBox()?.textContent).toContain('tab 2');
    // This save was based on version 3, so the server refuses it.
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec(null, 4, { ageNote: 'tab 2' }) }));
    await act(async () => reply.reject(refused('RECORD_CHANGED', 'record_changed')));
    expect(select().value).toBe('C_T');
    expect(conflictBox()?.textContent).toContain('tab 2');
    fireEvent.click(screen.getByTestId('identity-conflict-keep-C_P'));
    await saveAgain(form('C_T'), 4);
  });

  it('a newer record from another session while the save is on its way, no edit since: a conflict over the form sent', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const reply = pressSave();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 4, { ageNote: 'tab 2' }) }));
    await act(async () => view.rerender(page('k2')));
    expect(select().value).toBe('C_C');
    expect(conflictBox()?.textContent).toContain('tab 2');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 4, { ageNote: 'tab 2' }) }));
    await act(async () => reply.reject(refused('RECORD_CHANGED', 'record_changed')));
    fireEvent.click(screen.getByTestId('identity-conflict-discard-C_P'));
    expect(select().value).toBe('C_T');
    expect(age().value).toBe('tab 2');
    expect(unsaved()).toBe(false);
  });
});

describe('F8-3: open() waits until the form shows the saved record (fix pass 9)', () => {
  it('an age note typed at once after open() is kept and sent', async () => {
    await open({ C_P: rec('C_T', 3, { ageNote: 'teen' }) });
    fireEvent.change(age(), { target: { value: 'teen, 15' } });
    expect(age().value).toBe('teen, 15');
    expect(unsaved()).toBe(true);
    await saveAgain(form('C_T', 'teen, 15'), 3);
  });

  it('a face rule ticked at once after open() is kept and sent', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.click(face());
    expect(face().checked).toBe(true);
    expect(unsaved()).toBe(true);
    await saveAgain(form('C_T', '', FACE), 3);
  });

  it('the initial form is the saved record, clean: every field shown, nothing unsaved, no conflict, Save off', async () => {
    await open({ C_P: rec('C_C', 3, { ageNote: 'child', constraints: FACE }) });
    expect(select().value).toBe('C_C');
    expect(age().value).toBe('child');
    expect(face().checked).toBe(true);
    expect(unsaved()).toBe(false);
    expect(conflictBox()).toBeNull();
    expect(save().disabled).toBe(true);
  });

  it('a draft made at once after open() survives a read of the same record (the form is restored, not reset)', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(age(), { target: { value: 'teen' } });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 3) }));
    await act(async () => view.rerender(page('k2')));
    expect(age().value).toBe('teen');
    expect(unsaved()).toBe(true);
    await saveAgain(form('C_T', 'teen'), 3);
  });

  it('a slow first read: the card is not ready while the read is on its way; once ready, an edit at once is kept', async () => {
    const first = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(first.promise);
    render(page());
    let isReady = false;
    const waiting = ready(rec('C_T', 3, { ageNote: 'teen' })).then(() => {
      isReady = true;
    });
    await act(async () => {});
    expect(isReady).toBe(false);
    expect(screen.queryByTestId('identity-C_P')).toBeNull();
    await act(async () => first.resolve(listOf({ C_P: rec('C_T', 3, { ageNote: 'teen' }) })));
    await waiting;
    fireEvent.change(age(), { target: { value: 'teen, 15' } });
    expect(age().value).toBe('teen, 15');
    await saveAgain(form('C_T', 'teen, 15'), 3);
  });

  it('a background read started at once after open(): an edit made while it is on its way is kept', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    const reread = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(reread.promise);
    await act(async () => view.rerender(page('k2')));
    expect(latest.listState).toBe('reloading');
    fireEvent.change(age(), { target: { value: 'teen' } });
    await act(async () => reread.resolve(listOf({ C_P: rec('C_T', 3) })));
    expect(latest.listState).toBe('ready');
    expect(age().value).toBe('teen');
    expect(unsaved()).toBe(true);
    await saveAgain(form('C_T', 'teen'), 3);
  });
});
