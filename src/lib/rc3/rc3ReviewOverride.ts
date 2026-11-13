/**
 * RC3 review override (batch 1, intent rc3-review-is-a-dead-end): lets the PD continue a direction,
 * storyboard or video plan the model marked "review", with a recorded reason. Mirrors the backend
 * `RC3_REVIEW_OVERRIDE_ENABLED`; off by default, as decided in #982.
 */
export function isRc3ReviewOverrideEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED === "true";
}
