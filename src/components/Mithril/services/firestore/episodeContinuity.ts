import { collection, query, where, getDocs } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { getProject } from './projects';
import { getImageGenFrames } from './imageGen';
import { getVideoClips } from './video';
import { getWebnovelTrailerClips, type WebnovelTrailerClipDocument } from './webnovelTrailer';
import { getCsvVideoClips } from './csvVideo';
import { getI2VVideoClips } from './i2vVideo';
import { getProjectTypeConfig } from '../../config/projectTypes';
import type { ProjectMetadata } from './types';

/** Normalized final clip, sourced from whichever video-clip collection matches
 *  the predecessor's project type. */
export interface PredecessorFinalClip {
  videoRef: string;
  s3FileName: string | null;
  providerId?: string;
  partIndex: number;
  sceneIndex: number;
  clipIndex: number;
}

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

/** How long a resolved terminal frame stays memoized. Long enough to cover a
 *  single generation run (avoid re-querying per frame), short enough that a
 *  later run picks up new completed frames instead of a stale anchor. */
const TERMINAL_FRAME_CACHE_TTL_MS = 5 * 60 * 1000;

interface TerminalFrameCacheEntry {
  value: Promise<string | null>;
  expiresAt: number;
}

const terminalFrameCache = new Map<string, TerminalFrameCacheEntry>();

/**
 * Drop all memoized predecessor terminal frames. Call at the start of a
 * generation run to force a fresh lookup regardless of TTL.
 */
export function clearPredecessorTerminalFrameCache(): void {
  terminalFrameCache.clear();
}

/**
 * Resolve the predecessor's terminal (last completed) frame image URL, for
 * injecting as a continuity reference into this episode's opening frame.
 * Memoized per project id with a short TTL so a single run isn't re-queried
 * per frame, but a later run doesn't serve a stale anchor.
 */
export async function resolvePredecessorTerminalFrame(
  meta: ProjectMetadata
): Promise<string | null> {
  const predecessor = await resolvePredecessor(meta);
  if (!predecessor) {
    return null;
  }

  const now = Date.now();
  const cached = terminalFrameCache.get(predecessor.id);
  if (cached && cached.expiresAt > now) {
    return cached.value;
  }

  const resolution = (async () => {
    const frames = await getImageGenFrames(predecessor.id);
    const completed = frames.filter((frame) => frame.status === 'completed');
    if (completed.length === 0) {
      return null;
    }

    // Frame numbering (sceneIndex/frameLabel) restarts per part
    // (ImageGenerator/index.tsx:432), and parts run in order (part 0 first,
    // part N last). So the true terminal frame is the last part -> last scene
    // -> last clip; partIndex must sort first.
    const terminal = completed.reduce((latest, frame) => {
      const framePart = frame.partIndex ?? 0;
      const latestPart = latest.partIndex ?? 0;
      if (framePart !== latestPart) {
        return framePart > latestPart ? frame : latest;
      }
      if (frame.sceneIndex !== latest.sceneIndex) {
        return frame.sceneIndex > latest.sceneIndex ? frame : latest;
      }
      return frame.clipIndex > latest.clipIndex ? frame : latest;
    });

    return terminal.editedImageRef ?? terminal.remixImageRef ?? terminal.imageRef ?? null;
  })();

  terminalFrameCache.set(predecessor.id, {
    value: resolution,
    expiresAt: now + TERMINAL_FRAME_CACHE_TTL_MS,
  });
  // Evict on failure so a transient error isn't cached for the full TTL.
  void resolution.catch(() => terminalFrameCache.delete(predecessor.id));
  return resolution;
}

/** Fields shared by the VideoGenerator, CsvVideoGenerator, and I2VVideoGenerator
 *  clip documents (single `videoRef`, no per-variant fanout). */
interface SimpleClipLike {
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  videoRef?: string | null;
  s3FileName?: string | null;
  providerId?: string;
}

/** Normalize a single-videoRef clip to a candidate, or null if it has no video. */
function normalizeSimpleClip(clip: SimpleClipLike): PredecessorFinalClip | null {
  if (!clip.videoRef) {
    return null;
  }
  return {
    videoRef: clip.videoRef,
    s3FileName: clip.s3FileName ?? null,
    providerId: clip.providerId,
    partIndex: clip.partIndex ?? 0,
    sceneIndex: clip.sceneIndex,
    clipIndex: clip.clipIndex,
  };
}

