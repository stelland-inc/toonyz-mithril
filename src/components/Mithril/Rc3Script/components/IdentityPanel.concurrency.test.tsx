// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 8, N2 and N6): saves on two cards at once. Each card has its own busy mark, held by the
 * request that set it: one card's save finishing never re-enables another card's Save, a card cannot send a second
 * save while its first is on its way, and a save of an earlier lifetime (another project) finishing late never clears
 * the mark, or the sent form, of a later save. Two cards on one real identity hook, as the sheets page renders them;
 * only the network calls are stand-ins. Every test checks the buttons AND the requests actually sent.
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
function Page({ projectId }: { projectId: string }) {
  const identity = useRc3Identity(projectId, true, 'k1');
  latest = identity;
  return (
    <>
      <IdentityPanel entityId={A} drawn others={OTHERS} identity={identity} />
      <IdentityPanel entityId={B} drawn others={OTHERS} identity={identity} />
    </>
  );
}
const page = (projectId = 'p1') => (
  <LanguageProvider>
    <Page projectId={projectId} />
  </LanguageProvider>
);

const card = (id: string) => within(screen.getByTestId(`identity-${id}`));
const saveOf = (id: string) => card(id).getByText(t('rc3_identity_save')) as HTMLButtonElement;
const choose = (id: string, base: string) => fireEvent.change(screen.getByTestId(`identity-variant-${id}`), { target: { value: base } });
const ageOf = (id: string) => screen.getByTestId(`identity-age-${id}`) as HTMLInputElement;
const unsavedOn = (id: string) => card(id).queryByText(t('studio_form_unsaved')) !== null;
const conflictOn = (id: string) => screen.queryByTestId(`identity-conflict-${id}`);
const errorOn = (id: string) => screen.queryByTestId(`identity-error-${id}`)?.textContent ?? null;
/** Every save request sent so far, as [project, card, base version]. */
const requests = () => api.saveRc3IdentityRecord.mock.calls.map((c) => [c[0], c[1], c[3]]);

/** Each save request waits until the test answers it; `replies[i]` answers the i-th request. */
let replies: Array<ReturnType<typeof deferred<{ record: Rc3IdentityRecord }>>>;
/** What every list read answers (the records as saved now). */
let saved: Rc3IdentityList['records'];

/**
 * Fix pass 9 (F8-3): a card is ready once its form shows the saved record, not merely once the card appears. The first
 * render with the list still holds the form from before the list arrived (no age field, a conflict box for a moment)
 * until the panel's sync runs; a test that typed into it then could lose the edit to that sync.
 */
async function ready(records: Rc3IdentityList['records']) {
  await waitFor(() => {
    for (const id of [A, B]) {
      const record = records[id];
      expect((screen.getByTestId(`identity-variant-${id}`) as HTMLSelectElement).value).toBe(record?.inheritsFrom ?? '');
      expect((screen.getByTestId(`identity-face-hidden-${id}`) as HTMLInputElement).checked).toBe(isFaceHidden(record));
      if (record?.inheritsFrom) expect(ageOf(id).value).toBe(record.ageNote);
      expect(unsavedOn(id)).toBe(false);
      expect(conflictOn(id)).toBeNull();
    }
  });
}

async function open(records: Rc3IdentityList['records'], projectId = 'p1') {
  saved = records;
  const view = render(page(projectId));
  await ready(records);
  return view;
}
/** The server stores request `i` as `record`, which every read brings from then on. */
async function store(i: number, id: string, record: Rc3IdentityRecord) {
  saved = { ...saved, [id]: record };
  await act(async () => replies[i].resolve({ record }));
}

beforeEach(() => {
  vi.clearAllMocks();
  replies = [];
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
  api.fetchRc3Identity.mockImplementation(async () => listOf(saved));
  api.saveRc3IdentityRecord.mockImplementation(() => {
    const reply = deferred<{ record: Rc3IdentityRecord }>();
    replies.push(reply);
    return reply.promise;
  });
});
afterEach(cleanup);

