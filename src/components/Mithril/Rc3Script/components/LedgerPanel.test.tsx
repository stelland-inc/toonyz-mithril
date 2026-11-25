// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const mockSubscribe = vi.fn();
const mockSet = vi.fn();

vi.mock('../../services/firestore/rc3Ledger', () => ({
  subscribeToRc3Ledger: (...args: unknown[]) => mockSubscribe(...args),
  setRc3LedgerStatus: (...args: unknown[]) => mockSet(...args),
}));

import { LedgerPanel } from './LedgerPanel';

const entry = (over: Record<string, unknown> = {}) => ({
  entryId: 'e1', entityId: 'P2', name: 'Eunho', attribute: 'possession', value: 'a school bag', scope: 'series',
  validFrom: { sceneId: 'SC1', shotId: 'SH2' }, status: 'proposed', ...over,
});

const show = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }) =>
  render(
    <LanguageProvider>
      <LedgerPanel projectId="p1" approver={approver} />
    </LanguageProvider>
  );

const emit = (entries: unknown[]) =>
  mockSubscribe.mockImplementation((_p: string, cb: (e: unknown[]) => void) => {
    cb(entries);
    return () => {};
  });

beforeEach(() => {
  mockSubscribe.mockReset();
  mockSet.mockReset().mockResolvedValue(undefined);
  emit([entry()]);
});
afterEach(cleanup);

describe('LedgerPanel (batch 14)', () => {
  it('shows each proposed fact and saves the PD decision', async () => {
    show();
    const row = screen.getByTestId('ledger-e1');
    expect(row.textContent).toContain(interpolate(t('rc3_ledger_possession'), { name: 'Eunho', value: 'a school bag' }));
    expect(row.textContent).toContain(t('rc3_ledger_scope_series'));
    fireEvent.click(screen.getByText(t('rc3_ledger_approve')));
    await waitFor(() => expect(mockSet).toHaveBeenCalledWith('p1', 'e1', 'approved', 'PD Kim'));
  });

  it('offers only the other decision once decided, and none without an approver', () => {
    emit([entry({ status: 'approved' })]);
    show();
    expect(screen.queryByText(t('rc3_ledger_approve'))).toBeNull();
    expect(screen.getByText(t('rc3_ledger_retire'))).toBeTruthy();
    cleanup();
    show(null);
    expect(screen.queryByText(t('rc3_ledger_retire'))).toBeNull();
  });

  it('renders nothing without entries', () => {
    emit([]);
    const { container } = show();
    expect(container.textContent).toBe('');
  });
});
