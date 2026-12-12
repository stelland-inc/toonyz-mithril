// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { PicturePin, PinCrops } from '@/lib/rc4/picturePins';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { usePicturePins } from '../hooks/usePicturePins';
import { FakeStep3Store, ageState, fact, person } from '../utils/step3RecordsFake.testkit';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * CC-2: the owner cuts and approves the crops of a pinned picture on the character page
 * (`/api/rc4-picture-pins/crops`). Against the Step 3 routes' fake and a small fake of the pin and crop routes.
 */

const t = (key: TranslationKey) => translate(key, 'en');
const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const PICTURE = 'https://cdn/x.png';

let store: FakeStep3Store;
let pins: PicturePin[];
let refusal: string | null;
const sent: Record<string, unknown>[] = [];

function Harness({ cropsOn }: { cropsOn: boolean }) {
  const records = useRc3Step3Records('proj1', true);
  const picturePins = usePicturePins('proj1', true, cropsOn);
  return <Step3CharacterRecords records={records} pins={picturePins} pictureOf={(cardId) => (cardId === 'card_mira' ? PICTURE : null)} />;
}

function show(cropsOn = true) {
  window.localStorage.setItem('language_override', 'en');
  return render(
    <LanguageProvider>
      <Harness cropsOn={cropsOn} />
    </LanguageProvider>
  );
}

const pinned = (crops?: PinCrops | null): PicturePin => ({
  recordKey: 'chr_mira', stateKey: 'st_now', version: 1, cardId: 'card_mira', imageRef: PICTURE, ...(crops !== undefined ? { crops } : {}),
});
const cutOf = (cutId: string) => ({ cutId, imageRef: PICTURE, refs: { face: `https://cdn/${cutId}/face.png`, body: `https://cdn/${cutId}/body.png` } });

async function fetchAll(input: RequestInfo | URL, init?: RequestInit) {
  const url = String(input);
  if (url === '/api/rc4-picture-pins/crops') {
    const body = JSON.parse(String(init?.body));
    sent.push(body);
    if (refusal) return new Response(JSON.stringify({ code: refusal }), { status: 409 });
    const crops = pins[0].crops ?? { cut: null, decision: null, usable: false };
    if (body.action === 'cut') {
      pins = [pinned({ ...crops, cut: cutOf(body.force ? 'c2' : 'c1') })];
    } else if (body.action === 'whole') {
      pins = [pinned({ ...crops, decision: { status: 'whole', cutId: null, imageRef: body.imageRef, refs: {} }, usable: true })];
    } else {
      const decision = { status: body.decision, cutId: body.cutId, imageRef: PICTURE, refs: crops.cut?.refs ?? {} };
      pins = [pinned({ ...crops, decision, usable: body.decision === 'approved' })];
    }
    return new Response(JSON.stringify({ crops: pins[0].crops }));
  }
  if (url.startsWith('/api/rc4-picture-pins')) return new Response(JSON.stringify({ pins }));
  return store.fetch(url, init);
}

