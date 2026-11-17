'use client';

import { useCallback, useEffect, useState } from 'react';

import { fetchProjectRooms, isReviewUnavailable, type Rc3BibleProjectRoom } from '@/lib/rc3/rc3Bible';

/**
 * RC4 E2-3 (E2-3 Q5): the rooms a project's sheets are bound to, read once per project and shared by every background
 * row of the Sheets step. A decision invalidates it, and every row re-reads.
 *
 * `unavailable` is only the documented answer of the E2-2 gate, 404 `not_found` (the review is off here): the panel
 * then shows nothing. Any other failure is `error`, and is shown.
 */

export type ProjectRoomsStatus = 'loading' | 'ready' | 'unavailable' | 'error';

export interface ProjectRoomsState {
  status: ProjectRoomsStatus;
  rooms: Rc3BibleProjectRoom[];
  error: string | null;
  reload: () => void;
}

type Settled = { status: 'ready'; rooms: Rc3BibleProjectRoom[] } | { status: 'unavailable' } | { status: 'error'; error: string };

const cache = new Map<string, Promise<Settled>>();
const listeners = new Set<() => void>();

function load(projectId: string): Promise<Settled> {
  let pending = cache.get(projectId);
  if (!pending) {
    pending = fetchProjectRooms(projectId).then(
      (data): Settled => ({ status: 'ready', rooms: data.rooms ?? [] }),
      (error): Settled =>
        isReviewUnavailable(error)
          ? { status: 'unavailable' }
          : { status: 'error', error: error instanceof Error ? error.message : 'Request failed' }
    );
    cache.set(projectId, pending);
  }
  return pending;
}

/** Forget a project's rooms (after a decision, or on Retry) and let every row read them again. */
export function invalidateProjectRooms(projectId?: string) {
  if (projectId) cache.delete(projectId);
  else cache.clear();
  listeners.forEach((listener) => listener());
}

export function useProjectRooms(projectId: string | null): ProjectRoomsState {
  const [generation, setGeneration] = useState(0);
  const [state, setState] = useState<Omit<ProjectRoomsState, 'reload'>>({ status: 'loading', rooms: [], error: null });

  useEffect(() => {
    const listener = () => setGeneration((n) => n + 1);
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  useEffect(() => {
    if (!projectId) return;
    let live = true;
    void load(projectId).then((settled) => {
      if (!live) return;
      if (settled.status === 'ready') setState({ status: 'ready', rooms: settled.rooms, error: null });
      else if (settled.status === 'unavailable') setState({ status: 'unavailable', rooms: [], error: null });
      else setState({ status: 'error', rooms: [], error: settled.error });
    });
    return () => {
      live = false;
    };
  }, [projectId, generation]);

  const reload = useCallback(() => {
    if (projectId) invalidateProjectRooms(projectId);
  }, [projectId]);

  return { ...state, reload };
}
