'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import type { TranslationKey } from '@/lib/i18n';
import {
  fetchRoomRecord,
  fetchRoomRecords,
  isRoomRecordsOff,
  postAcceptWall,
  postAnswerCount,
  postPackDecision,
  postPackImport,
  postPackSet,
  postPackStart,
  postPackConfirm,
  postNewSpace,
  postImportRoom,
  postRoomDecision,
  RoomRecordsError,
  type RoomPage,
  type RoomRecordList,
  type RoomPackKind,
  type RoomPackSetEntry,
  type RoomWallId,
} from '@/lib/rc4/roomRecords';

/**
 * S3-302: the room page's data. The project's room records and the rooms an import can start from, one record as the
 * page shows it, and the page's writes. Every write is followed by a fresh reading of the record (and of the list); a
 * `STALE` refusal (the room changed since the page read it) reads it again too, so the owner decides on what is there.
 *
 * `off` is only the server's answer that room records are off here (404 `room_records_off`): the page then shows
 * nothing. Any other failure is shown.
 */

export type RoomRecordsStatus = 'loading' | 'ready' | 'off' | 'forbidden' | 'error';
export type RoomRecordLoad = 'idle' | 'loading' | 'ready' | 'error' | 'gone';
export type RoomAction =
  | 'import'
  | `wall:${RoomWallId}`
  | `count:${string}`
  | `pack:${string}`
  | 'pack-import'
  | 'pack-start'
  | `pack-confirm:${string}`
  | `pack-set:${string}`
  | 'approve'
  | 'discard';
export interface RoomNotice {
  tone: 'error' | 'info';
  key: TranslationKey;
}

/** The plain sentence for a refusal or a failure. */
export function roomErrorKey(error: unknown): TranslationKey {
  if (!(error instanceof RoomRecordsError)) return 'rc4_room_err_other';
  if (error.network) return 'rc4_room_err_network';
  switch (error.code) {
    case 'STALE':
      return 'rc4_room_err_stale';
    case 'forbidden':
      return 'rc4_room_err_forbidden';
    case 'NOT_APPROVER':
      return 'rc4_room_err_not_approver';
    case 'NOTHING_TO_ACCEPT':
      return 'rc4_room_accept_nothing';
    case 'NOTHING_PENDING':
      return 'rc4_room_no_pending';
    case 'NOT_APPROVABLE':
      return 'rc4_room_err_not_approvable';
    case 'not_available_yet':
      return 'rc4_room_not_available';
    case 'SESSION_REF':
      return 'rc4_room_err_session_ref';
    case 'KEEP':
    case 'QUESTION':
    case 'WALL':
      return 'rc4_room_err_invalid';
    case 'no_record':
    case 'NO_RECORD':
      return 'rc4_room_err_no_record';
    case 'UNMAPPED':
      return 'rc4_pack_err_unmapped';
    case 'NO_WORLD':
      return 'rc4_pack_err_no_world';
    case 'NOTHING_TO_IMPORT':
      return 'rc4_pack_err_nothing';
    case 'PICTURE_URL':
      return 'rc4_pack_err_picture';
    case 'PACK_TWICE':
      return 'rc4_pack_err_twice';
    case 'NO_PACK':
      return 'rc4_pack_err_no_pack';
    default:
      return 'rc4_room_err_other';
  }
}

const rereads = (error: unknown) =>
  error instanceof RoomRecordsError && ['STALE', 'NOTHING_PENDING', 'NOTHING_TO_ACCEPT', 'no_record', 'NO_RECORD'].includes(error.code ?? '');

