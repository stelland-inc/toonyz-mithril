import { isRc3ProjectType, type ProjectType } from "../config/projectTypes";
import { withoutOutdated, type SourceState } from "../Rc3Script/utils/sourceVersion";
import { isRc3ScriptApproved } from "../services/firestore/rc3Runs";
import type { Rc3Run } from "../services/firestore/types";
import type { StorySetupBlock } from "./gate";

/** The RC3 Script step (config/projectTypes.ts, RC3_STAGES). */
export const RC3_SCRIPT_STAGE_ID = 40;

/**
 * Audit F9: the Script step is done when it has an approved script the later steps can use: approved for the
 * script as it stands, and not written from an earlier story (the same scripts `useRc3Upstream` offers them).
 */
export function hasUsableApprovedScript(runs: Rc3Run[], story: SourceState | null): boolean {
  return withoutOutdated(runs, story).some(isRc3ScriptApproved);
}

/**
 * Audit F9: when the step bar shows a step as done (✓).
 *
 * - The old workflow gets no rule (undefined): its bar keeps marking every step before the current one, as before.
 * - RC3: Story setup is done when its gate passes; Script is done with a usable approved script. The other RC3
 *   steps return undefined and keep the position rule.
 */
export function stageCompletionRule(
  projectType: ProjectType | null | undefined,
  facts: { setupStageId: number | null; storySetupBlock: StorySetupBlock | null; scriptDone: boolean }
): ((stageId: number) => boolean | undefined) | undefined {
  if (!isRc3ProjectType(projectType)) return undefined;
  const { setupStageId, storySetupBlock, scriptDone } = facts;
  return (stageId) => {
    if (setupStageId !== null && stageId === setupStageId) return storySetupBlock === null;
    if (stageId === RC3_SCRIPT_STAGE_ID) return scriptDone;
    return undefined;
  };
}

/**
 * #1070: why Next is off, or null. Story setup's own block wins; then the RC3 Script step is held until the project
 * has a usable approved script; else whatever the stage on screen reported.
 */
export function rc3NextBlock(facts: {
  /** Story setup's block text; pass it only while Story setup is on screen. */
  setupText: string | null;
  onRc3ScriptStep: boolean;
  scriptDone: boolean;
  /** The text shown while the script is not approved. */
  needsApprovalText: string;
  stageReason: string | null;
}): string | null {
  if (facts.setupText) return facts.setupText;
  if (facts.onRc3ScriptStep && !facts.scriptDone) return facts.needsApprovalText;
  return facts.stageReason;
}
