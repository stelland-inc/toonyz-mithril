import type { Rc3AssetSource, Rc3Clip, Rc3Frame } from '../../services/firestore/types';

/** What redrawing one sheet would make stale (#1027 S16). */
export interface Rc3RedrawImpact {
  frames: number;
  clips: number;
}

/**
 * Frames and clips whose recorded `references` hold an asset made from the sheet doc `docId`.
 * A redraw changes that image, so S11/S12 will mark exactly these as needing a redo. Only drawn
 * frames and rendered clips count; one with no recorded list (made before #967) is not counted.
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
  return {
    frames: frames.filter((f) => f.status === 'done' && f.imageKey && uses(f.references)).length,
    clips: clips.filter((c) => c.status === 'done' && c.videoUrl && uses(c.references)).length,
  };
}