export function useRoomRecords(projectId: string) {
  const [status, setStatus] = useState<RoomRecordsStatus>('loading');
  const [list, setList] = useState<RoomRecordList | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [load, setLoad] = useState<RoomRecordLoad>('idle');
  const [page, setPage] = useState<RoomPage | null>(null);
  const [busy, setBusy] = useState<RoomAction | null>(null);
  const [notice, setNotice] = useState<RoomNotice | null>(null);
  const selectedRef = useRef<string | null>(null);
  const choose = useCallback((roomKey: string | null) => {
    selectedRef.current = roomKey;
    setSelected(roomKey);
  }, []);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const readList = useCallback(async () => {
    try {
      const data = await fetchRoomRecords(projectId);
      if (!live.current) return;
      setList({ records: data.records ?? [], rooms: data.rooms ?? [] });
      setStatus('ready');
      const first = data.records?.[0]?.roomKey ?? null;
      if (selectedRef.current === null && first) choose(first);
    } catch (error) {
      if (!live.current) return;
      // A project these records are not for: nothing to show, and nothing the producer could do about it.
      setStatus(isRoomRecordsOff(error) ? 'off' : roomErrorKey(error) === 'rc4_room_err_forbidden' ? 'forbidden' : 'error');
    }
  }, [projectId, choose]);

  /** Read the selected record; `quiet` keeps the page shown while it is read again. */
  const readRecord = useCallback(
    async (roomKey: string, quiet: boolean) => {
      if (!quiet) setLoad('loading');
      try {
        const data = await fetchRoomRecord(projectId, roomKey);
        if (!live.current || selectedRef.current !== roomKey) return;
        setPage(data);
        setLoad('ready');
      } catch (error) {
        if (!live.current || selectedRef.current !== roomKey) return;
        if (isRoomRecordsOff(error)) setStatus('off');
        else if (error instanceof RoomRecordsError && error.status === 404) {
          setPage(null);
          setLoad('gone');
        } else if (!quiet) setLoad('error');
        else setNotice({ tone: 'error', key: roomErrorKey(error) });
      }
    },
    [projectId]
  );

  useEffect(() => {
    setStatus('loading');
    setList(null);
    choose(null);
    setPage(null);
    setLoad('idle');
    void readList();
  }, [readList, choose]);

  useEffect(() => {
    if (!selected) return;
    setPage(null);
    setNotice(null);
    void readRecord(selected, false);
  }, [selected, readRecord]);

  const refresh = useCallback(async () => {
    const key = selectedRef.current;
    await Promise.all([readList(), key ? readRecord(key, true) : Promise.resolve()]);
  }, [readList, readRecord]);

  const run = useCallback(
    async (name: RoomAction, write: () => Promise<unknown>): Promise<boolean> => {
      setBusy(name);
      setNotice(null);
      try {
        await write();
        if (!live.current) return true;
        await refresh();
        setNotice({ tone: 'info', key: 'rc4_room_saved' });
        return true;
      } catch (error) {
        if (!live.current) return false;
        if (isRoomRecordsOff(error)) {
          setStatus('off');
          return false;
        }
        setNotice({ tone: 'error', key: roomErrorKey(error) });
        if (rereads(error)) await refresh();
        return false;
      } finally {
        if (live.current) setBusy(null);
      }
    },
    [refresh]
  );

  const base = () => (page ? { projectId, roomKey: page.roomKey, decisions: page.decisions } : null);

  return {
    status,
    list,
    selected,
    select: choose,
    load,
    page,
    busy,
    notice,
    reloadList: () => {
      setStatus('loading');
      void readList();
    },
    reloadRecord: () => {
      if (selected) void readRecord(selected, false);
    },
    importRoom: async (envId: string, roomId: string) => {
      let roomKey: string | null = null;
      const done = await run('import', async () => {
        roomKey = (await postImportRoom({ projectId, envId, roomId })).roomKey ?? null;
      });
      if (done && roomKey) choose(roomKey);
      return done;
    },
    acceptWall: (wall: RoomWallId) => {
      const where = base();
      return where ? run(`wall:${wall}`, () => postAcceptWall({ ...where, wall })) : Promise.resolve(false);
    },
    answerCount: (questionId: string, keep: string[]) => {
      const where = base();
      return where
        ? run(`count:${questionId}`, () => postAnswerCount({ ...where, questionId, keep }))
        : Promise.resolve(false);
    },
    /** Slice 2: accept or remove one place pack entry, or accept every suggestion of the pack. */
    decidePack: (action: 'accept' | 'remove' | 'accept_all', kind?: RoomPackKind, entryId?: string) => {
      const where = base();
      return where
        ? run(`pack:${action}:${kind ?? ''}:${entryId ?? ''}`, () => postPackDecision({ ...where, action, kind, entryId }))
        : Promise.resolve(false);
    },
    /**
     * Review H5: bring a measured room in as suggestions. `create` names the connected spaces that get a new record
     * first (world room ID -> its name); `linked` the ones that have one.
     */
    importPack: (placeKey: string, worldRoomId: string, linked: Record<string, string>, create: Record<string, string>) => {
      const where = base();
      if (!where) return Promise.resolve(false);
      return run('pack-import', async () => {
        const keys: Record<string, string> = { ...linked };
        for (const [worldRoomId_, name] of Object.entries(create)) {
          keys[worldRoomId_] = (await postNewSpace({ projectId, name })).roomKey;
        }
        await postPackImport({ ...where, placeKey, worldRoomId, linked: keys });
      });
    },
    /** World builder (W7): confirm a stale picture against the layout as it is now. */
    confirmView: (viewId: string) => {
      const where = base();
      return where ? run(`pack-confirm:${viewId}`, () => postPackConfirm({ ...where, viewId })) : Promise.resolve(false);
    },
    /** Re-review R-1: start the place pack by hand (its own layout, or a connected place's). */
    startPack: (joinRoomKey?: string) => {
      const where = base();
      return where ? run('pack-start', () => postPackStart({ ...where, joinRoomKey })) : Promise.resolve(false);
    },
    /** Review H5: the owner sets one place pack entry as their own design. */
    setPack: (kind: RoomPackKind, value: Record<string, unknown>, also?: RoomPackSetEntry[]) => {
      const where = base();
      return where ? run(`pack-set:${kind}`, () => postPackSet({ ...where, kind, value, also })) : Promise.resolve(false);
    },
    decide: (action: 'approve' | 'discard', reason: string) => {
      const where = base();
      if (!where || page?.pending == null) return Promise.resolve(false);
      const version = page.pending;
      return run(action, () => postRoomDecision(action, { ...where, version, reason }));
    },
  };
}

export type RoomRecordsState = ReturnType<typeof useRoomRecords>;
