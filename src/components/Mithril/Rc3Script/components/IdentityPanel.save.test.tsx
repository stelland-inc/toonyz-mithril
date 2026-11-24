// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 7): the real identity hook and the real panel, wired as the sheets page wires them.
 * (1) A save the server stored and a list read that failed afterwards are two outcomes: the card shows what was
 * stored, never the old record as current. (2) A save that completes after the project changed, or after identity
 * assets were turned off, never reads or shows the old project's data. Only the network calls are stand-ins.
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
const listOf = (records: Rc3IdentityList['records']): Rc3IdentityList => ({ rows: [], records, findings: [] });
const rec = (inheritsFrom: string | null, version: number, extra: Partial<Rc3IdentityRecord> = {}): Rc3IdentityRecord => ({
  inheritsFrom,
  ageNote: '',
  constraints: [],
  version,
  ...extra,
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

/** What the hook returned on the last render, so a test can check the list as well as the screen. */
let latest: UseRc3Identity;
function Card({ projectId, enabled, refreshKey }: { projectId: string; enabled: boolean; refreshKey: string }) {
  const identity = useRc3Identity(projectId, enabled, refreshKey);
  latest = identity;
  return <IdentityPanel entityId="C_P" drawn others={OTHERS} identity={identity} />;
}
const page = (projectId = 'p1', enabled = true, refreshKey = 'k1') => (
  <LanguageProvider>
    <Card projectId={projectId} enabled={enabled} refreshKey={refreshKey} />
  </LanguageProvider>
);

const select = () => screen.getByTestId('identity-variant-C_P') as HTMLSelectElement;
const age = () => screen.queryByTestId('identity-age-C_P') as HTMLInputElement | null;
const save = () => screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
const hint = () => screen.queryByTestId('identity-variant-hint-C_P')?.textContent ?? '';
const unsavedMark = () => screen.queryByText(t('studio_form_unsaved'));
const staleNote = () => screen.queryByTestId('identity-stale-C_P');
const conflictBox = () => screen.queryByTestId('identity-conflict-C_P');
const readAgain = () => screen.getByTestId('identity-reload-C_P');
const projectsRead = () => api.fetchRc3Identity.mock.calls.map((c) => c[0]);

/**
 * Fix pass 9 (F8-3): a card is ready once its form shows the saved record, not merely once the card appears. The first
 * render with the list still holds the form from before the list arrived (no age field, a conflict box for a moment)
 * until the panel's sync runs; a test that typed into it then could lose the edit to that sync.
 */
async function ready(saved: Rc3IdentityRecord | undefined) {
  await waitFor(() => {
    expect(select().value).toBe(saved?.inheritsFrom ?? '');
    expect((screen.getByTestId('identity-face-hidden-C_P') as HTMLInputElement).checked).toBe(isFaceHidden(saved));
    if (saved?.inheritsFrom) expect(age()?.value).toBe(saved.ageNote);
    expect(unsavedMark()).toBeNull();
    expect(conflictBox()).toBeNull();
  });
}

async function open(records: Rc3IdentityList['records'], projectId = 'p1') {
  api.fetchRc3Identity.mockResolvedValueOnce(listOf(records));
  const view = render(page(projectId));
  await ready(records.C_P);
  return view;
}

/** The PD picks C_C and saves; the server stores it as version 4; the read after the save fails. */
async function savedButReadFailed() {
  const view = await open({ C_P: rec('C_T', 3) });
  fireEvent.change(select(), { target: { value: 'C_C' } });
  api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 4) });
  api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
  await act(async () => fireEvent.click(save()));
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
});
afterEach(cleanup);

