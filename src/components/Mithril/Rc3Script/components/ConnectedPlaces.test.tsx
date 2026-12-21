// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3SheetRow } from '../utils/sheets';
import { ConnectedPlaces } from './ConnectedPlaces';

const place = (id: string) => ({ kind: 'background', id, label: id }) as unknown as Rc3SheetRow;
const [hall, kitchen, roof] = ['L_HALL', 'L_KITCHEN', 'L_ROOF'].map(place);
const show = (onChange: (ids: string[]) => Promise<void>) => {
  window.localStorage.setItem('language_override', 'en');
  render(
    <LanguageProvider>
      <ConnectedPlaces row={hall} connected={[kitchen]} others={[hall, kitchen, roof]} nameOf={(r) => r.label} onChange={onChange} disabled={false} />
    </LanguageProvider>
  );
};
afterEach(cleanup);

describe('ConnectedPlaces', () => {
  it('adds and removes a place; itself and the ones already there are not offered', () => {
    const onChange = vi.fn(async () => {});
    show(onChange);
    const add = screen.getByRole('combobox') as HTMLSelectElement;
    expect([...add.options].map((o) => o.value)).toEqual(['', 'L_ROOF']);
    fireEvent.change(add, { target: { value: 'L_ROOF' } });
    fireEvent.click(screen.getByRole('button'));
    expect(onChange.mock.calls).toEqual([[['L_KITCHEN', 'L_ROOF']], [[]]]);
  });

  it('says so when the change was not saved', async () => {
    show(async () => {
      throw new Error('offline');
    });
    fireEvent.click(screen.getByRole('button'));
    expect((await screen.findByRole('alert')).textContent).toBe(translate('rc3_places_connected_failed', 'en'));
  });
});
