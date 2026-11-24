'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { Rc3BibleVersion, Rc3BibleViewRead, Rc3BibleWall } from '@/lib/rc3/rc3Bible';
import {
  add,
  applySuggestions,
  changes,
  fromVersion,
  move,
  moveToSlot,
  overwrites,
  problems,
  remove,
  staleObjects,
  update,
  type EditorObject,
  type LayoutProblem,
  type WallSlot,
} from '../utils/roomLayout';

/**
 * RC4 E2-4: the wall-order editor's state for one room. No markup, no fetch.
 *
 * It starts from the room's current layout version. When that version changes underneath it (the owner reloaded the
 * room after a conflict), unsaved edits are **kept** and the editor remembers the version they were made on, so the
 * owner can review them against the new one and save again explicitly (E2-4 Q9, safeguard 3). With nothing edited it
 * simply starts again from the new version.
 *
 * RC4 E2-4.1 (F2, option A+): saving sends the whole layout, so after such a rebase the editor works out exactly what
 * the save would undo or replace in the latest version (`overwrites`) and which edited objects that version no longer
 * has (`stale`, a problem that blocks the save). Both are measured against the **latest version loaded** (`base`).
 * The `reference` they are classified by is the version the edits were last saved against: it moves forward to the
 * version of the owner's latest save attempt when the next version arrives, never staying on the version of the first
 * conflict, and never moving without a save attempt (an unseen change stays listed). `reset` starts again from the
 * latest version on purpose; nothing is ever merged, re-sent or discarded on its own.
 */
export function useLayoutEditor(base: Rc3BibleVersion | null) {
  const [objects, setObjects] = useState<EditorObject[]>(() => fromVersion(base));
  const [reference, setReference] = useState<Rc3BibleVersion | null>(base);
  const baseObjects = useMemo(() => fromVersion(base), [base]);
  const edits = useMemo(() => changes(baseObjects, objects), [baseObjects, objects]);
  const dirty = edits.length > 0; // against the current base: after a rebase, what saving would change now

  const lastVersion = useRef<number | null>(base?.version ?? null);
  const objectsRef = useRef(objects);
  objectsRef.current = objects;
  const referenceRef = useRef(reference);
  referenceRef.current = reference;
  // The version the editor was opened (or started again) on: its names still label a removed object (F1).
  const original = useRef<Rc3BibleVersion | null>(base);
  // The version of the owner's last save attempt; it becomes the reference when the next version arrives.
  const sentOn = useRef<Rc3BibleVersion | null>(null);

  useEffect(() => {
    const version = base?.version ?? null;
    if (version === lastVersion.current) return;
    const edited = changes(fromVersion(referenceRef.current), objectsRef.current).length > 0;
    if (edited) {
      if (sentOn.current) setReference(sentOn.current);
    } else {
      setObjects(fromVersion(base));
      setReference(base);
      original.current = base;
    }
    sentOn.current = null;
    lastVersion.current = version;
  }, [base]);

  const reset = useCallback(() => {
    setObjects(fromVersion(base));
    setReference(base);
    original.current = base;
    sentOn.current = null;
  }, [base]);

  /** The owner sends this layout now (called by the form on every save attempt, after any confirmation). */
  const markSent = useCallback(() => {
    sentOn.current = base;
  }, [base]);

  /** RC4 E2-4b: take a view read's suggestions into the edit (nothing is saved until the owner saves). */
  const applyRead = useCallback((read: Rc3BibleViewRead) => setObjects((o) => applySuggestions(o, read)), []);

  const rebased = reference != null && base != null && reference.version !== base.version;
  const stale = useMemo(() => (rebased ? staleObjects(base, objects) : []), [rebased, base, objects]);
  const overwritten = useMemo(() => (rebased ? overwrites(reference, base, objects) : []), [rebased, reference, base, objects]);
  // F1: names from the original layout, the reference, the latest version and the edit (later ones win); an empty
  // name is skipped, so the preview falls back to the object id.
  const names = useMemo(() => {
    const out: Record<string, string> = {};
    for (const list of [fromVersion(original.current), fromVersion(reference), baseObjects, objects]) {
      for (const o of list) if (o.name) out[o.key] = o.name;
    }
    return out;
  }, [reference, baseObjects, objects]);
  const found: LayoutProblem[] = [...problems(objects), ...(stale.length > 0 ? (['stale'] as const) : [])];

  return {
    objects,
    edits,
    dirty,
    problems: found,
    names,
    /** The version the edits are based on, while it is not the latest version loaded; otherwise null. */
    rebasedFrom: rebased ? (reference?.version ?? null) : null,
    /** The latest version loaded: what a save replaces. */
    latestVersion: base?.version ?? null,
    overwrites: overwritten,
    stale,
    reset,
    markSent,
    applyRead,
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