beforeEach(() => {
  store = new FakeStep3Store('u1');
  store.add(
    person('chr_mira', { ko: '미라', en: 'Mira' }, [
      ageState('st_now', 'middle_aged', {
        apparentAge: design('45세'), hairColour: design('검은 머리'), hairStyle: design('단정히 묶은 머리'),
        eyes: design('검은 눈'), build: design('보통 체형'), outfit: design('앞치마'),
      }, 'card_mira'),
    ]),
    { approved: true }
  );
  pins = [pinned()];
  refusal = null;
  sent.length = 0;
  vi.stubGlobal('fetch', vi.fn(fetchAll));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const card = async () => (await screen.findByRole('heading', { name: 'Mira' })).closest('article') as HTMLElement;
const cropsLine = async () => within(await card()).findByTestId('step3-pin-crops');

describe('CC-2: the crops of a pinned picture', () => {
  it('with no crops the line says shots wait; cutting shows them, and approving makes them the ones used', async () => {
    show();
    const line = await cropsLine();
    expect(line.dataset.crops).toBe('none');
    expect(line.textContent).toContain(t('rc3_s3crops_none'));
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_cut') }));
    await waitFor(() => expect(line.dataset.crops).toBe('waiting'));
    expect(sent[0]).toEqual({ action: 'cut', projectId: 'proj1', recordKey: 'chr_mira', stateKey: 'st_now', imageRef: PICTURE, force: false });
    expect(within(line).getByRole('img', { name: t('rc3_s3crops_face') }).getAttribute('src')).toBe('https://cdn/c1/face.png');
    expect(within(line).getByRole('img', { name: t('rc3_s3crops_body') }).getAttribute('src')).toBe('https://cdn/c1/body.png');
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_approve') }));
    await waitFor(() => expect(line.dataset.crops).toBe('approved'));
    expect(sent[1]).toEqual({ action: 'decide', projectId: 'proj1', recordKey: 'chr_mira', stateKey: 'st_now', cutId: 'c1', decision: 'approved' });
    expect(line.textContent).toContain(t('rc3_s3crops_approved'));
    expect(within(line).queryByRole('button', { name: t('rc3_s3crops_approve') })).toBeNull();
  });

  it('rejecting says so and asks for a new cut; cutting again sends force', async () => {
    pins = [pinned({ cut: cutOf('c1'), decision: null, usable: false })];
    show();
    const line = await cropsLine();
    await waitFor(() => expect(line.dataset.crops).toBe('waiting'));
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_reject') }));
    await waitFor(() => expect(line.dataset.crops).toBe('rejected'));
    expect(line.textContent).toContain(t('rc3_s3crops_rejected'));
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_cut_again') }));
    await waitFor(() => expect(line.dataset.crops).toBe('waiting'));
    expect(sent[1]).toMatchObject({ action: 'cut', force: true });
  });

  it('approved crops stay in use while a newer cut waits, and rejecting that cut keeps them (review L-1)', async () => {
    pins = [
      pinned({
        cut: cutOf('c2'),
        decision: { status: 'approved', cutId: 'c1', imageRef: PICTURE, refs: cutOf('c1').refs },
        usable: true,
      }),
    ];
    show();
    const line = await cropsLine();
    await waitFor(() => expect(line.dataset.crops).toBe('approvedNewCut'));
    expect(line.textContent).toContain(t('rc3_s3crops_new_cut'));
    expect(within(line).getByRole('img', { name: t('rc3_s3crops_face') }).getAttribute('src')).toBe('https://cdn/c2/face.png');
    expect(within(line).getByRole('button', { name: t('rc3_s3crops_approve') })).toBeTruthy();
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_reject') }));
    await waitFor(() => expect(sent[0]).toEqual({ action: 'decide', projectId: 'proj1', recordKey: 'chr_mira', stateKey: 'st_now', cutId: 'c2', decision: 'rejected' }));
  });

  it('when no crops suit, the owner may send the whole picture (phase review M-2)', async () => {
    show();
    const line = await cropsLine();
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_use_whole') }));
    await waitFor(() => expect(line.dataset.crops).toBe('whole'));
    expect(sent[0]).toEqual({ action: 'whole', projectId: 'proj1', recordKey: 'chr_mira', stateKey: 'st_now', imageRef: PICTURE });
    expect(line.textContent).toContain(t('rc3_s3crops_whole'));
    expect(within(line).queryByRole('button', { name: t('rc3_s3crops_use_whole') })).toBeNull();
  });

  it('a refusal is said in plain words', async () => {
    pins = [pinned({ cut: cutOf('c1'), decision: null, usable: false })];
    refusal = 'cut_changed';
    show();
    const line = await cropsLine();
    await waitFor(() => expect(line.dataset.crops).toBe('waiting'));
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3crops_approve') }));
    const pinLine = within(await card()).getByTestId('step3-picture-pin');
    expect((await within(pinLine).findByRole('alert')).textContent).toBe(t('rc3_s3crops_failed_changed'));
  });

  it('crops show only for a current pin', async () => {
    pins = [{ ...pinned(), imageRef: 'https://cdn/old.png' }];
    show();
    const pinLine = await within(await card()).findByTestId('step3-picture-pin');
    await waitFor(() => expect(pinLine.dataset.pin).toBe('changed'));
    expect(within(pinLine).queryByTestId('step3-pin-crops')).toBeNull();
  });

  it('without the switch there is no crops line', async () => {
    show(false);
    const pinLine = await within(await card()).findByTestId('step3-picture-pin');
    await waitFor(() => expect(pinLine.dataset.pin).toBe('pinned'));
    expect(within(pinLine).queryByTestId('step3-pin-crops')).toBeNull();
  });
});
