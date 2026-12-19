'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { askPaidTogether } from '@/lib/paid/paidGuard';
import { newerApprovedVersion } from '../utils/step3Downstream';
import type { CardsProgress } from '../components/CharacterCardsBar';
import { cardsByScriptId, drawOrder, openFields, type CharacterCard } from '../utils/step3Cards';
import type { Step3RecordList } from '../utils/step3RecordsApi';
import type { Rc3SheetRow } from '../utils/sheets';
import type { UseRc3Step3Records } from './useRc3Step3Records';
import type { Rc3DrawIdentity } from './useRc3Identity';
import { rowKey, type UseRc3Sheets } from './useRc3Sheets';

/** No picture yet, or the picture of another version of this person (drawn before the haircut this episode uses). */
export function needsDrawing(row: Pick<Rc3SheetRow, 'imageRef' | 'currentDraw'>, card: CharacterCard | undefined): boolean {
  if (!row.imageRef) return true;
  const drawnAs = row.currentDraw?.fromRecord?.source?.stateKey;
  return Boolean(card && drawnAs && drawnAs !== card.view.state.stateKey);
}

/**
 * Whether the picture there shows someone else than the approved card says: it was drawn before there was an approved
 * card, or this card was changed and approved again since (`corrected`). Offered to be drawn again, never done alone.
 */
export function drawnBeforeCard(
  row: Pick<Rc3SheetRow, 'imageRef' | 'currentDraw'>,
  card: CharacterCard | undefined,
  corrected: boolean
): boolean {
  if (!row.imageRef || !card?.done) return false;
  const from = row.currentDraw?.fromRecord;
  if (!from?.source) return !from || from.fallback === 'not_approved' || from.fallback === 'no_record';
  return corrected && newerApprovedVersion([card.person.record], from.source) !== null;
}

const sameCard = (a: CharacterCard, b: CharacterCard | undefined) =>
  a.person.record.recordKey === b?.person.record.recordKey && a.view.state.stateKey === b.view.state.stateKey;

/**
 * Owner decisions 2026-12-19: the characters' way through step 3. The cards are made when the step is first opened (free),
 * an earlier episode's cards are brought in, the story is read into them after one yes to its cost, and once the last
 * card is approved everyone without a picture is drawn after one yes to the whole cost. A project that has its cards
 * already starts none of this by itself: the bar above the cards offers it.
 */
