"use client";

import type { GuidedStepProps } from "./types";
import StepPlaceholder from "./StepPlaceholder";

/**
 * Export step shell. Real logic lands in PR8.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export default function ExportStep(_props: GuidedStepProps) {
  return <StepPlaceholder title="Export" pr={8} />;
}