describe('N2: saves on two cards at once (fix pass 8, real hook + two real panels)', () => {
  /** Both cards hold an unsaved choice; A's save starts, then B's, both on their way. */
  async function bothSaving() {
    await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) });
    choose(A, 'C_C');
    choose(B, 'C_C');
    fireEvent.click(saveOf(A));
    expect(saveOf(A).disabled).toBe(true);
    // B is free while A's save is on its way.
    expect(saveOf(B).disabled).toBe(false);
    fireEvent.click(saveOf(B));
    expect(saveOf(B).disabled).toBe(true);
    expect(latest.busy).toEqual([A, B]);
    expect(requests()).toEqual([['p1', A, 3], ['p1', B, 2]]);
  }

  it('B finishes first: A stays busy (its Save disabled, its form still unsaved); B is free again', async () => {
    await bothSaving();
    await store(1, B, rec('C_C', 3));
    expect(latest.busy).toEqual([A]);
    expect(unsavedOn(A)).toBe(true);
    expect(saveOf(A).disabled).toBe(true);
    // A click on A's Save sends nothing.
    fireEvent.click(saveOf(A));
    // B is free: a new edit there can be saved.
    fireEvent.change(ageOf(B), { target: { value: 'child' } });
    expect(saveOf(B).disabled).toBe(false);
    expect(requests()).toHaveLength(2);
    await store(0, A, rec('C_C', 4));
    expect(latest.busy).toEqual([]);
    expect(unsavedOn(A)).toBe(false);
    expect(saveOf(A).disabled).toBe(true);
    expect(errorOn(A)).toBeNull();
    expect(requests()).toEqual([['p1', A, 3], ['p1', B, 2]]);
  });

  it('A finishes first: B stays busy; no duplicate B request; then B finishes', async () => {
    await bothSaving();
    await store(0, A, rec('C_C', 4));
    expect(latest.busy).toEqual([B]);
    expect(saveOf(B).disabled).toBe(true);
    expect(unsavedOn(B)).toBe(true);
    fireEvent.click(saveOf(B));
    expect(requests()).toHaveLength(2);
    await store(1, B, rec('C_C', 3));
    expect(latest.busy).toEqual([]);
    expect(unsavedOn(B)).toBe(false);
    expect(errorOn(B)).toBeNull();
  });

  it('the reproduced duplicate: never a second save of A while its first is on its way, so no 409 of its own making', async () => {
    await bothSaving();
    fireEvent.click(saveOf(A));
    fireEvent.click(saveOf(A));
    // Even a save that gets past the button is not sent while A's first is on its way.
    let second!: Promise<boolean>;
    act(() => {
      second = latest.saveRecord(A, { inheritsFrom: 'C_C', ageNote: '', constraints: [] }, 3);
    });
    expect(await second).toBe(false);
    expect(requests().filter((r) => r[1] === A)).toEqual([['p1', A, 3]]);
    expect(latest.busy).toEqual([A, B]);
    await store(0, A, rec('C_C', 4));
    await store(1, B, rec('C_C', 3));
    expect(errorOn(A)).toBeNull();
    expect(requests()).toHaveLength(2);
  });

  it('a failed save clears only its own mark: A fails while B is on its way', async () => {
    await bothSaving();
    await act(async () => replies[0].reject(new Error('Request failed')));
    expect(errorOn(A)).toBe('Request failed');
    expect(latest.busy).toEqual([B]);
    expect(saveOf(A).disabled).toBe(false);
    expect(unsavedOn(A)).toBe(true);
    expect(saveOf(B).disabled).toBe(true);
    fireEvent.click(saveOf(B));
    expect(requests()).toHaveLength(2);
    await store(1, B, rec('C_C', 3));
    expect(latest.busy).toEqual([]);
  });

  it('a successful save clears only its own mark: B stored while A fails later', async () => {
    await bothSaving();
    await store(1, B, rec('C_C', 3));
    expect(latest.busy).toEqual([A]);
    expect(saveOf(A).disabled).toBe(true);
    await act(async () => replies[0].reject(new Error('Request failed')));
    expect(latest.busy).toEqual([]);
    expect(saveOf(A).disabled).toBe(false);
    expect(unsavedOn(B)).toBe(false);
  });
});

