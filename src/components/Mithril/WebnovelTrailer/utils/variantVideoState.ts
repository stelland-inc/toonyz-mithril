import type { WebnovelTrailerFrame } from '../types';
import type { VariantKey } from './effectivePrompt';

export function usesPerVariantVideoState(frame: WebnovelTrailerFrame): boolean {
  return Boolean(
    frame.imageUrlA || frame.imageUrlB || frame.imageUrlC || frame.imageUrlD ||
    frame.videoPromptA || frame.videoPromptB || frame.videoPromptC || frame.videoPromptD ||
    frame.videoUrlA || frame.videoUrlB || frame.videoUrlC || frame.videoUrlD ||
    frame.statusA || frame.statusB || frame.statusC || frame.statusD ||
    frame.jobIdA || frame.jobIdB || frame.jobIdC || frame.jobIdD
  );
}

export function getVariantVideoUrl(frame: WebnovelTrailerFrame, v: VariantKey): string | null | undefined {
  const variantVideoUrl = { A: frame.videoUrlA, B: frame.videoUrlB, C: frame.videoUrlC, D: frame.videoUrlD }[v];
  if (usesPerVariantVideoState(frame)) return variantVideoUrl;
  return variantVideoUrl ?? frame.videoUrl;
}
export function getVariantStatus(frame: WebnovelTrailerFrame, v: VariantKey): string | undefined {
  const variantStatus = { A: frame.statusA, B: frame.statusB, C: frame.statusC, D: frame.statusD }[v];
  if (usesPerVariantVideoState(frame)) return variantStatus;
  return variantStatus ?? frame.status;
}
export function getVariantS3FileName(frame: WebnovelTrailerFrame, v: VariantKey): string | null | undefined {
  const variantS3FileName = { A: frame.s3FileNameA, B: frame.s3FileNameB, C: frame.s3FileNameC, D: frame.s3FileNameD }[v];
  if (usesPerVariantVideoState(frame)) return variantS3FileName;
  return variantS3FileName ?? frame.s3FileName;
}
