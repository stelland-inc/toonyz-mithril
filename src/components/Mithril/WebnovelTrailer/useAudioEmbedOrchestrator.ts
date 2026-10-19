"use client";

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  subscribeToProjectJobs,
  type JobQueueDocument,
  type JobStatus,
} from '../services/firestore/jobQueue';

/**
 * Auto-embed of ElevenLabs dialogue audio into a WebnovelTrailer clip's video
 * (#801). Unlike `useAudioExport` (one active job for the whole project), this
 * hook tracks N concurrent jobs — one per clip/variant that just finished
 * rendering — keyed by `${sceneIndex}_${clipIndex}_${variant}`.
 */

export type EmbedVariant = 'A' | 'B' | 'C' | 'D';

export interface AudioEmbedUpdate {
  key: string;
  jobId: string;
  sceneIndex: number;
  clipIndex: number;
  variant: EmbedVariant;
  status: JobStatus;
  /** The silent video the job muxed onto — identifies the clip across parts, which sceneIndex/clipIndex cannot. */
  videoS3FileName: string | null;
  muxedS3FileName: string | null;
  resultAudioS3Key: string | null;
  dialogueHash: string | null;
  cacheHit: boolean;
  error: string | null;
}

export interface SubmitEmbedJobInput {
  sceneIndex: number;
  clipIndex: number;
  variant: EmbedVariant;
  videoS3FileName?: string | null;
  dialogue: string;
  voiceId: string;
  dialogueHash: string;
  cachedAudioS3Key: string | null;
  /** #800: TTS-only warm-up, fired alongside video generation — no video, no mux. */
  prewarmOnly?: boolean;
}

export interface UseAudioEmbedOrchestrator {
  /** Resolves to the job id, or null when a prewarm was skipped as a duplicate. */
  submitEmbedJob: (input: SubmitEmbedJobInput) => Promise<string | null>;
  pendingUpdates: AudioEmbedUpdate[];
  clearPendingUpdates: () => void;
}

function isTerminalStatus(status: JobStatus): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}

function buildKey(sceneIndex: number, clipIndex: number, variant: EmbedVariant): string {
  return `${sceneIndex}_${clipIndex}_${variant}`;
}

function mapJobToUpdate(job: JobQueueDocument, key: string): AudioEmbedUpdate {
  return {
    key,
    jobId: job.id,
    sceneIndex: job.audio_embed_scene_index ?? job.scene_index ?? 0,
    clipIndex: job.audio_embed_clip_index ?? job.clip_index ?? 0,
    variant: (job.audio_embed_variant ?? 'A') as EmbedVariant,
    status: job.status,
    videoS3FileName: job.audio_embed_video_s3_file_name ?? null,
    muxedS3FileName: job.audio_embed_muxed_s3_file_name ?? null,
    resultAudioS3Key: job.audio_embed_result_audio_s3_key ?? null,
    dialogueHash: job.audio_embed_dialogue_hash ?? null,
    cacheHit: job.audio_embed_cache_hit ?? false,
    error: job.error_message ?? (job.status === 'cancelled' ? 'Embed cancelled' : null),
  };
}

export function useAudioEmbedOrchestrator(
  projectId: string | null
): UseAudioEmbedOrchestrator {
  // Maps jobId -> key ("${sceneIndex}_${clipIndex}_${variant}"), replacing the
  // single-active-job ref every other orchestrator hook uses.
  const activeJobKeysRef = useRef<Map<string, string>>(new Map());
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  // Dialogue hashes already prewarmed this session. Variants A-D of a clip
  // share dialogue and voice, so they hash identically and only the first needs
  // a TTS job — the other three would synthesize the same line and bill it
  // again. The backend holds the authoritative Redis claim; this just keeps the
  // redundant jobs from being created at all.
  const prewarmedHashesRef = useRef<Set<string>>(new Set());
  const [pendingUpdates, setPendingUpdates] = useState<AudioEmbedUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingUpdates([]);
  }, []);

  // Reset all orchestrator state when the project changes.
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobKeysRef.current = new Map();
    prewarmedHashesRef.current = new Set();
    setPendingUpdates([]);
  }, [projectId]);

  useEffect(() => {
    if (!projectId) return;

    const unsubscribe = subscribeToProjectJobs(projectId, (allJobs) => {
      const jobs = allJobs.filter((job) => job.type === 'audio_embed');
      if (jobs.length === 0) return;

      if (initialSnapshotRef.current) {
        initialSnapshotRef.current = false;

        // Every job here is a distinct clip/variant, not competing updates to
        // one shared UI element — unlike audio_export, "newest wins" does not
        // apply. Re-track every in-flight job and queue every terminal one.
        const initialUpdates: AudioEmbedUpdate[] = [];
        jobs.forEach((job) => {
          if (!job.id) return;
          const key = buildKey(
            job.audio_embed_scene_index ?? job.scene_index ?? 0,
            job.audio_embed_clip_index ?? job.clip_index ?? 0,
            (job.audio_embed_variant ?? 'A') as EmbedVariant
          );

          if (isTerminalStatus(job.status)) {
            processedJobIdsRef.current.add(job.id);
            initialUpdates.push(mapJobToUpdate(job, key));
          } else {
            activeJobKeysRef.current.set(job.id, key);
          }
        });

        if (initialUpdates.length > 0) {
          setPendingUpdates((prev) => [...prev, ...initialUpdates]);
        }
        return;
      }

      jobs.forEach((job) => {
        if (!job.id) return;
        if (processedJobIdsRef.current.has(job.id)) return;
        if (!activeJobKeysRef.current.has(job.id)) return;

        const key = activeJobKeysRef.current.get(job.id) as string;
        const update = mapJobToUpdate(job, key);

        if (isTerminalStatus(job.status)) {
          processedJobIdsRef.current.add(job.id);
          activeJobKeysRef.current.delete(job.id);
          setPendingUpdates((prev) => [...prev, update]);
        }
      });
    });

    return unsubscribe;
  }, [projectId]);

  const submitEmbedJob = useCallback(
    async (input: SubmitEmbedJobInput): Promise<string | null> => {
      if (!projectId) {
        throw new Error('No active project');
      }

      if (input.prewarmOnly) {
        if (prewarmedHashesRef.current.has(input.dialogueHash)) return null;
        // Claimed before the await so concurrent variant submits of one clip
        // can't all pass the check before any of them records the hash.
        prewarmedHashesRef.current.add(input.dialogueHash);
      }

      try {
        const res = await fetch('/api/audio-embed/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            projectId,
            sceneIndex: input.sceneIndex,
            clipIndex: input.clipIndex,
            variant: input.variant,
            videoS3FileName: input.videoS3FileName ?? null,
            dialogue: input.dialogue,
            voiceId: input.voiceId,
            dialogueHash: input.dialogueHash,
            cachedAudioS3Key: input.cachedAudioS3Key,
            apiKey: null,
            prewarmOnly: input.prewarmOnly ?? false,
          }),
        });

        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || 'Failed to submit audio embed job');
        }

        const key = buildKey(input.sceneIndex, input.clipIndex, input.variant);
        activeJobKeysRef.current.set(data.jobId, key);
        return data.jobId as string;
      } catch (err) {
        // Give the claim back so a later variant can still prewarm this line.
        if (input.prewarmOnly) prewarmedHashesRef.current.delete(input.dialogueHash);
        throw err;
      }
    },
    [projectId]
  );

  return {
    submitEmbedJob,
    pendingUpdates,
    clearPendingUpdates,
  };
}
