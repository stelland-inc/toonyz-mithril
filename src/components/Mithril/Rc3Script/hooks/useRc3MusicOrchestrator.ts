"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import { subscribeToRc3MusicTracks } from '../../services/firestore/rc3Runs';
import type { Rc3MusicTrack, Rc3MusicTrackStatus } from '../../services/firestore/types';
import { submitFailureText } from '@/lib/credits/refusal';

const IN_FLIGHT: Rc3MusicTrackStatus[] = ['pending', 'running'];

const isInFlight = (track: Rc3MusicTrack) => IN_FLIGHT.includes(track.status);

/** One track to make: the timeline's current length in seconds (the backend rounds and clamps). */
export interface Rc3MusicSubmitInput {
  lengthSec: number;
  /** The timeline's clips in order: sent only while the music follows the story (`storyMusic`). */
  shots?: { shotId: string; sec: number }[];
}

interface SubmitJobResponse {
  success: boolean;
  jobId?: string;
  status?: string;
  createdAt?: string;
  error?: string;
}

interface UseRc3MusicOrchestratorOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  /** The plan whose timeline the tracks are made for; the track docs live under it. */
  planId: string | null;
  /** Called for every change of a track this tab is tracking, the finishing one included. */
  onTrackUpdate?: (track: Rc3MusicTrack) => void;
  enabled?: boolean;
}

/**
 * Tracks the music tracks of one RC3 video plan (#1044 D6, D8). The backend job writes a track doc
 * `.../videoPlans/{planId}/musicTracks/{jobId}`; this hook reads those through Firestore (never polls),
 * starts a track and cancels one.
 *
 * Same hook pattern as the other RC3 orchestrators: the first snapshot fires before the page has
 * anything to apply it to, so tracks that already finished are queued in `pendingCompletedUpdates`
 * (the consumer applies and clears them) and unfinished ones are re-tracked; a track finished
 * while the page was closed is therefore listed, never replayed as a fresh completion (it is not
 * picked a second time). All tracking resets when `projectId`, `runId`, `directionId`, `storyboardId` or
 * `planId` changes.
 */
export function useRc3MusicOrchestrator({
  projectId,
  runId,
  directionId,
  storyboardId,
  planId,
  onTrackUpdate,
  enabled = true,
}: UseRc3MusicOrchestratorOptions) {
  const onTrackUpdateRef = useRef(onTrackUpdate);
  const activeJobIdsRef = useRef<Set<string>>(new Set());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [tracks, setTracks] = useState<Rc3MusicTrack[]>([]);
  const [pendingCompletedUpdates, setPendingCompletedUpdates] = useState<Rc3MusicTrack[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingCompletedUpdates([]);
  }, []);

  useEffect(() => {
    onTrackUpdateRef.current = onTrackUpdate;
  }, [onTrackUpdate]);

  // Reset all tracking state when the scope changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdsRef.current = new Set();
    setTracks([]);
    setPendingCompletedUpdates([]);
  }, [projectId, runId, directionId, storyboardId, planId]);

  useEffect(() => {
    if (!enabled || !projectId || !runId || !directionId || !storyboardId || !planId) {
      return;
    }

    const unsubscribe = subscribeToRc3MusicTracks(
      projectId,
      runId,
      directionId,
      storyboardId,
      planId,
      (snapshot: Rc3MusicTrack[]) => {
        setTracks(snapshot);

        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          const queued: Rc3MusicTrack[] = [];
          snapshot.forEach((track) => {
            if (isInFlight(track)) {
              // Re-track a track that was running when the page was left
              activeJobIdsRef.current.add(track.id);
            } else if (!processedJobIdsRef.current.has(track.id)) {
              // Queue a finished track for deferred application
              processedJobIdsRef.current.add(track.id);
              queued.push(track);
            }
          });
          if (queued.length > 0) {
            setPendingCompletedUpdates((prev) => [...prev, ...queued]);
          }
          return;
        }

        snapshot.forEach((track) => {
          const terminal = !isInFlight(track);
          // A track started from another tab is adopted when first seen running.
          if (!activeJobIdsRef.current.has(track.id)) {
            if (terminal || processedJobIdsRef.current.has(track.id)) return;
            activeJobIdsRef.current.add(track.id);
          }
          if (terminal) {
            if (processedJobIdsRef.current.has(track.id)) return;
            processedJobIdsRef.current.add(track.id);
            activeJobIdsRef.current.delete(track.id);
          }
          onTrackUpdateRef.current?.(track);
        });
      }
    );

    return () => {
      unsubscribe();
    };
  }, [projectId, runId, directionId, storyboardId, planId, enabled]);

  /** Start a track for the timeline length. */
  const submitJob = useCallback(
    async (input: Rc3MusicSubmitInput): Promise<SubmitJobResponse> => {
      try {
        const response = await fetch('/api/rc3-music/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId, planId, ...input }),
        });

        const data = await response.json();

        if (!response.ok) {
          return { success: false, error: submitFailureText(data, 'Failed to submit RC3 music job') };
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
      const response = await fetch('/api/rc3-music/orchestrator/cancel', {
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

  return {
    tracks,
    /** A track of this plan is pending or being made (export waits for it, D8). */
    running: tracks.some(isInFlight),
    submitJob,
    cancelJob,
    pendingCompletedUpdates,
    clearPendingUpdates,
  };
}
