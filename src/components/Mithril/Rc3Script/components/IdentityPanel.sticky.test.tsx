// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, F9-1b): a conflict box, once shown over the PD's form, stays until the PD chooses Keep my changes
 * or Use the saved settings. Newer saved records that arrive meanwhile (v5, v6, …) become the latest saved record the
 * box shows and the choice works against; the PD's form is never replaced by them on its own, even when it equals the
 * record the form started from (a change made back during a save). The owner's decision of 2026-11-23 (option A): this
 * holds also when a later saved record has the same values as the PD's form; the box then says so, and only the PD's
 * choice closes it. The real identity hook and real panels, wired as the sheets page wires them (a card's panel is not
 * rendered while identity assets are off); only the network calls are stand-ins. Every test checks the form shown and
 * the conflict box (with the saved record it shows) or its absence; most also check the list's latest version and the
 * save requests actually sent (form and base version).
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


/** The F9-1 conflict: after the failed read, Read again brings v4 (C_C, "tab 2"); C_T is kept and the box shows. */
async function conflictOpen(records: Rc3IdentityList['records'] = { [A]: rec('C_T', 3) }, cards = [A]) {
  const view = await refusedAndReadFailed(records, cards);
  api.fetchRc3Identity.mockResolvedValueOnce(listOf({ ...records, [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
  await act(async () => fireEvent.click(readAgain()));
  expect(selectOf().value).toBe('C_T');
  expect(conflictOn()?.textContent).toContain('tab 2');
  return view;
}
const keep = (id = A) => fireEvent.click(screen.getByTestId(`identity-conflict-keep-${id}`));
/** The conflict box's own words when the saved record has the same values as the PD's form (option A). */
const SAME = t('rc3_identity_conflict_same').split('{saved}')[0];
const useSaved = (id = A) => fireEvent.click(screen.getByTestId(`identity-conflict-discard-${id}`));

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
  shownProps = { projectId: 'p1', enabled: true, refreshKey: 'k1', cards: [A] };
});
afterEach(cleanup);

describe('F9-1b: an open conflict stays until the PD chooses; later newer records only update what it shows', () => {
  it('1. the reproduced case: the conflict at v4, then v5 → C_T still kept, the box still shown, now showing v5', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    expect(latest.list?.records[A]?.version).toBe(5);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 3');
    expect(unsavedOn()).toBe(true);
    expect(saveOf().disabled).toBe(true);
    expect(sent()).toEqual([[A, form('C_C'), 3]]);
  });

  it('2. v5, v6, v7 in turn: the form never changes, the box stays and follows the latest; Keep then saves on v7', async () => {
    const view = await conflictOpen();
    for (const [version, note] of [[5, 'tab 5'], [6, 'tab 6'], [7, 'tab 7']] as const) {
      await backgroundRead(view, listOf({ [A]: rec(version % 2 ? null : 'C_C', version, { ageNote: note }) }));
      expect(latest.list?.records[A]?.version).toBe(version);
      expect(selectOf().value).toBe('C_T');
      expect(ageOf().value).toBe('');
      expect(conflictOn()?.textContent).toContain(note);
    }
    keep();
    await saveAgain(form('C_T'), 7);
  });

  it('3. Keep after v5 saves the PD\'s form on v5', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    keep();
    expect(conflictOn()).toBeNull();
    expect(unsavedOn()).toBe(true);
    expect(saveOf().disabled).toBe(false);
    await saveAgain(form('C_T'), 5);
    expect(sent()).toEqual([
      [A, form('C_C'), 3],
      [A, form('C_T'), 5],
    ]);
  });

  it('4. Use the saved settings after v5 takes v5 (not v4): the form, its basis and the next save; nothing comes back', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    useSaved();
    expect(selectOf().value).toBe('C_C');
    expect(ageOf().value).toBe('tab 3');
    expect(unsavedOn()).toBe(false);
    expect(conflictOn()).toBeNull();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    expect(conflictOn()).toBeNull();
    typeAge('tab 3, mine');
    await saveAgain(form('C_C', 'tab 3, mine'), 5);
  });

  it('5. an edit made while the box is open survives v5 too; Keep sends the whole form on v5', async () => {
    const view = await conflictOpen();
    typeAge('x');
    fireEvent.click(faceOf());
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('x');
    expect(faceOf().checked).toBe(true);
    expect(conflictOn()?.textContent).toContain('tab 3');
    keep();
    await saveAgain(form('C_T', 'x', [{ kind: 'face_hidden' }]), 5);
  });

  it('6. a newer record with the same values as the PD\'s form (option A): the box stays and says so; Keep closes it', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5) }));
    expect(latest.list?.records[A]?.version).toBe(5);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain(SAME);
    expect(unsavedOn()).toBe(false);
    expect(saveOf().disabled).toBe(true);
    keep();
    expect(conflictOn()).toBeNull();
    expect(unsavedOn()).toBe(false);
    typeAge('after');
    await saveAgain(form('C_T', 'after'), 5);
  });

  it('6b. the same, closed with Use the saved settings: the form is the saved v5, nothing unsaved, no box', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5) }));
    useSaved();
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('C_T');
    expect(unsavedOn()).toBe(false);
    typeAge('after');
    await saveAgain(form('C_T', 'after'), 5);
  });

  it('6c. a record with the same values, then a different one, before the PD chooses: the box shows the newest; C_T kept', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5) }));
    expect(conflictOn()?.textContent).toContain(SAME);
    await backgroundRead(view, listOf({ [A]: rec('C_C', 6, { ageNote: 'tab 6' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 6');
    expect(unsavedOn()).toBe(true);
    keep();
    await saveAgain(form('C_T'), 6);
  });

  it('6d. the PD sets the form to the saved values while the box is open: the box stays (says so); a later record is still judged', async () => {
    const view = await conflictOpen();
    choose('C_C');
    typeAge('tab 2');
    expect(unsavedOn()).toBe(false);
    expect(conflictOn()?.textContent).toContain(SAME);
    await backgroundRead(view, listOf({ [A]: rec(null, 5, { ageNote: 'tab 5' }) }));
    expect(selectOf().value).toBe('C_C');
    expect(ageOf().value).toBe('tab 2');
    expect(conflictOn()?.textContent).toContain('tab 5');
    useSaved();
    expect(selectOf().value).toBe('');
    expect(conflictOn()).toBeNull();
    expect(unsavedOn()).toBe(false);
  });

  it('7. another card is not touched: B follows its own newer record and saves on its version while A\'s box stays open', async () => {
    const view = await conflictOpen({ [A]: rec('C_T', 3), [B]: rec('C_T', 2) }, [A, B]);
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }), [B]: rec('C_C', 3, { ageNote: 'b new' }) }));
    expect(selectOf(B).value).toBe('C_C');
    expect(ageOf(B).value).toBe('b new');
    expect(conflictOn(B)).toBeNull();
    expect(unsavedOn(B)).toBe(false);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 3');
    typeAge('b mine', B);
    await saveAgain(form('C_C', 'b mine'), 3, B, { [A]: rec('C_C', 5, { ageNote: 'tab 3' }) });
    expect(conflictOn()?.textContent).toContain('tab 3');
    expect(selectOf().value).toBe('C_T');
  });

  it('8a. another project: the open conflict is not carried over; the new project\'s clean form follows its newer record', async () => {
    const view = await conflictOpen();
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 7) }));
    await act(async () => view.rerender(page({ projectId: 'p2' })));
    await ready({ [A]: rec('C_T', 7) }, [A]);
    await backgroundRead(view, listOf({ [A]: rec(null, 8, { ageNote: 'p2 tab' }) }));
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('');
    expect(unsavedOn()).toBe(false);
  });

  it('8b. a conflict resolved, then identity assets off and on: nothing resurrected; a newer record is followed', async () => {
    const view = await conflictOpen();
    useSaved();
    await act(async () => view.rerender(page({ enabled: false })));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => view.rerender(page({ enabled: true })));
    await ready({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }, [A]);
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    expect(conflictOn()).toBeNull();
    expect(ageOf().value).toBe('tab 3');
  });

  it('8c. an earlier project\'s read answering late never clears or replaces the current project\'s open conflict', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    const late = deferred<Rc3IdentityList>();
    await backgroundRead(view, late.promise);
    // The page moves to p2 (same card ID) and the F9-1 conflict opens there.
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_T', 3) }));
    await act(async () => view.rerender(page({ projectId: 'p2' })));
    await ready({ [A]: rec('C_T', 3) }, [A]);
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    api.fetchRc3Identity.mockRejectedValueOnce(new Error('offline'));
    await act(async () => reply.reject(STALE()));
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await act(async () => fireEvent.click(readAgain()));
    expect(conflictOn()?.textContent).toContain('tab 2');
    await act(async () => late.resolve(listOf({ [A]: rec('C_T', 9, { ageNote: 'p1 late' }) })));
    expect(latest.listProject).toBe('p2');
    expect(latest.list?.records[A]?.version).toBe(4);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 2');
  });

  it('9a. an older read answering after a newer one never replaces the newer record shown, nor clears the box', async () => {
    const view = await conflictOpen();
    const older = deferred<Rc3IdentityList>();
    await backgroundRead(view, older.promise);
    await backgroundRead(view, listOf({ [A]: rec('C_C', 6, { ageNote: 'tab 6' }) }));
    await act(async () => older.resolve(listOf({ [A]: rec('C_T', 5) })));
    expect(latest.list?.records[A]?.version).toBe(6);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 6');
    keep();
    await saveAgain(form('C_T'), 6);
  });

  it('9b. the read after the 409 still on its way; later reads bring v4 then v5; the old read then answers → v5 and the box stay', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    const reread = deferred<Rc3IdentityList>();
    api.fetchRc3Identity.mockReturnValueOnce(reread.promise);
    await act(async () => reply.reject(STALE()));
    await backgroundRead(view, listOf({ [A]: rec('C_C', 4, { ageNote: 'tab 2' }) }));
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    await act(async () => reread.resolve(listOf({ [A]: rec('C_T', 3) })));
    expect(latest.list?.records[A]?.version).toBe(5);
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 3');
    keep();
    await saveAgain(form('C_T'), 5);
  });

  it('10a. after Keep and a stored save, normal rules return: a later newer record on the clean form is followed', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    keep();
    await saveAgain(form('C_T'), 5);
    expect(unsavedOn()).toBe(false);
    await backgroundRead(view, listOf({ [A]: rec(null, 7, { ageNote: 'tab 7' }) }));
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('');
    expect(unsavedOn()).toBe(false);
  });

  it('10b. after Use the saved settings, normal rules return: a later newer record is followed, the old conflict never comes back', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    useSaved();
    await backgroundRead(view, listOf({ [A]: rec('C_T', 6, { ageNote: 'tab 6' }) }));
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('tab 6');
    expect(unsavedOn()).toBe(false);
  });

  it('10c. after Keep, a newer record before the next save is a conflict again over the PD\'s form (never silently replaced)', async () => {
    const view = await conflictOpen();
    keep();
    await backgroundRead(view, listOf({ [A]: rec(null, 5, { ageNote: 'tab 5' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 5');
    keep();
    await saveAgain(form('C_T'), 5);
  });

  it('10d. Keep closes the conflict: the PD then sets the form to the saved v5 values (nothing unsaved); v6 is followed', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5, { ageNote: 'tab 3' }) }));
    keep();
    choose('C_C');
    typeAge('tab 3');
    expect(unsavedOn()).toBe(false);
    await backgroundRead(view, listOf({ [A]: rec('C_T', 6, { ageNote: 'tab 6' }) }));
    expect(conflictOn()).toBeNull();
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('tab 6');
    expect(unsavedOn()).toBe(false);
  });

  it('11. F9-1 kept: the first newer record after the 409 and the failed read is still judged as a conflict', async () => {
    await conflictOpen();
    expect(unsavedOn()).toBe(true);
    expect(saveOf().disabled).toBe(true);
    expect(errorOn()).toBe(t('rc3_identity_error_changed'));
  });
});

