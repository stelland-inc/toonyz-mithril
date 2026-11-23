'use client';

import { useEffect, useMemo, useState } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth/MithrilAuthContext';
import {
  subscribeToProjectCharges,
  subscribeToProjectSpend,
  subscribeToUserCredits,
} from '@/components/Mithril/services/firestore/credits';
import { groupChargesByJob, remainingUsd } from '@/lib/credits/format';
import type {
  CreditTransaction,
  GroupedCharge,
  ProjectSpend,
  UserCredits,
} from '@/components/Mithril/services/firestore/types';

export interface AccountBalanceState {
  /** False until the first `user_credits` snapshot arrives. */
  loaded: boolean;
  /** `null` = no grant (S3). */
  remainingUsd: number | null;
  grantedUsd: number | null;
  /** This project's spend since the counter started (S5); 0 when its doc is missing. */
  projectSpentUsd: number;
  charges: GroupedCharge[];
  /** True when the charges query failed (e.g. the composite index is missing); chip still works. */
  chargesError: boolean;
  isAdmin: boolean;
}

/**
 * Live balance for the chip and panel (#1053 S13, S14). Three `onSnapshot` listeners; state is
 * reset whenever `userId` or `projectId` changes so a switch never shows the old project.
 */
export function useAccountBalance(projectId: string | null): AccountBalanceState {
  const { user, isAdmin } = useMithrilAuth();
  const userId = user?.id ?? null;

  const [credits, setCredits] = useState<UserCredits | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [projectSpend, setProjectSpend] = useState<ProjectSpend | null>(null);
  const [rows, setRows] = useState<CreditTransaction[]>([]);
  const [chargesError, setChargesError] = useState(false);

  useEffect(() => {
    setCredits(null);
    setLoaded(false);
    if (!userId) return;
    return subscribeToUserCredits(
      userId,
      (next) => {
        setCredits(next);
        setLoaded(true);
      },
      () => setLoaded(true),
    );
  }, [userId]);

  useEffect(() => {
    setProjectSpend(null);
    setRows([]);
    setChargesError(false);
    if (!userId || !projectId) return;
    const offSpend = subscribeToProjectSpend(userId, projectId, setProjectSpend);
    const offCharges = subscribeToProjectCharges(
      userId,
      projectId,
      (next) => {
        setRows(next);
        setChargesError(false);
      },
      () => setChargesError(true),
    );
    return () => {
      offSpend();
      offCharges();
    };
  }, [userId, projectId]);

  const charges = useMemo(() => groupChargesByJob(rows), [rows]);

  return {
    loaded,
    remainingUsd: remainingUsd(credits),
    grantedUsd: typeof credits?.granted_usd === 'number' ? credits.granted_usd : null,
    projectSpentUsd: projectSpend?.used_usd ?? 0,
    charges,
    chargesError,
    isAdmin,
  };
}
