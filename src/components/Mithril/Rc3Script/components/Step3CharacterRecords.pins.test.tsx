// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { PicturePin } from '@/lib/rc4/picturePins';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { usePicturePins } from '../hooks/usePicturePins';
import { FakeStep3Store, ageState, fact, person } from '../utils/step3RecordsFake.testkit';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * CC-1: the owner approves the exact picture of an approved look on the character page (`/api/rc4-picture-pins`).
 * Against the Step 3 routes' fake and a small fake of the pin route.
 */

const t = (key: TranslationKey) => translate(key, 'en');
const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });

let store: FakeStep3Store;
let pins: PicturePin[];
let pinRefusal: string | null;
const sent: unknown[] = [];

let shown: string | null = 'https://cdn/x.png';

function Harness({ withPins = true }: { withPins?: boolean }) {
  const records = useRc3Step3Records('proj1', true);
  const picturePins = usePicturePins('proj1', withPins);
  return (
    <Step3CharacterRecords
      records={records}
      pins={withPins ? picturePins : undefined}
      pictureOf={(cardId) => (cardId === 'card_mira' ? shown : null)}
    />
  );
}

function show(withPins = true) {
  window.localStorage.setItem('language_override', 'en');
  return render(
    <LanguageProvider>
      <Harness withPins={withPins} />
    </LanguageProvider>
  );
}

async function fetchAll(input: RequestInfo | URL, init?: RequestInit) {
  const url = String(input);
  if (url.startsWith('/api/rc4-picture-pins')) {
    if (init?.method === 'POST') {
      const body = JSON.parse(String(init.body));
      sent.push(body);
      if (pinRefusal) return new Response(JSON.stringify({ code: pinRefusal }), { status: 409 });
      pins = [{ recordKey: body.recordKey, stateKey: body.stateKey, version: body.version, cardId: 'card_mira', imageRef: body.imageRef }];
      return new Response(JSON.stringify({ pin: pins[0] }));
    }
    return new Response(JSON.stringify({ pins }));
  }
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
  pins = [];
  pinRefusal = null;
  shown = 'https://cdn/x.png';
  sent.length = 0;
  vi.stubGlobal('fetch', vi.fn(fetchAll));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const card = async () => (await screen.findByRole('heading', { name: 'Mira' })).closest('article') as HTMLElement;

describe('CC-1: the picture of an approved look', () => {
  it('with no pin the line says shots wait, and approving the current picture pins it', async () => {
    show();
    const line = await within(await card()).findByTestId('step3-picture-pin');
    expect(line.dataset.pin).toBe('none');
    expect(line.textContent).toContain(t('rc3_s3pin_none'));
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3pin_button') }));
    await waitFor(() => expect(within(line).getByText(interpolate(t('rc3_s3pin_pinned'), { version: 1 }))).toBeTruthy());
    expect(sent).toEqual([{ projectId: 'proj1', recordKey: 'chr_mira', stateKey: 'st_now', imageRef: 'https://cdn/x.png', version: 1 }]);
    expect(within(line).getByRole('img', { name: t('rc3_s3pin_preview') }).getAttribute('src')).toBe('https://cdn/x.png');
  });

  it('a pin made under an older approval asks for the current picture', async () => {
    pins = [{ recordKey: 'chr_mira', stateKey: 'st_now', version: 0, cardId: 'card', imageRef: 'https://cdn/old.png' }];
    show();
    const line = await within(await card()).findByTestId('step3-picture-pin');
    await waitFor(() => expect(line.dataset.pin).toBe('old'));
    expect(line.textContent).toContain(t('rc3_s3pin_old'));
  });

  it('a sheet redrawn after its picture was approved says so', async () => {
    pins = [{ recordKey: 'chr_mira', stateKey: 'st_now', version: 1, cardId: 'card_mira', imageRef: 'https://cdn/old.png' }];
    show();
    const line = await within(await card()).findByTestId('step3-picture-pin');
    await waitFor(() => expect(line.dataset.pin).toBe('changed'));
    expect(line.textContent).toContain(t('rc3_s3pin_changed'));
  });

  it('with no picture on the sheet there is nothing to approve', async () => {
    shown = null;
    show();
    const line = await within(await card()).findByTestId('step3-picture-pin');
    expect((within(line).getByRole('button', { name: t('rc3_s3pin_button') }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('a refusal because the picture changed meanwhile is said in plain words', async () => {
    pinRefusal = 'sheet_changed';
    show();
    const line = await within(await card()).findByTestId('step3-picture-pin');
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3pin_button') }));
    expect((await within(line).findByRole('alert')).textContent).toBe(t('rc3_s3pin_failed_changed'));
  });

  it('a refusal is said in plain words and nothing changes', async () => {
    pinRefusal = 'drawn_from_an_older_version';
    show();
    const line = await within(await card()).findByTestId('step3-picture-pin');
    fireEvent.click(within(line).getByRole('button', { name: t('rc3_s3pin_button') }));
    expect((await within(line).findByRole('alert')).textContent).toBe(t('rc3_s3pin_failed_older'));
    expect(line.dataset.pin).toBe('none');
  });

  it('without the switch there is no line and nothing is read', async () => {
    show(false);
    await card();
    expect(screen.queryByTestId('step3-picture-pin')).toBeNull();
    const calls = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.map((c) => String(c[0]));
    expect(calls.some((u) => u.startsWith('/api/rc4-picture-pins'))).toBe(false);
  });
});
