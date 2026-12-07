import type { TranslationKey } from "@/lib/i18n";
import type { ReviewItem } from "./reviewItems";

/**
 * #1091: how the PD can get past each Script check code. A hand-kept copy of the `# --- check_script ---` part of
 * `rc3_workflow.REPAIRS` (fidelity codes included); `scriptRepairs.test.ts` keeps every flag equal to the backend.
 * `auto` is dropped: it is applied before the PD sees the run. The server stays the only judge of approval.
 */
export interface ScriptRepairs {
  /** The line editor can fix it ("Go to line"). */
  edit: boolean;
  /** Approving with a written reason clears it (only when every error on the run allows one). */
  override: boolean;
  /** Writing the script again clears it. */
  rerun: boolean;
}

const r = (edit: boolean, override: boolean, rerun: boolean): ScriptRepairs => ({ edit, override, rerun });

export const SCRIPT_REPAIRS: Record<string, ScriptRepairs> = {
  // --- check_script ---
  VOICEOVER_DISABLED: r(true, false, false),
  DIALOGUE_SPEAKER_COUNT: r(true, false, false),
  DIALOGUE_DELIVERY: r(true, true, false),
  VISUAL_DELIVERY: r(true, true, false),
  UNKNOWN_ACTOR: r(true, true, false),
  DUPLICATE_ACTOR: r(true, false, false),
  UNKNOWN_SOURCE: r(false, true, true),
  UNKNOWN_EVENT: r(false, true, true),
  UNKNOWN_LOCATION: r(false, true, true),
  UNKNOWN_CHANGE_SOURCE: r(false, true, true),
  REQUIRED_EVENT_MISSING: r(true, true, false),
  LOCKED_DIALOGUE_CHANGED: r(true, true, false),
  DUPLICATE_BEAT: r(false, false, true),
  DUPLICATE_SCENE: r(false, false, true),
  SCHEMA: r(false, false, true),
  // --- the fidelity contract ---
  LOCKED_LINE_MISSING: r(true, true, false),
  LOCKED_LINE_CHANGED: r(true, true, false),
  REQUIRED_MOMENT_MISSING: r(false, true, true),
  DIALOGUE_INVENTED: r(true, true, false),
};

/** As `repairs_for`: `SCHEMA:…` shares `SCHEMA`; a code the table lacks is rerun only. */
const RERUN_ONLY = r(false, false, true);
export function scriptRepairs(code: string): ScriptRepairs {
  return SCRIPT_REPAIRS[code.split(":", 1)[0]] ?? RERUN_ONLY;
}

/**
 * Spec D3: whether a written reason would get the run approved, as `_override` decides: the contract is on, there is
 * at least one error, and every error allows a reason. The caller adds whether the run can be approved at all.
 */
export function reasonCanApprove(checkErrors: string[], workflowContract: boolean): boolean {
  return workflowContract && checkErrors.length > 0 && everyErrorAllowsReason(checkErrors);
}

export function everyErrorAllowsReason(checkErrors: string[]): boolean {
  return checkErrors.every((code) => scriptRepairs(code).override);
}

export interface CheckActions {
  /** The card's "why" sentence (spec §4). */
  whyKey: TranslationKey;
  /** "Go to line": editing can fix it and there is a line to go to (D7). */
  goToLine: boolean;
  /** "Approve with a reason" (D3). */
  approveWithReason: boolean;
  /** A reason would clear this code, but another error on the run does not allow one. */
  afterOthers: boolean;
  /** "Write the script again" (D5). */
  runAgain: boolean;
}

/** What a Script check card says and offers (spec D3, D5, D7, D9, D13). */
export function checkActions(
  item: Pick<Extract<ReviewItem, { kind: "check" }>, "code" | "severity" | "locations">,
  ctx: {
    /** `reasonCanApprove` and the run can be approved now. */
    reasonCanApprove: boolean;
    /** `everyErrorAllowsReason` for the run's errors. */
    everyErrorAllowsReason: boolean;
    /** A "Write the script again" action exists here (the run is open and the caller passed one). */
    canRunAgain: boolean;
  }
): CheckActions {
  const repairs = scriptRepairs(item.code);
  const blocking = item.severity === "blocking";
  const placed = item.locations.length > 0;
  let whyKey: TranslationKey;
  if (repairs.edit) whyKey = blocking ? "rc3_review_check_why_blocking" : "rc3_review_check_why_warning";
  else if (!blocking) whyKey = "rc3_review_check_why_noedit_warning";
  else if (repairs.override) whyKey = repairs.rerun ? "rc3_review_check_why_override" : "rc3_review_check_why_override_only";
  else whyKey = "rc3_review_check_why_rerun";
  return {
    whyKey,
    goToLine: repairs.edit && placed,
    approveWithReason: repairs.override && blocking && ctx.reasonCanApprove,
    afterOthers: repairs.override && blocking && !ctx.everyErrorAllowsReason,
    runAgain: ctx.canRunAgain && (repairs.rerun || (repairs.edit && !placed)),
  };
}
