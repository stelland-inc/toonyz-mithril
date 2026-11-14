// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const mockSubscribe = vi.fn();
const mockSet = vi.fn();
const callRc3World = vi.fn();

vi.mock('../../services/firestore/rc3Ledger', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/firestore/rc3Ledger')>()),
  subscribeToRc3Ledger: (...args: unknown[]) => mockSubscribe(...args),
  setRc3LedgerStatus: (...args: unknown[]) => mockSet(...args),
}));
vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import { LedgerPanel } from './LedgerPanel';

const blind = {
  entryId: 'e1', entityId: 'C_NARIN', name: 'Narin', attribute: 'condition', key: 'vision', value: 'blind',
  detail: 'eyes clouded', permanence: 'permanent', scope: 'arc', validFrom: { sceneId: 'S05', shotId: 'S05_SH030' },
  validUntil: null, origin: 'staging', status: 'proposed',
};

const emit = (entries: unknown[]) =>
  mockSubscribe.mockImplementation((_p: string, cb: (e: unknown[]) => void) => {
    cb(entries);
    return () => {};
  });

const show = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }) =>
  render(
    <LanguageProvider>
      <LedgerPanel projectId="p1" approver={approver} />
    </LanguageProvider>
  );

beforeEach(() => {
  mockSubscribe.mockReset();
  mockSet.mockReset();
  callRc3World.mockReset();
  callRc3World.mockResolvedValue({});
  vi.stubEnv('NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED', 'true');
  emit([blind]);
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe('LedgerPanel with ledger v2 (W3)', () => {
  it('shows the value, detail, permanence and end of a fact', () => {
    emit([blind, { ...blind, entryId: 'e2', validUntil: { projectId: 'p1', sceneId: 'S09' }, origin: 'pd' }]);
    show();
    const row = screen.getByTestId('ledger-e1').textContent ?? '';
    expect(row).toContain(interpolate(t('rc3_ledger_condition_value'), { name: 'Narin', value: 'blind' }));
    expect(row).toContain('(eyes clouded)');
    expect(screen.getByTestId('ledger-permanence-e1').textContent).toBe(t('rc3_ledger_permanent'));
    expect(screen.getByTestId('ledger-until-e2').textContent).toBe(interpolate(t('rc3_ledger_until'), { scene: 'S09' }));
    expect(screen.getByTestId('ledger-e2').textContent).toContain(t('rc3_ledger_by_pd'));
    expect(screen.queryByTestId('ledger-end-open-e2')).toBeNull(); // already ended
  });

  it('approves through the backend, not the client', async () => {
    show();
    fireEvent.click(screen.getByText(t('rc3_ledger_approve')));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('ledger', { projectId: 'p1', decision: 'approve', entryId: 'e1' })
    );
    expect(mockSet).not.toHaveBeenCalled();
  });

  it('corrects and ends a fact', async () => {
    show();
    fireEvent.click(screen.getByTestId('ledger-edit-open-e1'));
    fireEvent.change(screen.getByTestId('ledger-edit-value'), { target: { value: 'partly blind' } });
    fireEvent.change(screen.getByTestId('ledger-edit-permanence'), { target: { value: 'lasting' } });
    fireEvent.click(screen.getByTestId('ledger-edit-save'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('ledger', {
        projectId: 'p1', decision: 'edit', entryId: 'e1', value: 'partly blind', detail: 'eyes clouded', permanence: 'lasting',
      })
    );
    await waitFor(() => expect(screen.queryByTestId('ledger-edit-e1')).toBeNull());

    fireEvent.click(screen.getByTestId('ledger-end-open-e1'));
    expect((screen.getByTestId('ledger-end-save') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId('ledger-end-scene'), { target: { value: ' S09 ' } });
    fireEvent.click(screen.getByTestId('ledger-end-save'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('ledger', { projectId: 'p1', decision: 'end', entryId: 'e1', untilSceneId: 'S09' })
    );
  });

  it('adds a fact with its sources, even to an empty ledger', async () => {
    emit([]);
    show();
    fireEvent.change(screen.getByTestId('ledger-add-entity'), { target: { value: 'L_FOREST' } });
    fireEvent.change(screen.getByTestId('ledger-add-attribute'), { target: { value: 'place_condition' } });
    fireEvent.change(screen.getByTestId('ledger-add-value'), { target: { value: 'burned' } });
    fireEvent.change(screen.getByTestId('ledger-add-scene'), { target: { value: 'S08' } });
    fireEvent.change(screen.getByTestId('ledger-add-sources'), { target: { value: 'P0093, P0094' } });
    fireEvent.click(screen.getByTestId('ledger-add-save'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('ledger', {
        projectId: 'p1', decision: 'add', entityId: 'L_FOREST', name: undefined, attribute: 'place_condition', key: undefined,
        value: 'burned', detail: undefined, permanence: undefined, sceneId: 'S08', sourceRefs: ['P0093', 'P0094'],
      })
    );
    await waitFor(() => expect((screen.getByTestId('ledger-add-entity') as HTMLInputElement).value).toBe(''));
    cleanup();
    show(null);
    expect(screen.queryByTestId('ledger')).toBeNull();
  });

  it('says when a decision fails', async () => {
    callRc3World.mockRejectedValue(new Error('down'));
    show();
    fireEvent.click(screen.getByText(t('rc3_ledger_retire')));
    expect(await screen.findByText(t('rc3_ledger_save_failed'))).toBeTruthy();
  });

  it('labels an ability fact by its ability (W7)', () => {
    emit([{ ...blind, entryId: 'e9', attribute: 'ability', key: 'abl_fire', value: 'unavailable', detail: '' }]);
    show();
    expect(screen.getByTestId('ledger-e9').textContent).toContain(
      interpolate(t('rc3_ledger_ability'), { name: 'Narin', ability: 'abl_fire', value: 'unavailable' })
    );
  });

  it('labels relationship and identity facts (W8)', () => {
    emit([
      { ...blind, entryId: 'e10', attribute: 'relationship', key: 'status', value: 'estranged', detail: '' },
      { ...blind, entryId: 'e11', attribute: 'identity_state', key: 'identity', value: 'ids_fox', detail: '' },
    ]);
    show();
    expect(screen.getByTestId('ledger-e10').textContent).toContain(
      interpolate(t('rc3_ledger_relationship'), { name: 'Narin', value: 'estranged' })
    );
    expect(screen.getByTestId('ledger-e11').textContent).toContain(
      interpolate(t('rc3_ledger_identity_state'), { name: 'Narin', value: 'ids_fox' })
    );
  });
});
