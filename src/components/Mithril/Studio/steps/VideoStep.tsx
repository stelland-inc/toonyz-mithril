"use client";

import type { GuidedStepProps } from "./types";
import StepPlaceholder from "./StepPlaceholder";

/**
 * Video step shell. Real logic lands in PR8.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export default function VideoStep(_props: GuidedStepProps) {
  return <StepPlaceholder title="Video" pr={8} />;
}
