import type { Rc3AssetSource, Rc3Clip, Rc3Frame } from '../../services/firestore/types';

/** What redrawing one sheet would make stale (#1027 S16). */
export interface Rc3RedrawImpact {
  frames: number;
  clips: number;
}

/**
 * Frames and clips a redraw of the sheet doc `docId` would make stale (R3).
 * - A drawn frame whose recorded `references` hold an asset made from the sheet (S11).
 * - A rendered clip whose own `references` hold it (S12), or whose frame is one of those frames:
 *   the frame will be redrawn, and a clip pinned to the old frame image goes stale with it.
 * One with no recorded list (made before #967) is not counted by its references.
 */
export function rc3RedrawImpact(
  docId: string | null | undefined,
  assetSources: Record<string, Rc3AssetSource>,
  frames: Rc3Frame[],
  clips: Rc3Clip[]
): Rc3RedrawImpact {
  if (!docId) return { frames: 0, clips: 0 };
  const assetIds = new Set(
    Object.entries(assetSources)
      .filter(([, source]) => source.docId === docId)
      .map(([assetId]) => assetId)
  );
  if (assetIds.size === 0) return { frames: 0, clips: 0 };
  const uses = (references: { assetId: string }[] | undefined) =>
    Array.isArray(references) && references.some((ref) => assetIds.has(ref?.assetId));
  const staleFrames = frames.filter((f) => f.status === 'done' && f.imageKey && uses(f.references));
  const staleShots = new Set(staleFrames.map((f) => f.shotId));
  return {
    frames: staleFrames.length,
    clips: clips.filter(
      (c) => c.status === 'done' && c.videoUrl && (uses(c.references) || staleShots.has(c.shotId))
    ).length,
  };
}
