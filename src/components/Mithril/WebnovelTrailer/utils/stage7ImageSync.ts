import type { ImageGenFrameDocument } from '../../services/firestore/types';
import type { WebnovelTrailerFrame } from '../types';
import { resolveFrameRole, type ClipVariant, type FrameGenerator } from './frameLabelVariant';

export type Stage7Variants = Partial<Record<ClipVariant, string>> & { end?: string };

export interface Stage7ImageUpdate {
  rowIndex: number;
  variants: Stage7Variants;
}

/**
 * Merges Stage 7 (image generation) frames into Stage 8 clip frames.
 *
 * Role mapping (see resolveFrameRole):
 *  - 'single' / 'start' -> start image slot A
 *  - 'end'              -> endImageUrl (the clip's end frame, NOT a directing variant)
 *  - 'variant'          -> imageUrlA~D by letter (regular ImageGenerator)
 *
 * Only these slots (and imageUrl, derived from the selected variant) are touched,
 * and only for clips whose Stage 7 image actually differs from what the clip has.
 * The edited / "remix as main" image wins over the plain generated image.
 */
export function mergeStage7Images(
  clipFrames: WebnovelTrailerFrame[],
  imageGenFrames: ImageGenFrameDocument[],
  partIndex: number,
  opts?: { generator?: FrameGenerator | null },
): { frames: WebnovelTrailerFrame[]; updates: Stage7ImageUpdate[] } {
  const slotMap = new Map<string, Stage7Variants>();
  for (const igFrame of imageGenFrames) {
    if (!igFrame.imageRef || (igFrame.partIndex ?? 0) !== partIndex) continue;
    const resolved = resolveFrameRole(igFrame, opts?.generator);
    if (!resolved) continue;
    const url = igFrame.editedImageRef || igFrame.imageRef;
    if (!url) continue;
    const key = `${igFrame.sceneIndex}_${igFrame.clipIndex}`;
    const existing = slotMap.get(key) ?? {};
    if (resolved.role === 'end') existing.end = url;
    else if (resolved.role === 'variant') existing[resolved.variant ?? 'A'] = url;
    else existing.A = url; // single / start
    slotMap.set(key, existing);
  }

  const updates: Stage7ImageUpdate[] = [];
  if (slotMap.size === 0) return { frames: clipFrames, updates };

  const frames = clipFrames.map((f) => {
    const slots = slotMap.get(`${f.sceneIndex}_${f.clipIndex}`);
    if (!slots || !(slots.A || slots.B || slots.C || slots.D || slots.end)) return f;
    const { A, B, C, D, end } = slots;
    const changed =
      (A !== undefined && A !== f.imageUrlA) ||
      (B !== undefined && B !== f.imageUrlB) ||
      (C !== undefined && C !== f.imageUrlC) ||
      (D !== undefined && D !== f.imageUrlD) ||
      (end !== undefined && end !== (f.endImageUrl ?? undefined));
    if (!changed) return f;
    updates.push({ rowIndex: f.rowIndex, variants: slots });
    const selectedUrl = { A, B, C, D }[f.selectedVariant ?? 'A'] ?? A ?? f.imageUrl;
    return {
      ...f,
      imageUrlA: A ?? f.imageUrlA,
      imageUrlB: B ?? f.imageUrlB,
      imageUrlC: C ?? f.imageUrlC,
      imageUrlD: D ?? f.imageUrlD,
      endImageUrl: end ?? f.endImageUrl,
      imageUrl: selectedUrl,
    };
  });
  return { frames, updates };
}
