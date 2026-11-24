// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CreditGrant } from '../services/firestore/types';

import { GrantCreditsDialog } from './GrantCreditsDialog';

const fetchMock = vi.fn();
const grant = (id: string, amount: number): CreditGrant => ({
  id,
  user_id: 'u2',
  amount_usd: amount,
  note: `note ${id}`,
  granted_by: 'a1',
  created_at: '2026-11-23T10:00:00Z',
});

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('GrantCreditsDialog (#1053 S11)', () => {
  it('posts the amount in USD, then shows the new grant in the history', async () => {
    let grants: CreditGrant[] = [grant('g0', 2)];
    fetchMock.mockImplementation(async (url: string, init?: { method?: string; body?: string }) => {
      if (init?.method === 'POST') {
        grants = [grant('g1', -1.5), ...grants];
        return { ok: true, json: async () => ({ grant: grants[0] }) };
      }
      return { ok: true, json: async () => ({ grants }) };
    });
    render(
      <GrantCreditsDialog
        open
        onOpenChange={() => {}}
        target={{ id: 'u2', displayName: 'Una' }}
        credits={{ user_id: 'u2', total_used_usd: 1, baseline_used_usd: 0, granted_usd: 2 }}
      />,
    );
    await screen.findByText(/note g0/);
    expect(screen.getByText(/balance \$1\.00/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Amount (USD)'), { target: { value: '-1.5' } });
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'fix' } });
    fireEvent.click(screen.getByRole('button', { name: 'Grant' }));

    await screen.findByText(/note g1/);
    const post = fetchMock.mock.calls.find((c) => c[1]?.method === 'POST');
    expect(post?.[0]).toBe('/api/mithril/admin/credits/grants');
    expect(JSON.parse(post?.[1].body)).toEqual({ userId: 'u2', amountUsd: -1.5, note: 'fix' });
    expect(screen.getByText('-$1.50')).toBeTruthy();
  });

  it('shows the backend error and keeps the form', async () => {
    fetchMock.mockImplementation(async (_url: string, init?: { method?: string }) =>
      init?.method === 'POST'
        ? { ok: false, json: async () => ({ error: 'Admin only' }) }
        : { ok: true, json: async () => ({ grants: [] }) },
    );
    render(
      <GrantCreditsDialog open onOpenChange={() => {}} target={{ id: 'u2', displayName: 'Una' }} credits={null} />,
    );
    await screen.findByText('None yet.');
    expect(screen.getByText(/none granted/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Amount (USD)'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Grant' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('Admin only'));
  });
});
