// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { AccountBalanceState } from '../hooks/useAccountBalance';
import type { GroupedCharge } from '../services/firestore/types';

let state: AccountBalanceState;

vi.mock('../hooks/useAccountBalance', () => ({ useAccountBalance: () => state }));
vi.mock('@/contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: TranslationKey) => translate(key, 'en') }),
}));

import { BalanceChip } from './BalanceChip';

const base: AccountBalanceState = {
  loaded: true,
  remainingUsd: 4,
  grantedUsd: 5,
  projectSpentUsd: 1,
  charges: [],
  chargesError: false,
  isAdmin: false,
};

afterEach(cleanup);

describe('BalanceChip states (#1053 S13, S10a)', () => {
  it('shows the balance and this project spend', () => {
    state = base;
    render(<BalanceChip projectId="p1" />);
    expect(screen.getByText('Balance $4.00')).toBeTruthy();
    expect(screen.getByText('This project: $1.00 spent')).toBeTruthy();
    expect(screen.getByRole('button').getAttribute('data-level')).toBe('ok');
  });

  it('turns amber below 10% of granted', () => {
    state = { ...base, remainingUsd: 0.4 };
    render(<BalanceChip projectId="p1" />);
    expect(screen.getByRole('button').getAttribute('data-level')).toBe('low');
  });

  it('turns red at zero or less', () => {
    state = { ...base, remainingUsd: -0.2 };
    render(<BalanceChip projectId="p1" />);
    expect(screen.getByText('Balance -$0.20')).toBeTruthy();
    expect(screen.getByRole('button').getAttribute('data-level')).toBe('empty');
  });

  it('says no credits granted for a user with no grant', () => {
    state = { ...base, remainingUsd: null, grantedUsd: null };
    render(<BalanceChip projectId="p1" />);
    expect(screen.getByText('No credits granted')).toBeTruthy();
  });

  it('says not limited for an admin with no grant', () => {
    state = { ...base, remainingUsd: null, grantedUsd: null, isAdmin: true };
    render(<BalanceChip projectId="p1" />);
    expect(screen.getByText('Not limited')).toBeTruthy();
  });

  it('renders nothing until the first snapshot', () => {
    state = { ...base, loaded: false };
    const { container } = render(<BalanceChip projectId="p1" />);
    expect(container.innerHTML).toBe('');
  });
});

describe('charges panel (#1053 S14)', () => {
  const charge = (over: Partial<GroupedCharge>): GroupedCharge => ({
    jobId: 'j1',
    projectId: 'p1',
    jobType: 'rc3_frame',
    deductedUsd: 0.039,
    beforeUsd: 4.039,
    afterUsd: 4,
    estimated: false,
    createdAt: '2026-11-23T10:00:00Z',
    ...over,
  });

  it('lists grouped charges with before and after; old rows show cost only', () => {
    state = {
      ...base,
      charges: [
        charge({}),
        charge({ jobId: 'j2', jobType: 'rc3_clip', deductedUsd: 0.6, beforeUsd: null, afterUsd: null, estimated: true }),
      ],
    };
    render(<BalanceChip projectId="p1" />);
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText('Frame')).toBeTruthy();
    expect(screen.getByText('Deducted $0.04')).toBeTruthy();
    expect(screen.getByText('Balance $4.04 → $4.00')).toBeTruthy();
    expect(screen.getByText('Video clip')).toBeTruthy();
    expect(screen.getByText('Deducted $0.60')).toBeTruthy();
    expect(screen.getByText('Estimated')).toBeTruthy();
    expect(screen.getAllByText(/^Balance \$/)).toHaveLength(2); // the chip itself, and the one job that has a balance
  });

  it('shows the empty and error states', () => {
    state = base;
    render(<BalanceChip projectId="p1" />);
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText('No charges yet.')).toBeTruthy();
    cleanup();
    state = { ...base, chargesError: true };
    render(<BalanceChip projectId="p1" />);
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText('Could not load charges.')).toBeTruthy();
  });
});
