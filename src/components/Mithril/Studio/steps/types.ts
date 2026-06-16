/**
 * Common prop contract for every guided-flow step shell.
 *
 * This contract is intentionally minimal and frozen so that PR3–PR8 can fill in
 * each step's real logic (orchestrator wiring, review/approve gates) WITHOUT
 * changing the shell <-> step boundary.
 *
 * In later PRs each step will:
 *   - read/write project state via `useMithril()` (steps render inside the provider)
 *   - drive its stage's existing orchestrator hook internally
 *   - call `onNext()` only once its review/approve gate is satisfied
 */
export interface GuidedStepProps {
  /** Advance to the next step. In PR3–PR8 this is the per-step "approve" action. */
  onNext: () => void;
  /** Return to the previous step. */
  onPrev: () => void;
  /** True when this is the first step (Prev should be hidden/disabled). */
  isFirst: boolean;
  /** True when this is the last step (Next becomes a finish action). */
  isLast: boolean;
}
