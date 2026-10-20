import type { PriorFramePolicy } from './frameReferences';

/**
 * Build-time gates for the shared scene-frame reference builder (#967). Next inlines `NEXT_PUBLIC_*`
 * only for literal `process.env.NAME` reads, so each flag is read by name.
 */

/** OFF (default): the stage keeps its own `collectReferenceUrls`. */
export function isFrameReferenceBuilderEnabled(): boolean {
  return process.env.NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER === 'true';
}

export function parsePriorFramePolicy(value: string | undefined): PriorFramePolicy {
  return value === 'identity_only' || value === 'off' ? value : 'legacy';
}

export function priorFramePolicy(): PriorFramePolicy {
  return parsePriorFramePolicy(process.env.NEXT_PUBLIC_IMAGE_PRIOR_FRAME_POLICY);
}
