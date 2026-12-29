'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { PAID_CANCELLED_CODE } from '@/lib/paid/paidGuard';
import {
  PlacePlanError,
  approvePlace,
  changePlace,
  drawPlacePictures,
  makePlacePlan,
  readPlacePlan,
  type PlaceChange,
  type PlaceGroup,
  type PlacePlanView,
} from '../utils/placePlanApi';

/**
 * The project's place plan for the place cards (owner decision 2026-12-19). One reader for every card: call it once on the
 * page and pass it to each `PlacePlanCard`. Read only while `enabled` (the page switch, `placePlan`); while something is
 * being worked out or drawn it is read again every few seconds.
 */

export const PLACE_PLAN_POLL_MS = 4000;

/** A failed action, in a form the card words itself. */
export type PlaceFailure = 'alreadyRunning' | 'nothingOpen' | 'noStory' | 'noPlaces' | 'doesNotFit' | 'noName' | 'notDrawn' | 'countChanged' | 'notAllowed' | 'busy' | 'failed';

const FAILURES: Record<string, PlaceFailure> = {
  already_running: 'alreadyRunning',
  nothing_open: 'nothingOpen',
  no_story: 'noStory',
  no_places: 'noPlaces',
  does_not_fit: 'doesNotFit',
  no_name: 'noName',
  not_drawn: 'notDrawn',
  count_changed: 'countChanged',
  busy: 'busy',
};

/** Null: the person said no to the price, so nothing failed. */
export function placeFailureOf(error: unknown): PlaceFailure | null {
  if (!(error instanceof PlacePlanError)) return 'failed';
  if (error.code === PAID_CANCELLED_CODE) return null;
  if (error.code && FAILURES[error.code]) return FAILURES[error.code];
  return error.status === 401 || error.status === 403 ? 'notAllowed' : 'failed';
}

export interface UseRc3PlacePlan {
  view: PlacePlanView | null;
  /** The last action that failed, and at which place ('' for the plan itself). */
  failure: { place: string; why: PlaceFailure } | null;
  /** The place an action is being sent for ('' for the plan itself). */
  sending: string | null;
  working: boolean;
  drawing: boolean;
  make: (places?: string[]) => Promise<boolean>;
  change: (change: PlaceChange) => Promise<boolean>;
  draw: (place: string, rooms: string[], count: number) => Promise<boolean>;
  /** Free: yes to the place as its card shows it. */
  approve: (place: string) => Promise<boolean>;
}

/** `style`: the art style chosen for the project, in the words every other sheet is drawn with. */
export function useRc3PlacePlan(projectId: string | null, enabled: boolean, runId: string | null = null, style = '', imageModel?: string): UseRc3PlacePlan {
  const [read, setRead] = useState<{ key: string; view: PlacePlanView } | null>(null);
  const [failure, setFailure] = useState<UseRc3PlacePlan['failure']>(null);
  const [sending, setSending] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  const on = enabled && Boolean(projectId);
  const key = `${projectId}/${runId ?? ''}`;
  const live = useRef(key);
  useEffect(() => {
    live.current = on ? key : '';
  }, [on, key]);

  const view = on && read?.key === key ? read.view : null;
  const working = view?.plan?.status === 'running';
  const drawing = view?.pictures?.status === 'running';

  useEffect(() => {
    if (!on || !projectId) return;
    let current = true;
    readPlacePlan(projectId, runId)
      .then((next) => {
        // An answer that is no plan (a server without it) shows nothing.
        if (current && Array.isArray(next?.groups)) setRead({ key: `${projectId}/${runId ?? ''}`, view: next });
      })
      // The cards show what they had; the next poll or action reads again.
      .catch(() => undefined);
    return () => {
      current = false;
    };
    // ``imageModel``: the price on the card is that model's, so a change reads it again.
  }, [on, projectId, runId, again, imageModel]);

  useEffect(() => {
    if (!working && !drawing) return;
    const timer = setInterval(() => setAgain((n) => n + 1), PLACE_PLAN_POLL_MS);
    return () => clearInterval(timer);
  }, [working, drawing]);

  const act = useCallback(
    async (place: string, run: () => Promise<PlaceGroup | null>): Promise<boolean> => {
      const started = live.current;
      setSending(place);
      setFailure(null);
      try {
        const group = await run();
        if (live.current !== started) return false;
        if (group) {
          setRead((was) =>
            was?.key === started
              ? { key: started, view: { ...was.view, groups: was.view.groups.map((g) => (g.group.some((p) => group.group.includes(p)) ? group : g)) } }
              : was
          );
        } else setAgain((n) => n + 1);
        return true;
      } catch (error) {
        const why = placeFailureOf(error);
        if (live.current === started && why) setFailure({ place, why });
        // What is there may have changed meanwhile: the card shows it as it is now.
        if (live.current === started && (why === 'alreadyRunning' || why === 'countChanged' || why === 'notDrawn' || why === 'nothingOpen')) setAgain((n) => n + 1);
        return false;
      } finally {
        if (live.current === started) setSending(null);
      }
    },
    []
  );

  const planUsd = view?.planUsd ?? 0;
  const pictureUsd = view?.pictureUsd ?? 0;
  const make = useCallback(
    (places?: string[]) =>
      act('', async () => {
        if (projectId) await makePlacePlan(projectId, runId, planUsd, places);
        return null;
      }),
    [act, projectId, runId, planUsd]
  );
  const change = useCallback(
    (what: PlaceChange) => act(what.place, async () => (projectId ? changePlace(projectId, what) : null)),
    [act, projectId]
  );
  const approve = useCallback(
    (place: string) => act(place, async () => (projectId ? approvePlace(projectId, place) : null)),
    [act, projectId]
  );
  const draw = useCallback(
    (place: string, rooms: string[], count: number) =>
      act(place, async () => {
        if (projectId) await drawPlacePictures(projectId, place, rooms, count, Math.round(count * pictureUsd * 100) / 100, style);
        return null;
      }),
    [act, projectId, pictureUsd, style]
  );

  return { view, failure, sending, working, drawing, make, change, draw, approve };
}
