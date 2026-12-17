'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { variantAnchorDetails, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { isLinked, nextDrawAll, planDrawAll, type DrawAllPlan, type DrawAllView } from '../utils/drawAll';
import type { Rc3SheetRow } from '../utils/sheets';
import type { Rc3DrawIdentity, Rc3IdentityForDraw } from './useRc3Identity';
import { rowKey, type UseRc3Sheets } from './useRc3Sheets';

interface Batch {
  scope: string;
  /** Not started yet, in page order. */
  pending: string[];
  /** Started and not ended yet. */
  active: Set<string>;
  /** Started rows whose `draw` call has returned. A character or prop may still be drawing then (its job runs on). */
  returned: Set<string>;
  skipped: string[];
  stopping: boolean;
}

export interface UseDrawAll {
  /** What a press would draw, as far as the page knows now. */
  plan: DrawAllPlan<Rc3SheetRow>;
  /** The plan waiting for the PD's answer, or null. */
  asking: DrawAllPlan<Rc3SheetRow> | null;
  /** The links between characters are being checked before asking. */
  checking: boolean;
  running: boolean;
  /** Nothing more starts; the sheets already started finish. */
  finishing: boolean;
  /** The links could not be read, so nothing was started. */
  linksFailed: boolean;
  /** Keys of linked characters the last batch did not draw. */
  skipped: string[];
  ask: () => Promise<void>;
  cancel: () => void;
  confirm: () => void;
  stop: () => void;
}

/**
 * #1158: "Draw all remaining". A queue in the open page over the same `draw` each card's button calls. Call it after
 * `useRc3Identity` in the component, so that hook's re-read for a new picture has begun before a linked row starts.
 */
