"use client";

import type { GuidedStepProps } from "./types";
import StepPlaceholder from "./StepPlaceholder";

/**
 * Input step shell. Real upload/input logic lands in PR3.
 * Shares project state via `useMithril()` (rendered inside MithrilProvider).
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export default function InputStep(_props: GuidedStepProps) {
  return <StepPlaceholder title="Input" pr={3} />;
}
