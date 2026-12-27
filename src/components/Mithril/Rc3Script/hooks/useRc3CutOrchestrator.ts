"use client";

import { submitFailureText } from '@/lib/credits/refusal';
import { useCallback, useEffect, useRef, useState } from 'react';
import { subscribeToRc3Cuts } from '../../services/firestore/rc3Runs';
import type { Rc3Cut, Rc3CutStatus } from '../../services/firestore/types';

const IN_FLIGHT: Rc3CutStatus[] = ['pending', 'running'];

const isInFlight = (cut: Rc3Cut) => IN_FLIGHT.includes(cut.status);

/** One clip of the cut, in timeline order. The draw is named by its S3 key, never a URL. */
export interface Rc3CutSubmitClip {
  shotId: string;
  videoKey: string;
  trimIn?: number;
  trimOut?: number;
  playbackRate?: number;
  volume?: number;
  fadeIn?: number;
  fadeOut?: number;
  caption?: string;
  captionCues?: { startSec: number; endSec: number; text: string }[];
}

export interface Rc3CutSubmitInput {
  clips: Rc3CutSubmitClip[];
  captionsEnabled?: boolean;
  exportOptions?: { format?: string; aspect?: string; resolution?: number };
  /** The picked music track and the muted shots (#1044); absent = no music. */
  music?: { trackId: string; mutedShotIds: string[] };
  /** The server says this export makes no paid sound: read by the paid guard only, never sent on to the backend. */
  free?: boolean;
}

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseRc3CutOrchestratorOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  /** The plan whose clips are cut; the cut docs live under it. */
  planId: string | null;
  /** Called for every change of a cut this tab is tracking, the finishing one included. */
  onCutUpdate?: (cut: Rc3Cut) => void;
  enabled?: boolean;
}

/**
 * Tracks the exports of one RC3 video plan (#1017 D18). The backend job writes a cut doc
 * `.../videoPlans/{planId}/cuts/{jobId}`; this hook reads those through Firestore (never polls),
 * submits an export and cancels one.
 *
 * Same hook pattern as the other RC3 orchestrators: the first snapshot fires before the page has
 * anything to apply it to, so cuts that already finished are queued in `pendingCompletedUpdates`
 * (the consumer applies and clears them) and unfinished ones are re-tracked; a cut finished
 * while the page was closed is therefore listed, never replayed as a fresh completion (no second
 * download). All tracking resets when `projectId`, `runId`, `directionId`, `storyboardId` or
 * `planId` changes.
 */
export function useRc3CutOrchestrator({
  projectId,
  runId,
  directionId,
  storyboardId,
  planId,
  onCutUpdate,
  enabled = true,
}: UseRc3CutOrchestratorOptions) {
  const onCutUpdateRef = useRef(onCutUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [cuts, setCuts] = useState<Rc3Cut[]>([]);
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3Cut[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingCompletedUpdates([]);
  }, []);

  useEffect(() => {
    onCutUpdateRef.current = onCutUpdate;
  }, [onCutUpdate]);

  // Reset all tracking state when the scope changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdsRef.current = new Set();
    setCuts([]);
    setPendingCompletedUpdates([]);
  }, [projectId, runId, directionId, storyboardId, planId]);

  useEffect(() => {
    if (!enabled || !projectId || !runId || !directionId || !storyboardId || !planId) {
      return;
    }

    const unsubscribe = subscribeToRc3Cuts(
      projectId,
      runId,
      directionId,
      storyboardId,
      planId,
      (snapshot: Rc3Cut[]) => {
        setCuts(snapshot);

        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          const queued: Rc3Cut[] = [];
          snapshot.forEach((cut) => {
            if (isInFlight(cut)) {
              // Re-track an export that was running when the page was left
              activeJobIdsRef.current.add(cut.id);
            } else if (!processedJobIdsRef.current.has(cut.id)) {
              // Queue a finished export for deferred application
              processedJobIdsRef.current.add(cut.id);
              queued.push(cut);
            }
          });
          if (queued.length > 0) {
            setPendingCompletedUpdates((prev) => [...prev, ...queued]);
          }
          return;
        }

        snapshot.forEach((cut) => {
          const terminal = !isInFlight(cut);
          // An export started from another tab is adopted when first seen running.
          if (!activeJobIdsRef.current.has(cut.id)) {
            if (terminal || processedJobIdsRef.current.has(cut.id)) return;
            activeJobIdsRef.current.add(cut.id);
          }
          if (terminal) {
            if (processedJobIdsRef.current.has(cut.id)) return;
            processedJobIdsRef.current.add(cut.id);
            activeJobIdsRef.current.delete(cut.id);
          }
          onCutUpdateRef.current?.(cut);
        });
      }
    );

    return () => {
      unsubscribe();
    };
  }, [projectId, runId, directionId, storyboardId, planId, enabled]);

  /** Start an export of the given clips (timeline order). */
  const submitJob = useCallback(
    async (input: Rc3CutSubmitInput): Promise<SubmitJobResponse> => {
      try {
        const response = await fetch('/api/rc3-cut/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId, planId, ...input }),
        });

        const data = await response.json();

        if (!response.ok) {
          // CC-3 (Phase A review M-3): the Step 3 refusal in the page's words; any other error as before.
          return { success: false, error: submitFailureText(data, 'Failed to submit RC3 cut job') };
        }

        activeJobIdsRef.current.add(data.jobId);
        return { success: true, jobId: data.jobId, status: data.status, createdAt: data.createdAt };
      } catch (error) {
        return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
      }
    },
    [projectId, runId, directionId, storyboardId, planId]
  );

  const cancelJob = useCallback(async (jobId: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/rc3-cut/orchestrator/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || 'Failed to cancel job' };
      }

      return { success: true };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, []);

  /** Audit P0.4: make a cut the export check blocked the project's final video, with a reason. */
  const acceptCut = useCallback(
    async (jobId: string, reason: string): Promise<{ success: boolean; error?: string }> => {
      try {
        const response = await fetch('/api/rc3-cut/orchestrator/accept', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ jobId, reason }),
        });
        const data = await response.json();
        if (!response.ok) return { success: false, error: data.error || 'Failed to accept the cut' };
        return { success: true };
      } catch (error) {
        return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
      }
    },
    []
  );

  /** Part 4: have a finished cut watched by a first viewer (paid; the confirmation asks first). `code`: why it was refused. */
  const askFirstViewer = useCallback(async (jobId: string, durationSec: number | null): Promise<{ success: boolean; error?: string; code?: string }> => {
    try {
      const response = await fetch('/api/rc3-cut/orchestrator/first-viewer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        // The length is for the price in the confirmation only: the server measures the film itself.
        body: JSON.stringify({ jobId, durationSec }),
      });
      const data = await response.json();
      if (response.ok) return { success: true };
      return { success: false, error: submitFailureText(data, 'Failed to start the first viewer'), code: data.code };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : 'Unknown error' };
    }
  }, []);

  return {
    cuts,
    /** An export of this plan is pending or rendering (a second one stays disabled, D18). */
    running: cuts.some(isInFlight),
    submitJob,
    cancelJob,
    acceptCut,
    askFirstViewer,
    pendingCompletedUpdates,
    clearPendingUpdates,
  };
}
