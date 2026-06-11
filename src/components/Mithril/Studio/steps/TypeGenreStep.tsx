"use client";

import type { GuidedStepProps } from "./types";
import StepPlaceholder from "./StepPlaceholder";

/**
 * Type & Genre step shell. Real logic lands in PR4.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export default function TypeGenreStep(_props: GuidedStepProps) {
  return <StepPlaceholder title="Type & Genre" pr={4} />;
}