describe('a stored save and the read after it are two outcomes (fix pass 7, real hook + real panel)', () => {
  it('stored and read back: the card shows the stored record, nothing unsaved, no note', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 4) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 4) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenCalledWith('p1', 'C_P', { inheritsFrom: 'C_C', ageNote: '', constraints: [] }, 3);
    expect(select().value).toBe('C_C');
    expect(unsavedMark()).toBeNull();
    expect(save().disabled).toBe(true);
    expect(hint()).toBe(interpolate(t('rc3_identity_variant_hint'), { base: 'Pia (child) · C_C' }));
    expect(staleNote()).toBeNull();
    expect(latest.listState).toBe('ready');
  });

  it('stored, but the read afterwards failed: shown as saved, Save not offered again, and the note says both', async () => {
    await savedButReadFailed();
    // The stored record is what the card shows as saved, although the rest of the list is the earlier read.
    expect(latest.listState).toBe('stale');
    expect(latest.list?.records.C_P?.version).toBe(4);
    expect(select().value).toBe('C_C');
    expect(hint()).toBe(interpolate(t('rc3_identity_variant_hint'), { base: 'Pia (child) · C_C' }));
    expect(unsavedMark()).toBeNull();
    expect(save().disabled).toBe(true);
    fireEvent.click(save());
    expect(api.saveRc3IdentityRecord).toHaveBeenCalledTimes(1);
    expect(staleNote()?.textContent).toContain(t('rc3_identity_saved_list_stale'));
    expect(readAgain().textContent).toBe(t('rc3_identity_list_reload'));
  });

  it('a new edit after that save stays a draft on version 4; Read again keeps it; the next save sends version 4', async () => {
    await savedButReadFailed();
    fireEvent.change(age()!, { target: { value: 'aged 30' } });
    expect(unsavedMark()).not.toBeNull();
    expect(conflictBox()).toBeNull();
    expect(save().disabled).toBe(false);
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 4) }));
    await act(async () => fireEvent.click(readAgain()));
    expect(latest.listState).toBe('ready');
    expect(staleNote()).toBeNull();
    expect(age()!.value).toBe('aged 30');
    expect(conflictBox()).toBeNull();
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 5, { ageNote: 'aged 30' }) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 5, { ageNote: 'aged 30' }) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenLastCalledWith(
      'p1', 'C_P', { inheritsFrom: 'C_C', ageNote: 'aged 30', constraints: [] }, 4
    );
    expect(unsavedMark()).toBeNull();
  });

  it('reads that keep failing never turn the stored save back into an unsaved draft', async () => {
    await savedButReadFailed();
    for (let i = 0; i < 2; i += 1) {
      api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
      await act(async () => fireEvent.click(readAgain()));
      expect(latest.listState).toBe('stale');
      expect(staleNote()?.textContent).toContain(t('rc3_identity_saved_list_stale'));
      expect(select().value).toBe('C_C');
      expect(unsavedMark()).toBeNull();
      expect(save().disabled).toBe(true);
    }
  });

  it('a later read that brings a newer record from elsewhere is a real conflict, resolved as before', async () => {
    await savedButReadFailed();
    fireEvent.change(age()!, { target: { value: 'mine' } });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 5, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(readAgain()));
    expect(conflictBox()?.textContent).toContain('tab 2');
    expect(save().disabled).toBe(true);
    fireEvent.click(screen.getByTestId('identity-conflict-keep-C_P'));
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 6, { ageNote: 'mine' }) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 6, { ageNote: 'mine' }) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenLastCalledWith('p1', 'C_P', { inheritsFrom: 'C_C', ageNote: 'mine', constraints: [] }, 5);
  });

  it('a failed save keeps the draft, says so, and shows nothing as saved that was not', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    api.saveRc3IdentityRecord.mockRejectedValueOnce(new Error('Request failed'));
    await act(async () => fireEvent.click(save()));
    expect(screen.getByTestId('identity-error-C_P').textContent).toBe('Request failed');
    expect(select().value).toBe('C_C');
    expect(unsavedMark()).not.toBeNull();
    expect(hint()).toBe(
      interpolate(t('rc3_identity_variant_hint_replace'), { saved: 'Pia (teen) · C_T', base: 'Pia (child) · C_C' })
    );
    expect(latest.list?.records.C_P?.version).toBe(3);
    expect(staleNote()).toBeNull();
  });

  it('a 409 is a genuine conflict (another save), not a side effect of an earlier save of this card', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    api.saveRc3IdentityRecord.mockRejectedValueOnce(refused('RECORD_CHANGED', 'record_changed'));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(save()));
    expect(screen.getByTestId('identity-error-C_P').textContent).toBe(t('rc3_identity_error_changed'));
    expect(select().value).toBe('C_C');
    expect(conflictBox()?.textContent).toContain('tab 2');
  });

  it('a busy refusal (503) keeps the draft, is worded, and the same save can be sent again', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    api.saveRc3IdentityRecord.mockRejectedValueOnce(refused('RECORD_BUSY', 'record_busy'));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 3), C_C: rec(null, 1) }));
    await act(async () => fireEvent.click(save()));
    expect(screen.getByTestId('identity-error-C_P').textContent).toBe(t('rc3_identity_error_busy'));
    expect(select().value).toBe('C_C');
    expect(unsavedMark()).not.toBeNull();
    expect(conflictBox()).toBeNull();
    expect(save().disabled).toBe(false);
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 4) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 4), C_C: rec(null, 1) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenLastCalledWith('p1', 'C_P', expect.objectContaining({ inheritsFrom: 'C_C' }), 3);
    expect(screen.queryByTestId('identity-error-C_P')).toBeNull();
    expect(unsavedMark()).toBeNull();
  });

  it('a busy refusal whose re-read finds this card saved by someone else asks to choose, and keeps the draft', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    api.saveRc3IdentityRecord.mockRejectedValueOnce(refused('RECORD_BUSY', 'record_busy'));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(save()));
    expect(conflictBox()?.textContent).toContain('tab 2');
    expect(select().value).toBe('C_C');
    expect(save().disabled).toBe(true);
  });

  it('a 422 refusal keeps the draft and is worded', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    api.saveRc3IdentityRecord.mockRejectedValueOnce(refused('INHERITS_FROM_LOOP', 'invalid_record'));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 3), C_C: rec('C_P', 1) }));
    await act(async () => fireEvent.click(save()));
    expect(screen.getByTestId('identity-error-C_P').textContent).toBe(t('rc3_identity_error_loop'));
    expect(select().value).toBe('C_C');
    expect(save().disabled).toBe(true);
  });

  it('edits made while this card\'s own save is on its way stay a draft on the stored version, with no conflict box', async () => {
    await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const stored = deferred<{ record: Rc3IdentityRecord }>();
    api.saveRc3IdentityRecord.mockReturnValueOnce(stored.promise);
    fireEvent.click(save());
    fireEvent.change(age()!, { target: { value: 'typed meanwhile' } });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 4) }));
    await act(async () => stored.resolve({ record: rec('C_C', 4) }));
    await waitFor(() => expect(latest.listState).toBe('ready'));
    expect(conflictBox()).toBeNull();
    expect(age()!.value).toBe('typed meanwhile');
    expect(unsavedMark()).not.toBeNull();
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: rec('C_C', 5, { ageNote: 'typed meanwhile' }) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 5, { ageNote: 'typed meanwhile' }) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenLastCalledWith(
      'p1', 'C_P', { inheritsFrom: 'C_C', ageNote: 'typed meanwhile', constraints: [] }, 4
    );
  });
});

