"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import { submitFailureText } from '@/lib/credits/refusal';
import type { Rc3FactGateTask } from '../../services/firestore/types';
import type { Rc3PromptSource } from '../components/PromptSources';

/** One shot of a storyboard as the server sees it now (backend `rc3_keyframe_start`). */
export interface Rc3ShotReadiness {
  shotId: string;
  order: number;
  state: 'ready' | 'held' | 'drawn' | 'drawing';
  /** The frame still says it is being drawn, for this job that is gone: nobody is drawing it. */
  lostJobId?: string;
  /** Why a held shot is held: fact tasks, or a rule about the shot itself (`code` and `message` only). */
  reasons: Array<Partial<Rc3FactGateTask> & { code: string; message: string }>;
  /** What the shot's next picture is made from. Absent: this server does not list it. */
  sources?: Rc3PromptSource[];
}

/** Which shots can be drawn now, and what drawing the ready ones costs. */
export interface Rc3KeyframeReadiness {
  storyboardDigest: string | null;
  shots: Rc3ShotReadiness[];
  counts: Record<Rc3ShotReadiness['state'], number>;
  estimateUsd: number;
  /** The most that automatic redraws of those pictures could add. */
  autoRedrawsUsd: number;
}

export type Rc3KeyframeStartOutcome =
  | { status: 'started'; failed: string[] }
  | { status: 'changed' }
  | { status: 'refused'; error: string };

interface UseRc3KeyframeStartOptions {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  /** False while there is nothing to draw (the storyboard is not ready, or is out of date): nothing is read. */
  enabled: boolean;
  /** Changes when the readiness may have (a frame was drawn, the text was edited); it is then read again. */
  refresh: string;
}

/**
 * The readiness of a storyboard's keyframes and the one action that starts them. Reading is free; nothing is drawn
 * until `start` is called with the shots on screen. The server checks them again and starts nothing when something
 * changed meanwhile, answering with the new readiness, which then replaces the one on screen.
 */
export function useRc3KeyframeStart({
  projectId,
  runId,
  directionId,
  storyboardId,
  enabled,
  refresh,
}: UseRc3KeyframeStartOptions) {
  const [readiness, setReadiness] = useState<Rc3KeyframeReadiness | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkFailed, setCheckFailed] = useState(false);
  const [starting, setStarting] = useState(false);
  // Only the latest read counts: an older answer that arrives late never replaces a newer one.
  const latestRef = useRef(0);
  const startingRef = useRef(false);

  const post = useCallback(
    (action: 'readiness' | 'start', body: Record<string, unknown> = {}) =>
      fetch(`/api/rc3-frame/orchestrator/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, runId, directionId, storyboardId, ...body }),
      }),
    [projectId, runId, directionId, storyboardId]
  );

  const check = useCallback(async () => {
    const mine = ++latestRef.current;
    setChecking(true);
    let found: Rc3KeyframeReadiness | null = null;
    try {
      const response = await post('readiness');
      if (response.ok) found = (await response.json()) as Rc3KeyframeReadiness;
    } catch (error) {
      console.error('Failed to read RC3 keyframe readiness:', error);
    }
    if (mine !== latestRef.current) return;
    // A check that failed shows no numbers: old ones could be confirmed by mistake.
    setReadiness(found);
    setCheckFailed(found === null);
    setChecking(false);
  }, [post]);

  useEffect(() => {
    if (enabled) {
      void check();
      return;
    }
    latestRef.current += 1;
    setReadiness(null);
    setCheckFailed(false);
    setChecking(false);
  }, [enabled, refresh, check]);

  const start = useCallback(async (): Promise<Rc3KeyframeStartOutcome | null> => {
    if (!readiness || startingRef.current) return null;
    const shotIds = readiness.shots.filter((shot) => shot.state === 'ready').map((shot) => shot.shotId);
    if (shotIds.length === 0) return null;
    startingRef.current = true;
    setStarting(true);
    try {
      const response = await post('start', { storyboardDigest: readiness.storyboardDigest, shotIds });
      const data = await response.json();
      if (response.ok) {
        await check();
        return { status: 'started', failed: Array.isArray(data.failed) ? (data.failed as string[]) : [] };
      }
      if (data?.code === 'readiness_changed' && data.readiness) {
        latestRef.current += 1; // a read still under way is older than this answer
        setReadiness(data.readiness as Rc3KeyframeReadiness);
        setChecking(false);
        return { status: 'changed' };
      }
      return { status: 'refused', error: submitFailureText(data, 'Failed to start the keyframes') };
    } catch (error) {
      return { status: 'refused', error: error instanceof Error ? error.message : 'Unknown error' };
    } finally {
      startingRef.current = false;
      setStarting(false);
    }
  }, [readiness, post, check]);

  return { readiness, checking, checkFailed, starting, check, start };
}
