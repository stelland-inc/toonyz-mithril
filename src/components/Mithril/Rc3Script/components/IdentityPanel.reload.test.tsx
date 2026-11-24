// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 6): the real identity hook and the real panel, wired as the sheets page wires them. A
 * sheet that finishes drawing changes `refreshKey`, and the hook reads the list again in the background. The PD's
 * unsaved form must come through that re-read unchanged, whatever its values. Only the network calls are stand-ins.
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

import { useRc3Identity } from '../hooks/useRc3Identity';
import { IdentityPanel } from './IdentityPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const OTHERS = [
  { id: 'C_T', label: 'Pia (teen)' },
  { id: 'C_C', label: 'Pia (child)' },
];
const listOf = (records: Rc3IdentityList['records']): Rc3IdentityList => ({ rows: [], records, findings: [] });
const record = (inheritsFrom: string | null, version: number, extra: Partial<Rc3IdentityRecord> = {}): Rc3IdentityRecord => ({
  inheritsFrom,
  ageNote: '',
  constraints: [],
  version,
  ...extra,
});
/** A request whose answer the test gives when it chooses: the list is "reloading" until then. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function Card({ refreshKey }: { refreshKey: string }) {
  const identity = useRc3Identity('p1', true, refreshKey);
  return <IdentityPanel entityId="C_P" drawn others={OTHERS} identity={identity} />;
}
const page = (refreshKey: string) => (
  <LanguageProvider>
    <Card refreshKey={refreshKey} />
  </LanguageProvider>
);

const select = () => screen.getByTestId('identity-variant-C_P') as HTMLSelectElement;
const faceHidden = () => screen.getByTestId('identity-face-hidden-C_P') as HTMLInputElement;
const age = () => screen.queryByTestId('identity-age-C_P') as HTMLInputElement | null;
const save = () => screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
const hint = () => screen.queryByTestId('identity-variant-hint-C_P')?.textContent ?? '';
const unsavedMark = () => screen.queryByText(t('studio_form_unsaved'));

/**
 * Fix pass 9 (F8-3): a card is ready once its form shows the saved record, not merely once the card appears. The first
 * render with the list still holds the form from before the list arrived (no age field, a conflict box for a moment)
 * until the panel's sync runs; a test that typed into it then could lose the edit to that sync.
 */
async function ready(record: Rc3IdentityRecord | undefined) {
  await waitFor(() => {
    expect(select().value).toBe(record?.inheritsFrom ?? '');
    expect(faceHidden().checked).toBe(isFaceHidden(record));
    if (record?.inheritsFrom) expect(age()?.value).toBe(record.ageNote);
    expect(unsavedMark()).toBeNull();
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
  });
}

/** Opens the card on `saved` and waits until the panel shows it (fix pass 9: its form synced to the saved record). */
async function open(saved: Rc3IdentityList['records']) {
  api.fetchRc3Identity.mockResolvedValueOnce(listOf(saved));
  const view = render(page('sheets-1'));
  await ready(saved.C_P);
  return view;
}

/** A sheet finishes drawing: the page passes a new refreshKey; the re-read answers only when the test says so. */
async function sheetDrawn(view: ReturnType<typeof render>, key = 'sheets-2') {
  const answer = deferred<Rc3IdentityList>();
  api.fetchRc3Identity.mockReturnValueOnce(answer.promise);
  const before = api.fetchRc3Identity.mock.calls.length;
  view.rerender(page(key));
  await waitFor(() => expect(api.fetchRc3Identity.mock.calls.length).toBe(before + 1));
  return answer;
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
});
afterEach(cleanup);