describe('a save that completes after the project or identity assets changed (fix pass 7, real hook + real panel)', () => {
  /** p1's card has C_T saved; the PD picks C_C and saves; the save stays on its way until the test answers it. */
  async function saveInFlightOnP1() {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const stored = deferred<{ record: Rc3IdentityRecord }>();
    api.saveRc3IdentityRecord.mockReturnValueOnce(stored.promise);
    fireEvent.click(save());
    return { view, stored };
  }

  it('project A → B before the save completes: B is read and shown; A is never read again; A\'s draft never shows on B', async () => {
    const { view, stored } = await saveInFlightOnP1();
    // B's card has C_T saved; A's unsaved choice was C_C: if it carried over, the select would show C_C.
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 7, { ageNote: 'B note' }) }));
    view.rerender(page('p2'));
    await waitFor(() => expect(latest.listState).toBe('ready'));
    expect(select().value).toBe('C_T');
    expect(age()!.value).toBe('B note');
    expect(unsavedMark()).toBeNull();
    const readsBefore = api.fetchRc3Identity.mock.calls.length;
    await act(async () => stored.resolve({ record: rec('C_C', 4) }));
    // The save was stored on A; nothing of A is read or applied on B.
    expect(api.fetchRc3Identity.mock.calls.length).toBe(readsBefore);
    expect(projectsRead()).toEqual(['p1', 'p2']);
    expect(latest.list?.records.C_P).toEqual(rec('C_T', 7, { ageNote: 'B note' }));
    expect(select().value).toBe('C_T');
    expect(latest.listState).toBe('ready');
    expect(age()!.value).toBe('B note');
    expect(unsavedMark()).toBeNull();
    expect(screen.queryByTestId('identity-error-C_P')).toBeNull();
  });

  it('a refused save that completes after the switch shows no error on B', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    const refusal = deferred<{ record: Rc3IdentityRecord }>();
    api.saveRc3IdentityRecord.mockReturnValueOnce(refusal.promise);
    fireEvent.click(save());
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 7) }));
    view.rerender(page('p2'));
    await waitFor(() => expect(latest.listState).toBe('ready'));
    await act(async () => refusal.reject(refused('INHERITS_FROM_LOOP', 'invalid_record')));
    expect(latest.error).toBeNull();
    expect(screen.queryByTestId('identity-error-C_P')).toBeNull();
    expect(projectsRead()).toEqual(['p1', 'p2']);
  });

  it('identity assets turned off during the save: nothing is read or shown while off', async () => {
    const { view, stored } = await saveInFlightOnP1();
    view.rerender(page('p1', false));
    expect(screen.queryByTestId('identity-C_P')).toBeNull();
    await act(async () => stored.resolve({ record: rec('C_C', 4) }));
    expect(projectsRead()).toEqual(['p1']);
    expect(latest.list).toBeNull();
    expect(screen.queryByTestId('identity-C_P')).toBeNull();
  });

  it('off and on again during the save: a fresh read, never overwritten by the old save\'s record', async () => {
    const { view, stored } = await saveInFlightOnP1();
    view.rerender(page('p1', false));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_T', 5, { ageNote: 'fresh' }) }));
    view.rerender(page('p1', true));
    await waitFor(() => expect(latest.listState).toBe('ready'));
    await act(async () => stored.resolve({ record: rec('C_C', 4) }));
    expect(latest.list?.records.C_P?.version).toBe(5);
    expect(projectsRead()).toEqual(['p1', 'p1']);
  });

  it('an old project\'s read that answers after the new project\'s is ignored', async () => {
    const view = await open({ C_P: rec('C_T', 3) });
    const late = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(late.promise);
    view.rerender(page('p1', true, 'k2'));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: rec('C_C', 7, { ageNote: 'B note' }) }));
    view.rerender(page('p2', true, 'k2'));
    await waitFor(() => expect(latest.listState).toBe('ready'));
    await act(async () => late.resolve(listOf({ C_P: rec('C_T', 9) })));
    expect(latest.list?.records.C_P?.version).toBe(7);
    expect(age()!.value).toBe('B note');
  });
});
