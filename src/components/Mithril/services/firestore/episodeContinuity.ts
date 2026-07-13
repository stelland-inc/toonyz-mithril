import { collection, query, where, getDocs } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { getProject } from './projects';
import { getImageGenFrames } from './imageGen';
import { getVideoClips } from './video';
import type { ProjectMetadata } from './types';

const PROJECTS_COLLECTION = 'projects';

export type PredecessorLinkFields = Pick<
  ProjectMetadata,
  'predecessorId' | 'seriesId' | 'episodeNumber'
>;

/**
 * Resolve the predecessor project for cross-episode continuity (#557/#558).
 * `predecessorId` wins when set; otherwise falls back to the project in the
 * same series with `episodeNumber - 1`. A `predecessorId` pointing at a
 * project outside the current series is rejected (treated as no predecessor).
 *
 * Accepts just the link fields (not a full `ProjectMetadata`) so callers can
 * resolve a predecessor before the current project document exists, e.g.
 * `createProject` inheriting `styleId` (#560).
 */
export async function resolvePredecessor(
  meta: PredecessorLinkFields
): Promise<ProjectMetadata | null> {
  if (meta.predecessorId) {
    const predecessor = await getProject(meta.predecessorId);
    if (!predecessor) {
      return null;
    }
    if (meta.seriesId && predecessor.seriesId !== meta.seriesId) {
      return null;
    }
    return predecessor;
  }

  if (meta.seriesId && meta.episodeNumber !== undefined) {
    const q = query(
      collection(db, PROJECTS_COLLECTION),
      where('seriesId', '==', meta.seriesId),
      where('episodeNumber', '==', meta.episodeNumber - 1)
    );
    const snapshot = await getDocs(q);
    if (snapshot.empty) {
      return null;
    }
    const docSnap = snapshot.docs[0];
    const data = docSnap.data();
    return {
      id: docSnap.id,
      ...data,
      projectType: data.projectType || 'text-to-video',
      ownerId: data.ownerId || '',
    } as ProjectMetadata;
  }

  return null;
}

const terminalFrameCache = new Map<string, Promise<string | null>>();

/**
 * Resolve the predecessor's terminal (last completed) frame image URL, for
 * injecting as a continuity reference into this episode's opening frame.
 * Memoized per project id for the lifetime of the module (one generation run).
 */
export async function resolvePredecessorTerminalFrame(
  meta: ProjectMetadata
): Promise<string | null> {
  const predecessor = await resolvePredecessor(meta);
  if (!predecessor) {
    return null;
  }

  const cached = terminalFrameCache.get(predecessor.id);
  if (cached) {
    return cached;
  }

  const resolution = (async () => {
    const frames = await getImageGenFrames(predecessor.id);
    const completed = frames.filter((frame) => frame.status === 'completed');
    if (completed.length === 0) {
      return null;
    }

    const terminal = completed.reduce((latest, frame) => {
      if (frame.sceneIndex !== latest.sceneIndex) {
        return frame.sceneIndex > latest.sceneIndex ? frame : latest;
      }
      return frame.clipIndex > latest.clipIndex ? frame : latest;
    });

    return terminal.editedImageRef ?? terminal.remixImageRef ?? terminal.imageRef ?? null;
  })();

  terminalFrameCache.set(predecessor.id, resolution);
  return resolution;
}

/**
 * Resolve the predecessor's final video clip, for `recap` mode where it is
 * inserted verbatim as this episode's opening clip.
 */
export async function resolvePredecessorFinalClip(meta: ProjectMetadata) {
  const predecessor = await resolvePredecessor(meta);
  if (!predecessor) {
    return null;
  }

  const clips = await getVideoClips(predecessor.id);
  const withVideo = clips.filter((clip) => clip.videoRef !== null);
  if (withVideo.length === 0) {
    return null;
  }

  return withVideo.reduce((latest, clip) => {
    if (clip.sceneIndex !== latest.sceneIndex) {
      return clip.sceneIndex > latest.sceneIndex ? clip : latest;
    }
    return clip.clipIndex > latest.clipIndex ? clip : latest;
  });
}
