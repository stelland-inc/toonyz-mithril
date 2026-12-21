'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { askPaidTogether, revokePaidTogether } from '@/lib/paid/paidGuard';
import { variantAnchorDetails, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { Rc3SeriesSheetOffer, Rc3SeriesSheetReference } from '@/lib/rc3/rc3SeriesAssets';
import { isLinked, nextDrawAll, planDrawAll, type DrawAllPlan, type DrawAllView, type SeriesKind } from '../utils/drawAll';
import type { Rc3SheetRow } from '../utils/sheets';
import type { Rc3DrawIdentity, Rc3IdentityForDraw } from './useRc3Identity';
import { rc3SheetPaidRequest } from '../utils/sheetJobs';
import { rowKey, type Rc3DrawOptions, type UseRc3Sheets } from './useRc3Sheets';

/** What the batch takes from the series, as the page has it (spec D8, D9). */
export interface DrawAllSeries {
  /** Whether the series gives the entry its own sheet (reuse), a face reference, or nothing. */
  kindOf: (row: Rc3SheetRow) => SeriesKind;
  offerFor: (row: Rc3SheetRow) => Rc3SeriesSheetOffer | null;
  referenceFor: (row: Rc3SheetRow) => Rc3SeriesSheetReference | null;
  /** The card's Use: false when refused (its error stays on the card). */
  apply: (offer: Rc3SeriesSheetOffer) => Promise<boolean>;
}

interface Batch {
  scope: string;
  /** 'reusing': the series sheets are being applied, nothing is drawn yet (spec D8). */
  phase: 'reusing' | 'drawing';
  /** Face references of the entries to draw with one, by key (spec D9). */
  references: Map<string, Rc3SeriesSheetReference>;
  /** The paid draws the PD said yes to at once; what is left unused is withdrawn when the batch ends. */
  paid: { url: string; body: Record<string, unknown> }[];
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
  sheets: Pick<UseRc3Sheets, 'rows' | 'states' | 'draw' | 'refresh'>;
  /** Absent while identity assets are off: no character is linked. */
  identity: { list: Rc3IdentityList | null; forDraw: Rc3DrawIdentity } | null;
  series: DrawAllSeries;
}): UseDrawAll {
  const { projectId, runId, sheets, identity, series } = args;
  const scope = `${projectId ?? ''}/${runId ?? ''}`;

  const [asking, setAsking] = useState<{ scope: string; plan: DrawAllPlan<Rc3SheetRow> } | null>(null);
  const [checking, setChecking] = useState(false);
  const [linksFailed, setLinksFailed] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [tick, setTick] = useState(0);
  const bump = useCallback(() => setTick((n) => n + 1), []);

  const batchRef = useRef<Batch | null>(null);
  /** The paid dialog of a confirmed batch is open: a second confirm or ask waits for it. */
  const confirming = useRef(false);
  // The last list confirmed or shown: a re-read on its way, or one that failed, must not forget who is linked.
  const listRef = useRef<{ scope: string; list: Rc3IdentityList } | null>(null);
  if (identity?.list) listRef.current = { scope, list: identity.list };
  const knownList = identity && listRef.current?.scope === scope ? listRef.current.list : null;

  const now = useRef({ scope, projectId, sheets, identity, series, knownList });
  now.current = { scope, projectId, sheets, identity, series, knownList };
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
    if (batchRef.current && batchRef.current.scope !== scope) {
      withdrawUnstarted(batchRef.current);
      batchRef.current = null;
    }
    setAsking(null);
    setSkipped([]);
    setLinksFailed(false);
  }, [scope]);

  /** Withdraw the yes of the draws not started; a started one still needs its own until its request goes. */
  function withdrawUnstarted(batch: Batch) {
    const started = new Set([...batch.active, ...batch.returned]);
    const pid = batch.scope.split('/')[0];
    const unstarted = now.current.sheets.rows.filter((row) => batch.pending.includes(rowKey(row)) && !started.has(rowKey(row)));
    revokePaidTogether(pid ? unstarted.map((row) => rc3SheetPaidRequest(pid, row)) : []);
  }

  useEffect(
    () => () => {
      if (batchRef.current) withdrawUnstarted(batchRef.current);
    },
    // Unmount only; it reads refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const live = (batch: Batch) => mounted.current && batchRef.current === batch && now.current.scope === batch.scope;

  /** Draw one row. A linked character is drawn only with its base's picture, checked on the list its draw then uses. */
  const drawOne = async (batch: Batch, key: string, row: Rc3SheetRow): Promise<void> => {
    const { identity: source, projectId: pid } = now.current;
    const reference = batch.references.get(key);
    const options: Rc3DrawOptions = reference
      ? { seriesAnchor: { entityId: row.id, name: row.label, imageUrl: reference.imageRef } }
      : {};
    if (row.kind !== 'character' || !source || !pid) {
      await now.current.sheets.draw(row, undefined, options);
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
    await now.current.sheets.draw(latest, async () => checked, options);
  };

  // The queue moves on after every render that could change it: a picture landed, a draw failed, a call returned.
  useEffect(() => {
    const batch = batchRef.current;
    // Nothing is drawn, nor counted done, before the reuses have landed and the rows are read again (spec D8).
    if (!batch || batch.phase === 'reusing') return;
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
      // Every draw is over: a yes none of them used (stopped, skipped, a refused reuse) never covers a later press.
      revokePaidTogether(batch.paid);
      batchRef.current = null;
      setSkipped(batch.skipped);
      changed = true;
    }
    if (changed) bump();
    // viewOf and drawOne read refs only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sheets.rows, sheets.states, knownList, tick, bump]);

  const ask = async () => {
    if (checking || batchRef.current || confirming.current || !projectId) return;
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
    const plan = planDrawAll(viewOf(list), now.current.series.kindOf);
    if (plan.reuse.length + plan.reference.length + plan.draw.length > 0) setAsking({ scope, plan });
  };

  /** Apply the series' own sheets one at a time, read the rows again once, then let the queue start. */
  const reuseAll = async (batch: Batch, offers: Rc3SeriesSheetOffer[]) => {
    for (const offer of offers) {
      if (!live(batch) || batch.stopping) break;
      // A refusal stays on the card; the entry is not drawn instead (spec D10).
      await now.current.series.apply(offer).catch(() => false);
    }
    try {
      await now.current.sheets.refresh();
    } catch {
      // The rows are read again by their own subscription; the draws go on from what the page has.
    }
    if (!mounted.current) return;
    batch.phase = 'drawing';
    bump();
  };

  /**
   * #1182: one paid dialog for the whole batch, after its own confirmation, naming every paid draw and their total; each
   * draw then goes without asking again. A no starts nothing: no reuse is applied and nothing is drawn.
   */
  const confirm = () => {
    void start();
  };

  const start = async () => {
    if (!asking || asking.scope !== scope || batchRef.current || confirming.current) return;
    const { plan } = asking;
    confirming.current = true;
    setAsking(null);
    try {
      const pid = now.current.projectId;
      const paid = pid ? [...plan.reference, ...plan.draw].map((row) => rc3SheetPaidRequest(pid, row)) : [];
      if (paid.length > 0 && !(await askPaidTogether(paid))) return;
      if (!mounted.current || now.current.scope !== scope || batchRef.current) {
        revokePaidTogether(paid);
        return;
      }
      begin(plan, paid);
    } finally {
      confirming.current = false;
    }
  };

  const begin = (plan: DrawAllPlan<Rc3SheetRow>, paid: Batch['paid']) => {
    const { series: given } = now.current;
    // Taken now: the page's assets are re-read while the reuses land, and the server checks each offer again anyway.
    const offers = plan.reuse.flatMap((row) => given.offerFor(row) ?? []);
    const references = new Map<string, Rc3SeriesSheetReference>();
    for (const row of plan.reference) {
      const reference = given.referenceFor(row);
      if (reference) references.set(rowKey(row), reference);
    }
    const toDraw = new Set([...plan.reference, ...plan.draw].map(rowKey));
    const batch: Batch = {
      scope,
      phase: offers.length > 0 ? 'reusing' : 'drawing',
      references,
      paid,
      pending: now.current.sheets.rows.map(rowKey).filter((key) => toDraw.has(key)),
      active: new Set(),
      returned: new Set(),
      skipped: [],
      stopping: false,
    };
    batchRef.current = batch;
    if (offers.length > 0) void reuseAll(batch, offers);
    bump();
  };

  const stop = () => {
    if (!batchRef.current) return;
    batchRef.current.stopping = true;
    bump();
  };

  const batch = batchRef.current?.scope === scope ? batchRef.current : null;
  return {
    plan: planDrawAll(viewOf(knownList), series.kindOf),
    asking: asking?.scope === scope ? asking.plan : null,
    checking,
    running: batch !== null,
    finishing: batch !== null && batch.phase === 'drawing' && (batch.stopping || batch.pending.length === 0),
    linksFailed,
    skipped,
    ask,
    cancel: () => setAsking(null),
    confirm,
    stop,
  };
}
