import {
  collection,
  doc,
  limit,
  onSnapshot,
  orderBy,
  query,
  where,
  type Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { CreditTransaction, ProjectSpend, UserCredits } from './types';

/**
 * Live account balance reads (#1053 S13, S14). The backend writes every doc here; the client
 * only listens, so there is no polling.
 *
 * Composite indexes (created in the Firebase console):
 * - `credit_transactions (user_id ASC, project_id ASC, created_at DESC)`
 * - `credit_transactions (user_id ASC, created_at DESC)`
 */

/** Rows shown in the project panel (S14). */
export const PROJECT_CHARGE_LIMIT = 50;
/** Rows shown on the credits page. */
export const USER_CHARGE_LIMIT = 100;

/** `user_credits/{uid}`; `null` when the doc does not exist yet (no spend, no grant). */
export function subscribeToUserCredits(
  userId: string,
  onData: (credits: UserCredits | null) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  return onSnapshot(
    doc(db, 'user_credits', userId),
    (snap) => onData(snap.exists() ? (snap.data() as UserCredits) : null),
    (error) => onError?.(error),
  );
}

/** `user_credits/{uid}/projects/{projectId}` (S5); `null` when missing (counts as 0). */
export function subscribeToProjectSpend(
  userId: string,
  projectId: string,
  onData: (spend: ProjectSpend | null) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  return onSnapshot(
    doc(db, 'user_credits', userId, 'projects', projectId),
    (snap) => onData(snap.exists() ? (snap.data() as ProjectSpend) : null),
    (error) => onError?.(error),
  );
}

/** This project's newest ledger rows, newest first (S14). Needs the project composite index. */
export function subscribeToProjectCharges(
  userId: string,
  projectId: string,
  onData: (rows: CreditTransaction[]) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  const q = query(
    collection(db, 'credit_transactions'),
    where('user_id', '==', userId),
    where('project_id', '==', projectId),
    orderBy('created_at', 'desc'),
    limit(PROJECT_CHARGE_LIMIT),
  );
  return onSnapshot(
    q,
    (snap) => onData(snap.docs.map((d) => d.data() as CreditTransaction)),
    (error) => onError?.(error),
  );
}

/**
 * Every account's `user_credits` doc keyed by user id, live (admin Users tab, #1053 S11). Reads
 * the whole collection, so use it only on the admin page.
 */
export function subscribeToAllBalances(
  onData: (byUser: Record<string, UserCredits>) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  return onSnapshot(
    collection(db, 'user_credits'),
    (snap) => {
      const byUser: Record<string, UserCredits> = {};
      snap.docs.forEach((d) => {
        byUser[d.id] = d.data() as UserCredits;
      });
      onData(byUser);
    },
    (error) => onError?.(error),
  );
}

/** The user's newest ledger rows across projects (S15). Needs the user composite index. */
export function subscribeToUserCharges(
  userId: string,
  onData: (rows: CreditTransaction[]) => void,
  onError?: (error: Error) => void,
): Unsubscribe {
  const q = query(
    collection(db, 'credit_transactions'),
    where('user_id', '==', userId),
    orderBy('created_at', 'desc'),
    limit(USER_CHARGE_LIMIT),
  );
  return onSnapshot(
    q,
    (snap) => onData(snap.docs.map((d) => d.data() as CreditTransaction)),
    (error) => onError?.(error),
  );
}
