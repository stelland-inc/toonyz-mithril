/**
 * #1070: why Next is off, or null. Story setup's own block wins; then the RC3 Script step is held until the project
 * has a usable approved script; then Next is held while the step after this one is missing its prerequisite (the same
 * rule and reason the step bar shows on that step, see storySetup/stepStatus.ts); else whatever the stage on screen
 * reported.
 *
 * Which steps count as done is no longer decided here: storySetup/stepStatus.ts gives every RC3 step its own status.
 */
export function rc3NextBlock(facts: {
  /** Story setup's block text; pass it only while Story setup is on screen. */
  setupText: string | null;
  onRc3ScriptStep: boolean;
  scriptDone: boolean;
  /** The text shown while the script is not approved. */
  needsApprovalText: string;
  /** Why the next step cannot be used yet, or null when it can (or that is not known yet). */
  nextPrerequisiteText?: string | null;
  stageReason: string | null;
}): string | null {
  if (facts.setupText) return facts.setupText;
  if (facts.onRc3ScriptStep && !facts.scriptDone) return facts.needsApprovalText;
  if (facts.nextPrerequisiteText) return facts.nextPrerequisiteText;
  return facts.stageReason;
}