const TRAILER_VARIANTS = ['A', 'B', 'C', 'D'] as const;

/**
 * Normalize a WebnovelTrailer clip to a candidate. The rendered video may live
 * in the legacy `videoRef` or a per-variant `videoRef{A..D}` (selected variant
 * preferred, else the first available). Null if none has a video.
 */
function normalizeTrailerClip(clip: WebnovelTrailerClipDocument): PredecessorFinalClip | null {
  let videoRef = clip.videoRef ?? null;
  let s3FileName = clip.s3FileName ?? null;

  if (!videoRef) {
    const order = clip.selectedVariant
      ? [clip.selectedVariant, ...TRAILER_VARIANTS.filter((v) => v !== clip.selectedVariant)]
      : TRAILER_VARIANTS;
    for (const v of order) {
      const ref = clip[`videoRef${v}` as keyof WebnovelTrailerClipDocument] as string | null | undefined;
      if (ref) {
        videoRef = ref;
        s3FileName = (clip[`s3FileName${v}` as keyof WebnovelTrailerClipDocument] as string | null | undefined) ?? null;
        break;
      }
    }
  }

  if (!videoRef) {
    return null;
  }
  return {
    videoRef,
    s3FileName,
    providerId: clip.providerId,
    partIndex: clip.partIndex ?? 0,
    sceneIndex: clip.sceneIndex,
    clipIndex: clip.clipIndex,
  };
}

const notNull = (c: PredecessorFinalClip | null): c is PredecessorFinalClip => c !== null;

/**
 * Read + normalize the predecessor's video clips from whichever collection
 * backs its video stage. The collection is chosen by the video-gen stage's
 * component (multiple project types map to the same component), so this stays
 * correct as new project types are added. Returns [] when the project type has
 * no video stage (e.g. video-to-video, manga-to-webtoon).
 */
async function loadPredecessorClips(predecessorId: string, projectType: string): Promise<PredecessorFinalClip[]> {
  const config = getProjectTypeConfig(projectType as Parameters<typeof getProjectTypeConfig>[0]);
  const videoComponent = config.stages.find((s) =>
    ['VideoGenerator', 'WebnovelTrailer', 'CsvVideoGenerator', 'I2VVideoGenerator'].includes(s.component)
  )?.component;

  switch (videoComponent) {
    case 'WebnovelTrailer':
      return (await getWebnovelTrailerClips(predecessorId)).map(normalizeTrailerClip).filter(notNull);
    case 'VideoGenerator':
      return (await getVideoClips(predecessorId)).map(normalizeSimpleClip).filter(notNull);
    case 'CsvVideoGenerator':
      return (await getCsvVideoClips(predecessorId)).map(normalizeSimpleClip).filter(notNull);
    case 'I2VVideoGenerator':
      return (await getI2VVideoClips(predecessorId)).map(normalizeSimpleClip).filter(notNull);
    default:
      return [];
  }
}

/**
 * Resolve the predecessor's final video clip, for `recap` mode where it is
 * inserted verbatim as this episode's opening clip. Reads the single clip
 * collection backing the predecessor's video stage.
 */
export async function resolvePredecessorFinalClip(
  meta: ProjectMetadata
): Promise<PredecessorFinalClip | null> {
  const predecessor = await resolvePredecessor(meta);
  if (!predecessor) {
    return null;
  }

  const candidates = await loadPredecessorClips(predecessor.id, predecessor.projectType);

  if (candidates.length === 0) {
    return null;
  }

  // Part-first ordering: last part -> last scene -> last clip.
  return candidates.reduce((latest, clip) => {
    if (clip.partIndex !== latest.partIndex) {
      return clip.partIndex > latest.partIndex ? clip : latest;
    }
    if (clip.sceneIndex !== latest.sceneIndex) {
      return clip.sceneIndex > latest.sceneIndex ? clip : latest;
    }
    return clip.clipIndex > latest.clipIndex ? clip : latest;
  });
}