export function useCharacterFlow({
  projectId,
  enabled,
  records,
  rows,
  sheets,
  fromCards = false,
  forDraw,
  onApproved,
}: {
  projectId: string | null;
  enabled: boolean;
  records: UseRc3Step3Records;
  /** The characters of the script shown. */
  rows: Rc3SheetRow[];
  sheets: Pick<UseRc3Sheets, 'draw' | 'states' | 'createEntries' | 'creating' | 'loading'>;
  /** Whether a picture is drawn from its card here (the server's switch). */
  fromCards?: boolean;
  forDraw?: Rc3DrawIdentity;
  /** What else an approval saves, by script ID, before anyone is drawn (a face the script hides). */
  onApproved?: (ids: string[]) => Promise<unknown>;
}) {
  const { list, busy, offers } = records;
  const cards = useMemo(() => cardsByScriptId(enabled ? list : null), [enabled, list]);
  const here = useMemo(
    () => [...new Map(rows.map((row) => cards.get(row.id)).filter((c): c is CharacterCard => Boolean(c)).map((c) => [`${c.person.record.recordKey}/${c.view.state.stateKey}`, c])).values()],
    [rows, cards]
  );
  const open = here.filter((card) => openFields(card.view).length > 0);
  const approvable = here.filter((card) => !card.done && openFields(card.view).length === 0);
  const [corrected, setCorrected] = useState<ReadonlySet<string>>(new Set());
  const missing = rows.filter((row) => cards.get(row.id)?.done && needsDrawing(row, cards.get(row.id)));
  const older = rows.filter(
    (row) => fromCards && !missing.includes(row) && drawnBeforeCard(row, cards.get(row.id), corrected.has(row.id))
  );
  const undrawn = [...missing, ...older];
  const progress: CardsProgress = {
    total: here.length,
    done: here.filter((card) => card.done).length,
    open: open.length,
    guessable: open.filter((card) => (list?.fill?.guesses?.[card.person.record.recordKey]?.[card.view.state.stateKey] ?? []).length > 0).length,
    approvable: approvable.length,
    undrawn: missing.length,
    older: older.length,
  };

  // --- the first cards, what earlier episodes know of them, and the story read into them ---------------------------------
  const first = useRef<'no' | 'made' | 'carried' | 'read'>('no');
  const startable = enabled && list !== null && list.records.length === 0 && list.available.start;
  const tried = useRef(false);
  useEffect(() => {
    if (!startable || tried.current) return;
    tried.current = true;
    void records.start().then((ok) => {
      if (ok) first.current = 'made';
    });
    // Only a project that has no cards yet starts this, once; `records` is a new object on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startable]);
  useEffect(() => {
    if (busy !== null || !list || list.records.length === 0 || !list.available.change) return;
    if (first.current === 'made' && offers !== null) {
      first.current = 'carried';
      if (offers.length > 0) void records.carry();
    } else if (first.current === 'carried' && here.length > 0) {
      first.current = 'read';
      if (!list.fill && open.length > 0) void records.fill({ guess: false });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, list, offers, here.length, open.length]);

  // --- everyone drawn after the last card ----------------------------------------------------------------------------------
  // Each wish to draw everyone is a new number, and is taken once, before anything is asked or paid: two renders of the
  // same wish can never ask or draw twice.
  const [wish, setWish] = useState(0);
  const taken = useRef(0);
  const [queue, setQueue] = useState<string[][]>([]);
  const asking = useRef(false);
  const slotted = useRef(false);
  const started = useRef(new Set<string>());
  useEffect(() => {
    if (taken.current === wish || asking.current || sheets.creating || sheets.loading) return;
    asking.current = true;
    void (async () => {
      try {
        if (undrawn.length === 0) {
          taken.current = wish;
          return;
        }
        // A character with no sheet slot yet gets one first; the rows then come back with it.
        if (!slotted.current && undrawn.some((row) => !row.docId)) {
          slotted.current = true;
          return await sheets.createEntries();
        }
        slotted.current = false;
        taken.current = wish;
        const ready = undrawn.filter((row) => row.docId);
        const yes = await askPaidTogether(
          ready.map((row) => ({ url: '/api/prop-design/orchestrator/submit', body: { projectId, propId: row.docId, category: 'character' } }))
        );
        if (!yes) return;
        started.current.clear();
        setQueue(drawOrder(ready, (row) => cards.get(row.id)).map((group) => group.map(rowKey)));
      } finally {
        asking.current = false;
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wish, rows, sheets.creating, sheets.loading]);

  // One person's versions one after the other, so the younger is drawn once the older one is there.
  const statusOf = (key: string) => {
    const row = rows.find((r) => rowKey(r) === key);
    if (!row) return 'over';
    const status = sheets.states[key]?.status;
    return started.current.has(key) && status !== 'generating' && status !== undefined ? 'over' : 'waiting';
  };
  const left = queue.map((group) => group.filter((key) => statusOf(key) !== 'over')).filter((group) => group.length > 0);
  useEffect(() => {
    for (const [key] of left) {
      if (started.current.has(key)) continue;
      const row = rows.find((r) => rowKey(r) === key);
      if (!row) continue;
      started.current.add(key);
      void sheets.draw(row, forDraw);
    }
    if (queue.length > 0 && left.length === 0) setQueue([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queue, rows, sheets.states]);

  // --- approving -----------------------------------------------------------------------------------------------------------
  const [approving, setApproving] = useState(false);
  const approved = useCallback(
    async (after: Step3RecordList, approvedNow: CharacterCard[]) => {
      const now = cardsByScriptId(after);
      const ids = rows.filter((row) => approvedNow.some((card) => sameCard(card, now.get(row.id)))).map((row) => row.id);
      const changed = new Set([...corrected, ...ids]);
      setCorrected(changed);
      if (onApproved) await onApproved(ids);
      const mine = rows.map((row) => ({ row, card: now.get(row.id) })).filter((x) => x.card);
      const due = (row: Rc3SheetRow, card?: CharacterCard) =>
        needsDrawing(row, card) || (fromCards && drawnBeforeCard(row, card, changed.has(row.id)));
      if (mine.length > 0 && mine.every((x) => x.card?.done) && mine.some((x) => due(x.row, x.card))) setWish((n) => n + 1);
    },
    [rows, corrected, fromCards, onApproved]
  );
  const approveAll = async () => {
    setApproving(true);
    try {
      let after: Step3RecordList | null = null;
      for (const card of approvable) {
        after = await records.approveCard(card.person.record.recordKey, card.view.state.stateKey);
        if (!after) return;
      }
      if (after) await approved(after, approvable);
    } finally {
      setApproving(false);
    }
  };

  return {
    cards,
    progress,
    approving,
    approved,
    approveAll: () => void approveAll(),
    drawAll: () => setWish((n) => n + 1),
    drawing: left.reduce((n, group) => n + group.length, 0),
    /** Nobody is drawn before their card is done; the picture of the version in use can always be redrawn. */
    locked: (row: Rc3SheetRow) =>
      enabled && Boolean(list?.available.change) && cards.has(row.id) && !cards.get(row.id)?.done && needsDrawing(row, cards.get(row.id)),
  };
}