export function useDrawAll(args: {
  projectId: string | null;
  runId: string | null;
  sheets: Pick<UseRc3Sheets, 'rows' | 'states' | 'draw'>;
  /** Absent while identity assets are off: no character is linked. */
  identity: { list: Rc3IdentityList | null; forDraw: Rc3DrawIdentity } | null;
  reusable: (row: Rc3SheetRow) => boolean;
}): UseDrawAll {
  const { projectId, runId, sheets, identity, reusable } = args;
  const scope = `${projectId ?? ''}/${runId ?? ''}`;

  const [asking, setAsking] = useState<{ scope: string; plan: DrawAllPlan<Rc3SheetRow> } | null>(null);
  const [checking, setChecking] = useState(false);
  const [linksFailed, setLinksFailed] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [tick, setTick] = useState(0);
  const bump = useCallback(() => setTick((n) => n + 1), []);

  const batchRef = useRef<Batch | null>(null);
  // The last list confirmed or shown: a re-read on its way, or one that failed, must not forget who is linked.
  const listRef = useRef<{ scope: string; list: Rc3IdentityList } | null>(null);
  if (identity?.list) listRef.current = { scope, list: identity.list };
  const knownList = identity && listRef.current?.scope === scope ? listRef.current.list : null;

  const now = useRef({ scope, projectId, sheets, identity, reusable, knownList });
  now.current = { scope, projectId, sheets, identity, reusable, knownList };
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const viewOf = (list: Rc3IdentityList | null): DrawAllView<Rc3SheetRow> => ({
    rows: now.current.sheets.rows,
    list,
    drawing: (key) =>
      now.current.sheets.states[key]?.status === 'generating' || Boolean(batchRef.current?.active.has(key)),
  });

  // Another project or script version: its rows are not this batch's. What was started finishes on its own.
  useEffect(() => {
    if (batchRef.current && batchRef.current.scope !== scope) batchRef.current = null;
    setAsking(null);
    setSkipped([]);
    setLinksFailed(false);
  }, [scope]);

  const live = (batch: Batch) => mounted.current && batchRef.current === batch && now.current.scope === batch.scope;

  /** Draw one row. A linked character is drawn only with its base's picture, checked on the list its draw then uses. */
  const drawOne = async (batch: Batch, key: string, row: Rc3SheetRow): Promise<void> => {
    const { identity: source, projectId: pid } = now.current;
    if (row.kind !== 'character' || !source || !pid) {
      await now.current.sheets.draw(row);
      return;
    }
    const known = now.current.knownList;
    const checked = await source
      .forDraw(pid)
      .catch((): Rc3IdentityForDraw => ({ status: 'unchecked', previous: known }));
    // Stopped, or the page moved on, while the list was read: nothing has been sent, so nothing is.
    if (!live(batch) || batch.stopping) return;
    const list = checked.status === 'current' ? checked.list : known;
    if (isLinked(row, list) && (checked.status !== 'current' || !variantAnchorDetails(row.id, checked.list, {}))) {
      batch.skipped.push(key);
      return;
    }
    const latest = now.current.sheets.rows.find((r) => rowKey(r) === key) ?? row;
    await now.current.sheets.draw(latest, async () => checked);
  };

  // The queue moves on after every render that could change it: a picture landed, a draw failed, a call returned.
  useEffect(() => {
    const batch = batchRef.current;
    if (!batch) return;
    let changed = false;
    for (const key of batch.active) {
      if (batch.returned.has(key) && sheets.states[key]?.status !== 'generating') {
        batch.active.delete(key);
        changed = true;
      }
    }
    if (batch.stopping) batch.pending = [];
    const next = nextDrawAll(batch.pending, batch.active.size, viewOf(knownList));
    const gone = new Set([...next.start, ...next.skip, ...next.drop]);
    if (gone.size > 0) {
      batch.pending = batch.pending.filter((key) => !gone.has(key));
      batch.skipped.push(...next.skip);
      changed = true;
    }
    for (const key of next.start) {
      const row = sheets.rows.find((r) => rowKey(r) === key);
      if (!row) continue;
      batch.active.add(key);
      void drawOne(batch, key, row)
        // `draw` puts its own failures on the card; nothing thrown here may hold the queue.
        .catch((err) => console.warn('[rc3-sheets] draw all: a draw could not start', err))
        .finally(() => {
          batch.returned.add(key);
          if (mounted.current) bump();
        });
    }
    if (batch.pending.length === 0 && batch.active.size === 0) {
      batchRef.current = null;
      setSkipped(batch.skipped);
      changed = true;
    }
    if (changed) bump();
    // viewOf and drawOne read refs only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sheets.rows, sheets.states, knownList, tick, bump]);

  const ask = async () => {
    if (checking || batchRef.current || !projectId) return;
    setLinksFailed(false);
    setSkipped([]);
    let list: Rc3IdentityList | null = null;
    if (identity) {
      setChecking(true);
      const checked = await identity.forDraw(projectId).catch(() => null);
      if (!mounted.current) return;
      setChecking(false);
      if (now.current.scope !== scope) return;
      if (checked?.status !== 'current') {
        setLinksFailed(true);
        return;
      }
      list = checked.list;
      listRef.current = { scope, list };
    }
    const plan = planDrawAll(viewOf(list), now.current.reusable);
    if (plan.draw.length > 0) setAsking({ scope, plan });
  };

  const confirm = () => {
    if (!asking || asking.scope !== scope || batchRef.current) return;
    batchRef.current = {
      scope,
      pending: asking.plan.draw.map(rowKey),
      active: new Set(),
      returned: new Set(),
      skipped: [],
      stopping: false,
    };
    setAsking(null);
    bump();
  };

  const stop = () => {
    if (!batchRef.current) return;
    batchRef.current.stopping = true;
    bump();
  };

  const batch = batchRef.current?.scope === scope ? batchRef.current : null;
  return {
    plan: planDrawAll(viewOf(knownList), reusable),
    asking: asking?.scope === scope ? asking.plan : null,
    checking,
    running: batch !== null,
    finishing: batch !== null && (batch.stopping || batch.pending.length === 0),
    linksFailed,
    skipped,
    ask,
    cancel: () => setAsking(null),
    confirm,
    stop,
  };
}
