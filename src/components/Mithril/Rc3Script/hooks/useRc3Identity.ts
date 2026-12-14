'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import {
  RECORD_BUSY_CODE,
  RECORD_CHANGED_CODE,
  RECORD_LOOP,
  RECORD_UNKNOWN_BASE,
  cutRc3Crops,
  decideRc3Crops,
  fetchRc3Identity,
  saveRc3IdentityRecord,
  type Rc3IdentityList,
  type Rc3IdentityRecord,
} from '@/lib/rc3/rc3Identity';

/**
 * Step 3 M0 (S3-005, fix pass 6): where the identity list stands. 'loading': no list read yet for this project;
 * 'ready': `list` is the latest read; 'reloading': `list` is the last read and a new read is on its way; 'stale': the
 * last re-read failed and `list` is the earlier read; 'failed': the first read failed and there is no list. A list
 * with no records is a read list ('ready'), never null.
 */
export type Rc3IdentityListState = 'loading' | 'ready' | 'reloading' | 'stale' | 'failed';

/** A record save the server refused in a way the panel words itself (see `UseRc3Identity.error`). */
export type Refusal = 'loop' | 'unknown_base' | 'changed' | 'busy';

/**
 * S3-005 final pass: the identity list a Draw goes by. 'current': the list as just confirmed by a successful read;
 * `shown` says the page already showed exactly this list, confirmed, when Draw was pressed (so the card said
 * everything beforehand). 'unchecked': no confirmed list could be had (the read failed, or the page moved to another
 * project meanwhile); `previous` is the last list the page showed for this project, never to be sent from.
 */
export type Rc3IdentityForDraw =
  | { status: 'current'; list: Rc3IdentityList; shown: boolean }
  | { status: 'unchecked'; previous: Rc3IdentityList | null };

/** What a Draw calls to get the identity list it goes by (see `UseRc3Identity.forDraw`). */
export type Rc3DrawIdentity = (projectId: string) => Promise<Rc3IdentityForDraw>;

export interface UseRc3Identity {
  list: Rc3IdentityList | null;
  /**
   * Fix pass 6: where the list stands. Fix pass 7: the identity panel reads it to say when the list shown could not be
   * read again ('stale'), and offers to read it again.
   */
  listState: Rc3IdentityListState;
  /** Fix pass 7: the project whose list `list` is; null while there is no list. */
  listProject: string | null;
  /**
   * Fix pass 7: the last save on this list that the server confirmed (its card and the stored version), until the next
   * successful read; cleared with the list.
   */
  lastSaved: { entityId: string; version: number } | null;
  /**
   * The entities an action is running for, one entry per card. Fix pass 8 (N2): each card has its own mark, cleared
   * only by the action that set it, so one card's action finishing never clears another card's, and a card cannot
   * start a second action while its first is still running.
   */
  busy: readonly string[];
  /**
   * The last failed action. `refusal` names a record save the server refused: a new link that would make a loop, a
   * new base with no drawn sheet, a form older than the stored record, or a save that kept colliding with others of
   * the project ('busy'); the panel words those itself.
   */
  error: { entityId: string; message: string; refusal?: Refusal } | null;
  cut: (entityId: string, force?: boolean) => Promise<void>;
  decide: (entityId: string, decision: 'approved' | 'rejected') => Promise<void>;
  /**
   * Save one record. `baseVersion` is the stored version the form started from (0: none): the server writes nothing
   * if the record was saved again since. Resolves true when the server stored it, whether or not the read after it
   * succeeded (see `listState`); false when the save failed or was refused, or was not sent because an action of this
   * card was still running (fix pass 8). Fix pass 9 (F8-2): `onSent` is called synchronously, before the request goes
   * out, only when the hook accepts this save as the card's one running action; never for a save it does not send.
   * F9-1: `onRefused` is called synchronously when the server refuses this save in a way the panel words itself (409
   * 'changed': the record was saved again since; 'loop'; 'unknown_base'; 'busy'), before the read the hook makes after the
   * refusal, and only while the save still belongs to the list shown.
   */
  saveRecord: (
    entityId: string,
    record: Rc3IdentityRecord,
    baseVersion?: number,
    onSent?: () => void,
    onRefused?: (refusal: Refusal) => void
  ) => Promise<boolean>;
  /** Fix pass 7: read the list again now (the PD's "Read again"); nothing while identity assets are off. */
  reload: () => Promise<void>;
  /**
   * S3-005 final pass: the list a Draw of `projectId` goes by, so it never sends an identity reference the page is
   * about to replace. It first waits for every read and action of this list still running (an action reads the list
   * again when it ends), joining them rather than asking again. A confirmed list is returned as it is; a list whose
   * last read failed (or none yet) is read once more, the same read the card shows. If that fails too, or the page
   * moved to another project meanwhile, it returns 'unchecked'.
   */
  forDraw: Rc3DrawIdentity;
}