describe('N2/N6: a save of an earlier lifetime finishing while a later save of the same card is on its way (fix pass 8)', () => {
  /** p1: A's save on its way; the page moves to p2 (in place); p2: A's own save starts and stays on its way. */
  async function oldAndNewSaving() {
    const view = await open({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) });
    choose(A, 'C_C');
    fireEvent.click(saveOf(A));
    saved = { [A]: rec('C_T', 7), [B]: rec('C_T', 5) };
    view.rerender(page('p2'));
    await waitFor(() => expect(latest.listProject).toBe('p2'));
    // The earlier project's save does not hold p2's card.
    expect(latest.busy).toEqual([]);
    choose(A, 'C_C');
    expect(saveOf(A).disabled).toBe(false);
    fireEvent.click(saveOf(A));
    expect(saveOf(A).disabled).toBe(true);
    expect(requests()).toEqual([['p1', A, 3], ['p2', A, 7]]);
    return view;
  }

  it('the old save is stored late: p2\'s A stays busy, its Save disabled; nothing of p1 is read or shown', async () => {
    await oldAndNewSaving();
    const reads = api.fetchRc3Identity.mock.calls.length;
    await act(async () => replies[0].resolve({ record: rec('C_C', 4) }));
    expect(latest.busy).toEqual([A]);
    expect(saveOf(A).disabled).toBe(true);
    expect(api.fetchRc3Identity.mock.calls.length).toBe(reads);
    expect(latest.list?.records[A]?.version).toBe(7);
    fireEvent.click(saveOf(A));
    expect(requests()).toHaveLength(2);
    await store(1, A, rec('C_C', 8));
    expect(latest.busy).toEqual([]);
    expect(unsavedOn(A)).toBe(false);
  });

  it('the old save fails late: p2\'s A stays busy, and no error shows on p2', async () => {
    await oldAndNewSaving();
    await act(async () => replies[0].reject(new Error('Request failed')));
    expect(latest.busy).toEqual([A]);
    expect(saveOf(A).disabled).toBe(true);
    expect(errorOn(A)).toBeNull();
    await store(1, A, rec('C_C', 8));
    expect(latest.busy).toEqual([]);
  });

  it('the old save finishing never clears the later save\'s sent form: an edit during the later save stays a draft, no conflict', async () => {
    await oldAndNewSaving();
    fireEvent.change(ageOf(A), { target: { value: 'typed meanwhile' } });
    await act(async () => replies[0].resolve({ record: rec('C_C', 4) }));
    await store(1, A, rec('C_C', 8));
    expect(conflictOn(A)).toBeNull();
    expect(ageOf(A).value).toBe('typed meanwhile');
    expect(unsavedOn(A)).toBe(true);
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 9, { ageNote: 'typed meanwhile' }) });
    await act(async () => fireEvent.click(saveOf(A)));
    expect(api.saveRc3IdentityRecord).toHaveBeenLastCalledWith(
      'p2', A, { inheritsFrom: 'C_C', ageNote: 'typed meanwhile', constraints: [] }, 8
    );
  });

  it('the same with the old save failing late', async () => {
    await oldAndNewSaving();
    fireEvent.change(ageOf(A), { target: { value: 'typed meanwhile' } });
    await act(async () => replies[0].reject(new Error('Request failed')));
    await store(1, A, rec('C_C', 8));
    expect(conflictOn(A)).toBeNull();
    expect(ageOf(A).value).toBe('typed meanwhile');
    expect(unsavedOn(A)).toBe(true);
  });
});
