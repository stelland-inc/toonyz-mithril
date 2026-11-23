// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { CreditTransaction, UserCredits } from '../services/firestore/types';

let onCredits: (v: UserCredits | null) => void;
let onCharges: (v: CreditTransaction[]) => void;
let auth = { user: { id: 'u1' }, isAdmin: false };

vi.mock('../auth/MithrilAuthContext', () => ({ useMithrilAuth: () => auth }));
vi.mock('@/contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: TranslationKey) => translate(key, 'en') }),
}));
vi.mock('../services/firestore/credits', () => ({
  subscribeToUserCredits: (_uid: string, cb: (v: UserCredits | null) => void) => {
    onCredits = cb;
    return vi.fn();
  },
  subscribeToUserCharges: (_uid: string, cb: (v: CreditTransaction[]) => void) => {
    onCharges = cb;
    return vi.fn();
  },
}));

import { AccountBalanceCard } from './AccountBalanceCard';

beforeEach(() => {
  auth = { user: { id: 'u1' }, isAdmin: false };
});
afterEach(cleanup);

describe('AccountBalanceCard (#1053 S15)', () => {
  it('shows granted, spent since the first grant and remaining, with charges', () => {
    render(<AccountBalanceCard />);
    act(() => {
      onCredits({ user_id: 'u1', total_used_usd: 7, baseline_used_usd: 2, granted_usd: 10 });
      onCharges([
        {
          id: 'r1',
          user_id: 'u1',
          project_id: 'p1',
          job_id: 'j1',
          job_type: 'rc3_script',
          provider_id: 'gemini',
          cost_usd: 0.1,
          created_at: '2026-11-23T10:00:00Z',
          balance_after_usd: 5,
        },
      ]);
    });
    const card = screen.getByTestId('account-balance-card');
    expect(card.textContent).toContain('Granted$10.00');
    expect(card.textContent).toContain('Spent since first grant$5.00');
    expect(card.textContent).toContain('Remaining$5.00');
    expect(screen.getByText('Script')).toBeTruthy();
    expect(screen.getByText('Balance $5.10 → $5.00')).toBeTruthy();
  });

  it('says so when no credits were granted', () => {
    render(<AccountBalanceCard />);
    act(() => {
      onCredits(null);
      onCharges([]);
    });
    expect(screen.getByText('No credits have been granted yet. Ask an admin.')).toBeTruthy();
    expect(screen.getByText('No charges yet.')).toBeTruthy();
  });

  it('says an admin with no grant has no limit', () => {
    auth = { user: { id: 'a1' }, isAdmin: true };
    render(<AccountBalanceCard />);
    act(() => onCredits({ user_id: 'a1', total_used_usd: 3 }));
    expect(screen.getByText('Admin accounts have no spend limit.')).toBeTruthy();
  });

  it('renders nothing before the first snapshot', () => {
    const { container } = render(<AccountBalanceCard />);
    expect(container.innerHTML).toBe('');
  });
});