/** The list with one card's record replaced by the record the server stored. */
function withStored(list: Rc3IdentityList, entityId: string, stored: Rc3IdentityRecord): Rc3IdentityList {
  return {
    ...list,
    records: { ...list.records, [entityId]: stored },
    rows: list.rows.map((row) => (row.entityId === entityId ? { ...row, record: stored } : row)),
  };
}

/**
 * Audit P1.3: the project's identity assets, re-read after every action. Off (null list, no request)
 * unless the backend runs identity assets. `refreshKey` re-reads when sheets change (in the background since fix
 * pass 6: the last list stays until the new one arrives; see `Rc3IdentityListState`).
 */
export function useRc3Identity(
  projectId: string | null,
  enabled: boolean,
  refreshKey = '',
  /** CC-12 (the server's age switch): the run whose approved records name each variant's base; null: none asked. */
  runId: string | null = null
): UseRc3Identity {
  const [list, setList] = useState<Rc3IdentityList | null>(null);
  const [listState, setListStateValue] = useState<Rc3IdentityListState>('loading');
  // S3-005 final pass: the state as last set, for `forDraw`, which reads it after awaiting (not from a render).
  const stateNow = useRef<Rc3IdentityListState>('loading');
  const setListState = useCallback((next: Rc3IdentityListState) => {
    stateNow.current = next;
    setListStateValue(next);
  }, []);
  // S3-005 final pass: the read on its way (the latest one asked for), and the actions of this list still running
  // (each reads the list again when it ends), so a Draw joins them instead of going by a list about to change.
  const reading = useRef<Promise<void> | null>(null);
  const actions = useRef(new Set<Promise<void>>());
  // A page that is gone (another project opened in place remounts it) makes no new read for a waiting Draw.
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [listProject, setListProject] = useState<string | null>(null);
  const [lastSaved, setLastSaved] = useState<UseRc3Identity['lastSaved']>(null);
  const [busy, setBusy] = useState<readonly string[]>([]);
  const [error, setError] = useState<UseRc3Identity['error']>(null);
  // Fix pass 8 (N2): the request that holds each card's busy mark. A new map for every lifetime of the list (below), so
  // a request of an earlier project, or from before identity assets were turned off, never holds or clears a mark.
  const running = useRef(new Map<string, number>());
  const requests = useRef(0);

  // Fix pass 6: the list belongs to one project. A re-read of the same project (a sheet was drawn, a save landed)
  // keeps the last list on screen until it answers, and a failed read keeps it too: neither is ever shown as an empty
  // or missing list, which the panel would take for "nothing saved". Only another project (or identity assets turned
  // off) clears it. `asked` numbers the reads, so only the latest one asked for is applied.
  // Fix pass 7: `generation` numbers the list's lifetimes. It moves on whenever the project or identity assets change
  // (also off and back on to the same project), so a save or read started under an earlier one can tell it no longer
  // belongs to the list shown.
  const scope = projectId && enabled ? projectId : null;
  const shown = useRef<{ scope: string | null; generation: number; list: Rc3IdentityList | null }>({
    scope,
    generation: 0,
    list: null,
  });
  const asked = useRef(0);

  const load = useCallback((): Promise<void> => {
    if (!projectId || !enabled) return Promise.resolve();
    const mine = ++asked.current;
    const hasList = () => shown.current.scope === projectId && shown.current.list !== null;
    setListState(hasList() ? 'reloading' : 'loading');
    const read = (async () => {
      try {
        const next = await fetchRc3Identity(projectId, runId);
        if (mine !== asked.current) return;
        shown.current = { ...shown.current, scope: projectId, list: next };
        setList(next);
        setListProject(projectId);
        setListState('ready');
        setLastSaved(null);
      } catch {
        if (mine !== asked.current) return;
        setListState(hasList() ? 'stale' : 'failed');
      }
    })();
    reading.current = read;
    void read.finally(() => {
      if (reading.current === read) reading.current = null;
    });
    return read;
  }, [projectId, enabled, runId, setListState]);

  // Fix pass 7: an action that finishes later reads the list through the load of the project and identity-assets state
  // current THEN, never the one it captured when it started (that one may be another project's, or run while off).
  const currentLoad = useRef(load);
  useEffect(() => {
    currentLoad.current = load;
  }, [load]);

  useEffect(() => {
    if (shown.current.scope !== scope) {
      asked.current += 1;
      shown.current = { scope, generation: shown.current.generation + 1, list: null };
      setList(null);
      setListProject(null);
      setListState('loading');
      setLastSaved(null);
      // An action of the earlier list must not show as running, or as failed, on this one; nor hold a Draw of this one.
      running.current = new Map();
      actions.current = new Set();
      setBusy([]);
      setError(null);
    }
    void load();
  }, [load, refreshKey, scope, setListState]);

  const act = useCallback(
    async (
      entityId: string,
      run: (current: () => boolean) => Promise<unknown>,
      onSent?: () => void,
      onRefused?: (refusal: Refusal) => void
    ): Promise<boolean> => {
      // Fix pass 7: everything this action shows (the stored record, its error, the re-read) belongs to the list it
      // started on; if the project or identity assets changed meanwhile, its outcome is returned to its caller only.
      const generation = shown.current.generation;
      const current = () => shown.current.generation === generation;
      // Fix pass 8 (N2): one action per card at a time. A second one for a card whose action is still running is not
      // sent (the card's buttons are disabled meanwhile; this also holds if one gets through). Other cards are free.
      if (running.current.has(entityId)) return false;
      const request = ++requests.current;
      running.current.set(entityId, request);
      setBusy((ids) => (ids.includes(entityId) ? ids : [...ids, entityId]));
      setError(null);
      // S3-005 final pass: a Draw pressed while this action runs waits for it and the read after it (`forDraw`).
      const pending = actions.current;
      let end!: () => void;
      const ongoing = new Promise<void>((resolve) => (end = resolve));
      pending.add(ongoing);
      try {
        // Fix pass 9 (F8-2): the caller learns, in the same synchronous step that claimed the card, that this action is
        // the one sent; a refused action above never gets here.
        onSent?.();
        await run(current);
        if (current()) await currentLoad.current();
        return true;
      } catch (err) {
        if (!current()) return false;
        const message = err instanceof Error ? err.message : 'Request failed';
        const code = (err as { code?: string } | null)?.code;
        const refusal: Refusal | undefined =
          code === RECORD_CHANGED_CODE
            ? 'changed'
            : code === RECORD_BUSY_CODE
              ? 'busy'
              : message.includes(RECORD_LOOP)
                ? 'loop'
                : message.includes(RECORD_UNKNOWN_BASE)
                  ? 'unknown_base'
                  : undefined;
        setError({ entityId, message, ...(refusal ? { refusal } : {}) });
        // F9-1: the caller learns how the server refused it before the read below, whatever that read's fate.
        if (refusal) {
          try {
            onRefused?.(refusal);
          } catch {
            // The caller's own callback: the refusal is already recorded above, and the read below still runs.
          }
        }
        // A refused record means this page was out of date, or (busy) that others saved meanwhile: read the records as
        // saved now. The panel keeps the PD's form through a re-read (fix pass 5); only a successful save or the PD's
        // own choice replaces it.
        if (refusal) await currentLoad.current();
        return false;
      } finally {
        // Fix pass 8 (N2, N6): only the request that set this card's mark clears it: never another card's mark, never
        // a later request's for the same card, never a mark of a later lifetime (its map is another one).
        if (running.current.get(entityId) === request) {
          running.current.delete(entityId);
          setBusy((ids) => ids.filter((id) => id !== entityId));
        }
        pending.delete(ongoing);
        end();
      }
    },
    []
  );

  const cut = useCallback(
    async (entityId: string, force = false) => {
      await act(entityId, () => cutRc3Crops(projectId as string, entityId, force));
    },
    [act, projectId]
  );
  const decide = useCallback(
    async (entityId: string, decision: 'approved' | 'rejected') => {
      await act(entityId, () => decideRc3Crops(projectId as string, entityId, decision));
    },
    [act, projectId]
  );
  // Step 3 M0 (S3-005, fix pass 5): the server checks the link and the form's version against the records as stored,
  // in the same transaction as the write; the page sends the save as it is (no read first, which could neither
  // close the race nor keep the form).
  // Fix pass 7: the server's reply to a save is the record it stored (cleaned values, new version). It is shown at once,
  // before the list is read again, so a save the server stored is never shown as unsaved, even when that read fails.
  const saveRecord = useCallback(
    (
      entityId: string,
      record: Rc3IdentityRecord,
      baseVersion?: number,
      onSent?: () => void,
      onRefused?: (refusal: Refusal) => void
    ) =>
      act(
        entityId,
        async (current) => {
          const reply = await saveRc3IdentityRecord(projectId as string, entityId, record, baseVersion);
          const stored = reply?.record;
          if (current() && shown.current.list && stored && typeof stored.version === 'number') {
            const next = withStored(shown.current.list, entityId, stored);
            shown.current = { ...shown.current, list: next };
            setList(next);
            setLastSaved({ entityId, version: stored.version });
          }
        },
        onSent,
        onRefused
      ),
    [act, projectId]
  );

  const reload = useCallback(() => currentLoad.current(), []);

  const forDraw = useCallback<Rc3DrawIdentity>(async (drawProject) => {
    const start = shown.current;
    const startState = stateNow.current;
    // Everything below belongs to the list of `drawProject` the page showed at the press; if the page moved to another
    // project (or turned identity assets off), this Draw is never given that other list, nor an old one.
    const mine = () => shown.current.generation === start.generation && shown.current.scope === drawProject;
    const unchecked = (): Rc3IdentityForDraw => ({ status: 'unchecked', previous: mine() ? shown.current.list : null });
    if (!mine()) return unchecked();
    // Join what is running: each action reads the list again when it ends, and a read may start another (a sheet
    // drawn meanwhile). Bounded, so a page that keeps re-reading cannot hold a Draw forever. False: still running after
    // that, or the page moved on.
    const join = async (): Promise<boolean> => {
      for (let round = 0; round < 8; round += 1) {
        const running = [...actions.current, ...(reading.current ? [reading.current] : [])];
        if (running.length === 0) break;
        await Promise.allSettled(running);
        if (!mine()) return false;
      }
      return actions.current.size === 0 && !reading.current;
    };
    if (!(await join())) return unchecked();
    // A list whose last read failed, or no list yet: read it once more (the card shows this read too); never from a page
    // that is gone. A list confirmed before then is still this Draw's own project's, and is used.
    if (stateNow.current !== 'ready') {
      if (!mounted.current) return unchecked();
      await currentLoad.current();
      if (!mine()) return unchecked();
      // S3-005 review R-3: a newer read (or action) of the page that overtook this one brings the list instead: join it.
      if (!(await join())) return unchecked();
    }
    const current = shown.current.list;
    if (stateNow.current !== 'ready' || !current) return unchecked();
    return { status: 'current', list: current, shown: startState === 'ready' && start.list === current };
  }, []);

  return { list, listState, listProject, lastSaved, busy, error, cut, decide, saveRecord, reload, forDraw };
}
