import { getStoryAdaptationPart } from "../../services/firestore/storyAdaptation";
import type { StoryAdaptationDocument } from "../../services/firestore/types";

/**
 * Guard against re-applying a completed adaptation job that Firestore already holds.
 *
 * The orchestrator hook's `processedJobIdsRef` lives in memory, so every mount treats the
 * latest completed job as unseen and queues it into `pendingCompletedUpdates`. The consumer
 * applies that queue unconditionally, and `saveStoryAdaptation` is a `setDoc` *without*
 * merge — so on a refresh the raw AI job result replaces the director's edited document.
 * A deleted scene comes back, a reorder is undone, and `carryForward` drops `shotPlan`,
 * `episodeVideoScript` and the totals along the way, because the replayed scene sequence no
 * longer matches what was stored.
 *
 * `useStoryboardSubscription` avoids the same failure by refusing to write on the initial
 * snapshot. Stage 05 cannot use that test: the queue exists precisely so a completion that
 * landed while the stage was unmounted still gets applied. What distinguishes the two cases
 * is not *when* the update arrives but whether its result is already persisted — which the
 * document answers itself, since every writer stamps the `jobId` that produced it.
 */

/** True when `persisted` was produced by this job, so applying it again would only
 *  overwrite whatever the director has done to it since.
 *
 *  Both ids must be present. A missing id on either side is not a match: two documents that
 *  both lack a `jobId` are not the same generation, and treating them as one would skip a
 *  result that has never been applied. */
export function isJobAlreadyPersisted(
  jobId: string | undefined,
  persisted: Pick<StoryAdaptationDocument, 'jobId'> | null | undefined
): boolean {
  if (!jobId || !persisted?.jobId) return false;
  return persisted.jobId === jobId;
}

export interface CompletedJobResolution {
  /** Whether the job result still needs to be written to the part document. */
  apply: boolean;
  /** The part document as Firestore currently holds it, or null when it could not be read.
   *  When `apply` is false this is the authoritative copy the caller should adopt into
   *  state — the stage is no longer generating and has nothing else to show. */
  persisted: StoryAdaptationDocument | null;
  /** The part the update resolved to, after the fallback. */
  partIndex: number;
}

/**
 * Whether a completed job's result should be written to the part document.
 *
 * `apply: false` does **not** mean "ignore this completion". The backend handler writes the
 * part document itself (stamping the same `jobId`) before it flips the job to `completed`,
 * so the very first live completion resolves to false. The caller must still leave the
 * generating state and adopt `persisted` — returning early there is what leaves the stage
 * spinning after a finished job.
 *
 * Fails **closed**: if the part cannot be read, the update is skipped. The two errors are
 * not symmetrical — skipping a genuinely new result loses nothing permanently, because the
 * result stays on the job document and the next mount applies it once the read succeeds,
 * whereas applying a replay destroys director edits that exist nowhere else.
 */
export async function resolveCompletedJob(
  projectId: string | null | undefined,
  update: { jobId?: string; partIndex?: number },
  partIndexFallback: number
): Promise<CompletedJobResolution> {
  const partIndex = update.partIndex ?? partIndexFallback;
  if (!projectId) return { apply: false, persisted: null, partIndex };

  let persisted: StoryAdaptationDocument | null;
  try {
    persisted = await getStoryAdaptationPart(projectId, partIndex);
  } catch (error) {
    console.error("Failed to read the adaptation part; skipping job update:", error);
    return { apply: false, persisted: null, partIndex };
  }

  return { apply: !isJobAlreadyPersisted(update.jobId, persisted), persisted, partIndex };
}

/** Boolean-only view of {@link resolveCompletedJob}. */
export async function shouldApplyCompletedJob(
  projectId: string | null | undefined,
  update: { jobId?: string; partIndex?: number },
  partIndexFallback: number
): Promise<boolean> {
  return (await resolveCompletedJob(projectId, update, partIndexFallback)).apply;
}
