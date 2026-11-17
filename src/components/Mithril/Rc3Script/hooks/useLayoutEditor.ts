'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { Rc3BibleVersion, Rc3BibleWall } from '@/lib/rc3/rc3Bible';
import {
  add,
  changes,
  fromVersion,
  move,
  moveToSlot,
  problems,
  remove,
  update,
  type EditorObject,
  type WallSlot,
} from '../utils/roomLayout';

/**
 * RC4 E2-4: the wall-order editor's state for one room. No markup, no fetch.
 *
 * It starts from the room's current layout version. When that version changes underneath it (the owner reloaded the
 * room after a conflict), unsaved edits are **kept** and the editor remembers the version they were made on, so the
 * owner can review them against the new one and save again explicitly (E2-4 Q9, safeguard 3). With nothing edited it
 * simply starts again from the new version.
 */
export function useLayoutEditor(base: Rc3BibleVersion | null) {
  const [objects, setObjects] = useState<EditorObject[]>(() => fromVersion(base));
  const [rebasedFrom, setRebasedFrom] = useState<number | null>(null);
  const baseObjects = useMemo(() => fromVersion(base), [base]);
  const edits = useMemo(() => changes(baseObjects, objects), [baseObjects, objects]);
  const dirty = edits.length > 0; // against the current base: after a rebase, what saving would change now

  const lastVersion = useRef<number | null>(base?.version ?? null);
  const objectsRef = useRef(objects);
  objectsRef.current = objects;
  const startedFrom = useRef<Rc3BibleVersion | null>(base);

  useEffect(() => {
    const version = base?.version ?? null;
    if (version === lastVersion.current) return;
    const editedSinceStart = changes(fromVersion(startedFrom.current), objectsRef.current).length > 0;
    if (editedSinceStart) {
      setRebasedFrom(lastVersion.current);
    } else {
      setObjects(fromVersion(base));
      setRebasedFrom(null);
      startedFrom.current = base;
    }
    lastVersion.current = version;
  }, [base]);

  const reset = useCallback(() => {
    setObjects(fromVersion(base));
    setRebasedFrom(null);
    startedFrom.current = base;
  }, [base]);

  return {
    objects,
    edits,
    dirty,
    problems: problems(objects),
    rebasedFrom,
    reset,
    moveUp: (key: string) => setObjects((o) => move(o, key, -1)),
    moveDown: (key: string) => setObjects((o) => move(o, key, 1)),
    moveTo: (key: string, slot: WallSlot) => setObjects((o) => moveToSlot(o, key, slot)),
    setEssential: (key: string, value: boolean) => setObjects((o) => update(o, key, { continuityEssential: value })),
    setPermanence: (key: string, value: string) => setObjects((o) => update(o, key, { permanence: value })),
    remove: (key: string) => setObjects((o) => remove(o, key)),
    add: (input: { name: string; category: string; description?: string; slot: Rc3BibleWall | 'none' }) =>
      setObjects((o) => add(o, input)),
  };
}

export type LayoutEditor = ReturnType<typeof useLayoutEditor>;