describe('identity form through a background re-read of the list (fix pass 6, real hook + real panel)', () => {
  it('the reproduced failure: an unsaved "None" survives a sheet drawn elsewhere, and can still be saved', async () => {
    // The card has a saved base and nothing else saved: "None" makes the form equal an empty record.
    const view = await open({ C_P: record('C_T', 3) });
    fireEvent.change(select(), { target: { value: '' } });
    expect(hint()).toBe(interpolate(t('rc3_identity_variant_hint_unlink'), { base: 'Pia (teen) · C_T' }));
    const answer = await sheetDrawn(view);
    // While the list is being read again, the form stays as the PD left it.
    expect(screen.getByTestId('identity-C_P')).toBeTruthy();
    expect(select().value).toBe('');
    await act(async () => answer.resolve(listOf({ C_P: record('C_T', 3) })));
    // After the re-read: still "None", still marked unsaved, the saved link still named as the saved one.
    expect(select().value).toBe('');
    expect(hint()).toBe(interpolate(t('rc3_identity_variant_hint_unlink'), { base: 'Pia (teen) · C_T' }));
    expect(unsavedMark()).not.toBeNull();
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
    expect(save().disabled).toBe(false);
    // Saving now removes the link, from the version the form started at; the form then follows what was stored.
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: record(null, 4) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: record(null, 4) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenCalledWith('p1', 'C_P', { inheritsFrom: null, ageNote: '', constraints: [] }, 3);
    await waitFor(() => expect(unsavedMark()).toBeNull());
    expect(select().value).toBe('');
    expect(save().disabled).toBe(true);
    expect(hint()).toBe('');
  });

  it('a failed save after the re-read keeps the "None" choice', async () => {
    const view = await open({ C_P: record('C_T', 3) });
    fireEvent.change(select(), { target: { value: '' } });
    const answer = await sheetDrawn(view);
    await act(async () => answer.resolve(listOf({ C_P: record('C_T', 3) })));
    api.saveRc3IdentityRecord.mockRejectedValueOnce(new Error('Request failed'));
    await act(async () => fireEvent.click(save()));
    expect(screen.getByTestId('identity-error-C_P').textContent).toBe('Request failed');
    expect(select().value).toBe('');
    expect(save().disabled).toBe(false);
  });

  it('other fields whose unsaved value equals an empty record survive too (the face rule unticked)', async () => {
    const view = await open({ C_P: record(null, 2, { constraints: [{ kind: 'face_hidden' }] }) });
    expect(faceHidden().checked).toBe(true);
    fireEvent.click(faceHidden());
    expect(faceHidden().checked).toBe(false);
    const answer = await sheetDrawn(view);
    expect(faceHidden().checked).toBe(false);
    await act(async () => answer.resolve(listOf({ C_P: record(null, 2, { constraints: [{ kind: 'face_hidden' }] }) })));
    expect(faceHidden().checked).toBe(false);
    expect(save().disabled).toBe(false);
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: record(null, 3) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: record(null, 3) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenCalledWith('p1', 'C_P', { inheritsFrom: null, ageNote: '', constraints: [] }, 2);
  });

  it('a draft that differs from both the saved record and an empty one survives', async () => {
    const view = await open({ C_P: record('C_T', 3, { ageNote: 'adult' }) });
    fireEvent.change(select(), { target: { value: 'C_C' } });
    fireEvent.change(age()!, { target: { value: 'aged 30' } });
    const answer = await sheetDrawn(view);
    await act(async () => answer.resolve(listOf({ C_P: record('C_T', 3, { ageNote: 'adult' }) })));
    expect(select().value).toBe('C_C');
    expect(age()!.value).toBe('aged 30');
  });

  it('a re-read that brings a newer saved record keeps the dirty form and asks the PD; Keep then saves on the new version', async () => {
    const view = await open({ C_P: record('C_T', 3) });
    fireEvent.change(select(), { target: { value: '' } });
    const answer = await sheetDrawn(view);
    await act(async () => answer.resolve(listOf({ C_P: record('C_C', 4, { ageNote: 'from tab 2' }) })));
    expect(select().value).toBe('');
    expect(screen.getByTestId('identity-conflict-C_P').textContent).toContain('from tab 2');
    expect(save().disabled).toBe(true);
    fireEvent.click(screen.getByTestId('identity-conflict-keep-C_P'));
    expect(save().disabled).toBe(false);
    api.saveRc3IdentityRecord.mockResolvedValueOnce({ record: record(null, 5) });
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ C_P: record(null, 5) }));
    await act(async () => fireEvent.click(save()));
    expect(api.saveRc3IdentityRecord).toHaveBeenCalledWith('p1', 'C_P', { inheritsFrom: null, ageNote: '', constraints: [] }, 4);
  });

  it('a clean form follows a newer saved record that a re-read brings', async () => {
    const view = await open({ C_P: record('C_T', 3) });
    const answer = await sheetDrawn(view);
    await act(async () => answer.resolve(listOf({ C_P: record('C_C', 4, { ageNote: 'from tab 2' }) })));
    expect(select().value).toBe('C_C');
    expect(age()!.value).toBe('from tab 2');
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
  });

  it('a failed re-read keeps the card and the dirty form on screen (the last list read stays)', async () => {
    const view = await open({ C_P: record('C_T', 3) });
    fireEvent.change(select(), { target: { value: '' } });
    const answer = await sheetDrawn(view);
    await act(async () => answer.reject(new Error('offline')));
    expect(screen.getByTestId('identity-C_P')).toBeTruthy();
    expect(select().value).toBe('');
    expect(save().disabled).toBe(false);
  });

  it('first load: nothing until the list is read; a genuinely empty list is shown as nothing saved, and editable', async () => {
    const first = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(first.promise);
    render(page('sheets-1'));
    expect(screen.queryByTestId('identity-C_P')).toBeNull();
    await act(async () => first.resolve(listOf({})));
    expect(select().value).toBe('');
    expect(hint()).toBe('');
    expect(save().disabled).toBe(true);
    fireEvent.change(select(), { target: { value: 'C_T' } });
    expect(hint()).toBe(interpolate(t('rc3_identity_variant_hint_unsaved'), { base: 'Pia (teen) · C_T' }));
    expect(save().disabled).toBe(false);
  });
});