describe('F9-1b on the other paths that open a conflict over a form equal to its basis (not only the 409)', () => {
  it('12a. no save at all: an edit, a newer v4 (conflict), the edit undone, then v5 → C_T kept, the box shows v5', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    await backgroundRead(view, listOf({ [A]: rec(null, 4, { ageNote: 'tab 4' }) }));
    expect(conflictOn()?.textContent).toContain('tab 4');
    choose('C_T');
    await backgroundRead(view, listOf({ [A]: rec(null, 5, { ageNote: 'tab 5' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 5');
    keep();
    await saveAgain(form('C_T'), 5);
    expect(sent()).toEqual([[A, form('C_T'), 5]]);
  });

  it('12b. a network failure: change back during the save, v4 read meanwhile (conflict), the save fails, then v5 → still a conflict', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    await backgroundRead(view, listOf({ [A]: rec(null, 4, { ageNote: 'tab 4' }) }));
    await act(async () => reply.reject(new Error('Failed to fetch')));
    await backgroundRead(view, listOf({ [A]: rec(null, 5, { ageNote: 'tab 5' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 5');
    keep();
    await saveAgain(form('C_T'), 5);
  });

  it('12c. a 422 (a loop) whose read afterwards brings v4: change back during the save, then v5 → still a conflict', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    const reply = pressSave();
    choose('C_T');
    api.fetchRc3Identity.mockResolvedValueOnce(listOf({ [A]: rec(null, 4, { ageNote: 'tab 4' }) }));
    await act(async () => reply.reject(refused('INHERITS_FROM_LOOP', 'invalid_record')));
    expect(conflictOn()?.textContent).toContain('tab 4');
    await backgroundRead(view, listOf({ [A]: rec(null, 5, { ageNote: 'tab 5' }) }));
    expect(selectOf().value).toBe('C_T');
    expect(conflictOn()?.textContent).toContain('tab 5');
    keep();
    await saveAgain(form('C_T'), 5);
  });
});

type Lang = 'ko' | 'en';
/**
 * RR12-1: which of its two texts the conflict box shows, read from the screen, and the saved summary inside it. 'normal'
 * is the ordinary conflict text (the form differs from what is saved), 'same' the option-A text (what is saved now has
 * the form's values).
 */
function boxWords(lang: Lang = 'ko', id = A) {
  const text = conflictOn(id)?.querySelector('p')?.textContent;
  if (text == null) return null;
  for (const [kind, key] of [['normal', 'rc3_identity_conflict'], ['same', 'rc3_identity_conflict_same']] as const) {
    const [head, tail] = translate(key, lang).split('{saved}');
    if (text.startsWith(head) && text.endsWith(tail) && text.length >= head.length + tail.length) {
      return { kind, saved: text.slice(head.length, text.length - tail.length) };
    }
  }
  return { kind: 'neither' as const, saved: text };
}
/** The ordinary text's own closing words ("Your changes are kept here and are not saved yet."). */
const normalTail = (lang: Lang = 'ko') => translate('rc3_identity_conflict', lang).split('{saved}')[1];
/** The saved record as the box sums it up: its base (name and ID, or none) and its age note. */
const summary = (base: string | null, ageNote = '', lang: Lang = 'ko') =>
  [
    `${translate('rc3_identity_variant_of', lang)}: ${
      base ? `${OTHERS.find((o) => o.id === base)?.label} · ${base}` : translate('rc3_identity_variant_none', lang)
    }`,
    `${translate('rc3_identity_age_label', lang)}: ${ageNote.trim() || '—'}`,
  ].join(' · ');
/** Both of the PD's choices are on screen, labelled, and can be pressed. */
function choicesShown(lang: Lang = 'ko', id = A) {
  const keepButton = screen.queryByTestId(`identity-conflict-keep-${id}`) as HTMLButtonElement | null;
  const useButton = screen.queryByTestId(`identity-conflict-discard-${id}`) as HTMLButtonElement | null;
  return (
    keepButton?.textContent === translate('rc3_identity_conflict_keep', lang) &&
    useButton?.textContent === translate('rc3_identity_conflict_discard', lang) &&
    !keepButton.disabled &&
    !useButton.disabled
  );
}

describe('RR12-1: the box says which conflict it is: the ordinary text over a form that differs, the same-values text otherwise', () => {
  afterEach(() => localStorage.removeItem('language_override'));

  it('13a. an ordinary conflict over a differing form shows the ordinary text (never the same-values text) with the latest record', async () => {
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    await backgroundRead(view, listOf({ [A]: rec(null, 4, { ageNote: 'tab 4' }) }));
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary(null, 'tab 4') });
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5, { ageNote: 'tab 5' }) }));
    expect(selectOf().value).toBe('C_C');
    expect(unsavedOn()).toBe(true);
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_T', 'tab 5') });
    expect(conflictOn()?.textContent).not.toContain(SAME);
    expect(choicesShown()).toBe(true);
  });

  it('13b. after a 409: the ordinary text over the differing v4; a v5 with the form\'s values turns it into the same-values text', async () => {
    const view = await conflictOpen();
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 2') });
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5) }));
    expect(selectOf().value).toBe('C_T');
    expect(unsavedOn()).toBe(false);
    // Which text only: the summary inside the same-values text is RR12-2, kept apart.
    expect(boxWords()?.kind).toBe('same');
    expect(conflictOn()?.textContent).not.toContain(normalTail());
    expect(choicesShown()).toBe(true);
  });

  it('13c. the texts switch with each newer record and with the PD\'s own edits, leaving no stale text; the form changes only by the PD', async () => {
    const view = await conflictOpen();
    await backgroundRead(view, listOf({ [A]: rec('C_T', 5) }));
    expect(boxWords()?.kind).toBe('same');
    await backgroundRead(view, listOf({ [A]: rec('C_C', 6, { ageNote: 'tab 6' }) }));
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 6') });
    expect(conflictOn()?.textContent).not.toContain(SAME);
    expect(selectOf().value).toBe('C_T');
    expect(ageOf().value).toBe('');
    expect(faceOf().checked).toBe(false);
    expect(unsavedOn()).toBe(true);
    expect(choicesShown()).toBe(true);
    await backgroundRead(view, listOf({ [A]: rec('C_T', 7) }));
    expect(boxWords()?.kind).toBe('same');
    expect(conflictOn()?.textContent).not.toContain(normalTail());
    typeAge('mine');
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_T') });
    typeAge('');
    expect(boxWords()?.kind).toBe('same');
    expect(selectOf().value).toBe('C_T');
    expect(choicesShown()).toBe(true);
  });

  it('13d. in English: the ordinary text with the latest record, then the same-values text, then the ordinary text again', async () => {
    localStorage.setItem('language_override', 'en');
    const view = await open({ [A]: rec('C_T', 3) });
    choose('C_C');
    await backgroundRead(view, listOf({ [A]: rec(null, 4, { ageNote: 'tab 4' }) }));
    expect(boxWords('en')).toEqual({ kind: 'normal', saved: summary(null, 'tab 4', 'en') });
    await backgroundRead(view, listOf({ [A]: rec('C_C', 5) }));
    expect(boxWords('en')?.kind).toBe('same');
    expect(conflictOn()?.textContent).not.toContain(normalTail('en'));
    expect(choicesShown('en')).toBe(true);
    await backgroundRead(view, listOf({ [A]: rec('C_T', 6, { ageNote: 'tab 6' }) }));
    expect(boxWords('en')).toEqual({ kind: 'normal', saved: summary('C_T', 'tab 6', 'en') });
    expect(conflictOn()?.textContent).not.toContain(translate('rc3_identity_conflict_same', 'en').split('{saved}')[0]);
    expect(selectOf().value).toBe('C_C');
    expect(choicesShown('en')).toBe(true);
  });
});
