// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3IdentityCrops, Rc3IdentityList, Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 9): crop cut and crop decision share the card's one busy mark with Save (fix pass 8, N2).
 * The rule, as built: while any action of a card is running (a save, a crop cut or recut, an approve or reject), the
 * card's other action buttons are disabled and the hook sends no second action for that card; another card stays free.
 * Before fix pass 9 no test covered cut and decide (a mutant that left their buttons enabled survived every identity
 * test). Two cards with crops on one real identity hook; only the network calls are stand-ins. Every test checks the
 * buttons shown and the requests actually sent.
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
const rec = (inheritsFrom: string | null, version: number): Rc3IdentityRecord => ({
  inheritsFrom,
  ageNote: '',
  constraints: [],
  version,
});
const CROPS: Rc3IdentityCrops = { key: 'k', status: 'auto', crops: { face: 'https://cdn/face.png' } };
const RECORDS = { [A]: rec('C_T', 3), [B]: rec('C_T', 2) };
const listOf = (records: Rc3IdentityList['records']): Rc3IdentityList => ({
  rows: [A, B].map((id) => ({ entityId: id, name: id, sheetImageRef: `https://cdn/${id}.png`, crops: CROPS, usable: true, record: records[id] ?? null })),
  records,
  findings: [],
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
const button = (id: string, key: Parameters<typeof translate>[0]) => card(id).getByText(t(key)).closest('button') as HTMLButtonElement;
const save = (id: string) => button(id, 'rc3_identity_save');
const recut = (id: string) => button(id, 'rc3_identity_recut');
const approve = (id: string) => button(id, 'rc3_identity_approve');
const reject = (id: string) => button(id, 'rc3_identity_reject');
/** Every action control of the card, disabled or not. */
const controls = (id: string) => ({ save: save(id).disabled, recut: recut(id).disabled, approve: approve(id).disabled, reject: reject(id).disabled });
const choose = (id: string, base: string) => fireEvent.change(screen.getByTestId(`identity-variant-${id}`), { target: { value: base } });
const errorOn = (id: string) => screen.queryByTestId(`identity-error-${id}`)?.textContent ?? null;
/**
 * What a direct call to the hook resolved to by now, without waiting: a refused action resolves false at once; a sent
 * one is still on its way (so a regression shows as a failed check, never as a test left waiting).
 */
const settledNow = (p: Promise<unknown>) => Promise.race([p, Promise.resolve('still on its way')]);
/** Requests sent so far, per kind, as [project, card, argument]. */
const requests = () => ({
  saves: api.saveRc3IdentityRecord.mock.calls.map((c) => [c[0], c[1], c[3]]),
  cuts: api.cutRc3Crops.mock.calls.map((c) => [c[0], c[1], c[2]]),
  decisions: api.decideRc3Crops.mock.calls.map((c) => [c[0], c[1], c[2]]),
});

/** Every action waits until the test answers it. */
let saves: Array<ReturnType<typeof deferred<{ record: Rc3IdentityRecord }>>>;
let cuts: Array<ReturnType<typeof deferred<unknown>>>;
let decisions: Array<ReturnType<typeof deferred<unknown>>>;
let saved: Rc3IdentityList['records'];
let reads: string[];

async function open(projectId = 'p1') {
  const view = render(page(projectId));
  await waitFor(() => {
    for (const id of [A, B]) {
      expect((screen.getByTestId(`identity-variant-${id}`) as HTMLSelectElement).value).toBe(saved[id]?.inheritsFrom ?? '');
      expect(card(id).queryByText(t('studio_form_unsaved'))).toBeNull();
      expect(recut(id)).toBeTruthy();
    }
  });
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  saves = [];
  cuts = [];
  decisions = [];
  reads = [];
  saved = RECORDS;
  api.fetchRc3Identity.mockReset();
  api.saveRc3IdentityRecord.mockReset();
  api.cutRc3Crops.mockReset();
  api.decideRc3Crops.mockReset();
  api.fetchRc3Identity.mockImplementation(async (projectId: string) => {
    reads.push(projectId);
    return listOf(saved);
  });
  api.saveRc3IdentityRecord.mockImplementation(() => {
    const d = deferred<{ record: Rc3IdentityRecord }>();
    saves.push(d);
    return d.promise;
  });
  api.cutRc3Crops.mockImplementation(() => {
    const d = deferred<unknown>();
    cuts.push(d);
    return d.promise;
  });
  api.decideRc3Crops.mockImplementation(() => {
    const d = deferred<unknown>();
    decisions.push(d);
    return d.promise;
  });
});
afterEach(cleanup);

const ALL_OFF = { save: true, recut: true, approve: true, reject: true };

describe('crop cut and crop decision share the card\'s busy mark (fix pass 9; rule of fix pass 8)', () => {
  it('1. recut A on its way: A\'s Save (with an unsaved change), approve and reject are disabled; a direct save sends nothing; B is free', async () => {
    await open();
    choose(A, 'C_C');
    expect(save(A).disabled).toBe(false);
    fireEvent.click(recut(A));
    expect(controls(A)).toEqual(ALL_OFF);
    fireEvent.click(save(A));
    let direct!: Promise<boolean>;
    act(() => {
      direct = latest.saveRecord(A, { inheritsFrom: 'C_C', ageNote: '', constraints: [] }, 3);
    });
    expect(requests().saves).toEqual([]);
    expect(await settledNow(direct)).toBe(false);
    expect(controls(B)).toEqual({ save: true, recut: false, approve: false, reject: false });
    expect(requests()).toEqual({ saves: [], cuts: [['p1', A, true]], decisions: [] });
    await act(async () => cuts[0].resolve({}));
    expect(controls(A)).toEqual({ save: false, recut: false, approve: false, reject: false });
  });

  it('2. Save A on its way: A\'s recut is disabled; a direct cut sends nothing', async () => {
    await open();
    choose(A, 'C_C');
    fireEvent.click(save(A));
    expect(controls(A)).toEqual(ALL_OFF);
    fireEvent.click(recut(A));
    act(() => {
      void latest.cut(A, true);
    });
    expect(requests()).toEqual({ saves: [['p1', A, 3]], cuts: [], decisions: [] });
    saved = { ...saved, [A]: rec('C_C', 4) };
    await act(async () => saves[0].resolve({ record: rec('C_C', 4) }));
    expect(recut(A).disabled).toBe(false);
  });

  it('3. approve A on its way: A\'s Save is disabled; a direct save sends nothing', async () => {
    await open();
    choose(A, 'C_C');
    fireEvent.click(approve(A));
    expect(controls(A)).toEqual(ALL_OFF);
    fireEvent.click(save(A));
    let direct!: Promise<boolean>;
    act(() => {
      direct = latest.saveRecord(A, { inheritsFrom: 'C_C', ageNote: '', constraints: [] }, 3);
    });
    expect(requests().saves).toEqual([]);
    expect(await settledNow(direct)).toBe(false);
    expect(requests()).toEqual({ saves: [], cuts: [], decisions: [['p1', A, 'approved']] });
  });

  it('4. Save A on its way: approve and reject A are disabled; a direct decision sends nothing', async () => {
    await open();
    choose(A, 'C_C');
    fireEvent.click(save(A));
    fireEvent.click(approve(A));
    fireEvent.click(reject(A));
    act(() => {
      void latest.decide(A, 'rejected');
    });
    expect(controls(A)).toEqual(ALL_OFF);
    expect(requests()).toEqual({ saves: [['p1', A, 3]], cuts: [], decisions: [] });
  });

  it('5. recut A on its way: approve and reject A are disabled; a direct decision sends nothing', async () => {
    await open();
    fireEvent.click(recut(A));
    fireEvent.click(approve(A));
    act(() => {
      void latest.decide(A, 'approved');
    });
    expect(controls(A)).toEqual(ALL_OFF);
    expect(requests()).toEqual({ saves: [], cuts: [['p1', A, true]], decisions: [] });
  });

  it('6. Save B on its way: A can still save, recut and decide (one action at a time on A)', async () => {
    await open();
    choose(B, 'C_C');
    fireEvent.click(save(B));
    choose(A, 'C_C');
    expect(controls(A)).toEqual({ save: false, recut: false, approve: false, reject: false });
    fireEvent.click(save(A));
    expect(requests()).toEqual({ saves: [['p1', B, 2], ['p1', A, 3]], cuts: [], decisions: [] });
    expect(controls(A)).toEqual(ALL_OFF);
    expect(controls(B)).toEqual(ALL_OFF);
    expect(latest.busy).toEqual([B, A]);
  });

  it('7. a failed crop action frees A again (with its error); a retry is sent', async () => {
    await open();
    fireEvent.click(recut(A));
    await act(async () => cuts[0].reject(new Error('cut failed')));
    expect(errorOn(A)).toBe('cut failed');
    expect(controls(A)).toEqual({ save: true, recut: false, approve: false, reject: false });
    fireEvent.click(recut(A));
    expect(requests().cuts).toEqual([
      ['p1', A, true],
      ['p1', A, true],
    ]);
  });

  it('8. a crop action that completes clears only A\'s mark: B\'s decision is still on its way', async () => {
    await open();
    fireEvent.click(recut(A));
    fireEvent.click(approve(B));
    expect(latest.busy).toEqual([A, B]);
    await act(async () => cuts[0].resolve({}));
    expect(latest.busy).toEqual([B]);
    expect(controls(A)).toEqual({ save: true, recut: false, approve: false, reject: false });
    expect(controls(B)).toEqual(ALL_OFF);
    expect(requests()).toEqual({ saves: [], cuts: [['p1', A, true]], decisions: [['p1', B, 'approved']] });
    await act(async () => decisions[0].resolve({}));
    expect(latest.busy).toEqual([]);
  });

  it('9. an earlier lifetime\'s crop cut finishing after a later decision on the same card: A stays busy; nothing of p1 is read', async () => {
    const view = await open();
    fireEvent.click(recut(A));
    saved = { [A]: rec('C_T', 7), [B]: rec('C_T', 5) };
    view.rerender(page('p2'));
    await waitFor(() => expect(latest.listProject).toBe('p2'));
    expect(controls(A)).toEqual({ save: true, recut: false, approve: false, reject: false });
    fireEvent.click(approve(A));
    const readsBefore = [...reads];
    await act(async () => cuts[0].resolve({}));
    expect(controls(A)).toEqual(ALL_OFF);
    expect(latest.busy).toEqual([A]);
    expect(reads).toEqual(readsBefore);
    expect(requests()).toEqual({ saves: [], cuts: [['p1', A, true]], decisions: [['p2', A, 'approved']] });
    await act(async () => decisions[0].resolve({}));
    expect(latest.busy).toEqual([]);
    expect(reads).toEqual([...readsBefore, 'p2']);
  });
});

describe('CC-2 phase review L-b: with the approved crops on, crops are decided in Step 3', () => {
  function Step3Page() {
    const identity = useRc3Identity('p1', true, 'k1');
    return <IdentityPanel entityId={A} drawn others={OTHERS} identity={identity} cropsInStep3 />;
  }

  it('shows no crops and no crop actions here, only where they are decided', async () => {
    render(
      <LanguageProvider>
        <Step3Page />
      </LanguageProvider>
    );
    expect((await screen.findByTestId(`identity-crops-in-step3-${A}`)).textContent).toBe(t('rc3_identity_crops_in_step3'));
    await waitFor(() => expect(api.fetchRc3Identity).toHaveBeenCalled());
    for (const key of ['rc3_identity_recut', 'rc3_identity_approve', 'rc3_identity_reject', 'rc3_identity_cut'] as const) {
      expect(screen.queryByText(t(key))).toBeNull();
    }
    expect(screen.queryByAltText(t('rc3_identity_crop_face'))).toBeNull();
  });
});
