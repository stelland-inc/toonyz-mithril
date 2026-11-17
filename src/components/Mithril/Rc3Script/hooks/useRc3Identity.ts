'use client';

import { useCallback, useEffect, useState } from 'react';

import {
  cutRc3Crops,
  decideRc3Crops,
  fetchRc3Identity,
  saveRc3IdentityRecord,
  type Rc3IdentityList,
  type Rc3IdentityRecord,
} from '@/lib/rc3/rc3Identity';

export interface UseRc3Identity {
  list: Rc3IdentityList | null;
  /** The entity an action is running for, or null. */
  busy: string | null;
  error: { entityId: string; message: string } | null;
  cut: (entityId: string, force?: boolean) => Promise<void>;
  decide: (entityId: string, decision: 'approved' | 'rejected') => Promise<void>;
  saveRecord: (entityId: string, record: Rc3IdentityRecord) => Promise<void>;
}

/**
 * Audit P1.3: the project's identity assets, re-read after every action. Off (null list, no request)
 * unless the backend runs identity assets. `refreshKey` re-reads when sheets change.
 */
export function useRc3Identity(projectId: string | null, enabled: boolean, refreshKey = ''): UseRc3Identity {
  const [list, setList] = useState<Rc3IdentityList | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<UseRc3Identity['error']>(null);

  const load = useCallback(async () => {
    if (!projectId || !enabled) return;
    try {
      setList(await fetchRc3Identity(projectId));
    } catch {
      setList(null);
    }
  }, [projectId, enabled]);

  useEffect(() => {
    setList(null);
    void load();
  }, [load, refreshKey]);

  const act = useCallback(
    async (entityId: string, run: () => Promise<unknown>) => {
      setBusy(entityId);
      setError(null);
      try {
        await run();
        await load();
      } catch (err) {
        setError({ entityId, message: err instanceof Error ? err.message : 'Request failed' });
      } finally {
        setBusy(null);
      }
    },
    [load]
  );

  const cut = useCallback(
    (entityId: string, force = false) => act(entityId, () => cutRc3Crops(projectId as string, entityId, force)),
    [act, projectId]
  );
  const decide = useCallback(
    (entityId: string, decision: 'approved' | 'rejected') =>
      act(entityId, () => decideRc3Crops(projectId as string, entityId, decision)),
    [act, projectId]
  );
  const saveRecord = useCallback(
    (entityId: string, record: Rc3IdentityRecord) =>
      act(entityId, () => saveRc3IdentityRecord(projectId as string, entityId, record)),
    [act, projectId]
  );

  return { list, busy, error, cut, decide, saveRecord };
}
