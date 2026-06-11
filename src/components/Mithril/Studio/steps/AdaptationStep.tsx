"use client";

import type { GuidedStepProps } from "./types";
import StepPlaceholder from "./StepPlaceholder";

/**
 * Adaptation step shell. Real logic lands in PR5.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export default function AdaptationStep(_props: GuidedStepProps) {
  return <StepPlaceholder title="Adaptation" pr={5} />;
}
