import type { StatusTone } from "@/features/studio/Workspace";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3Run } from "../../services/firestore/types";

/**
 * #1100: how a script run looks in the run list, its status pill and its document area. One rule for all three, so
 * no script run is red, a Stop reads "Stopped", and an unfinished run a later `ready` run replaced is muted.
 */

type RunLike = Pick<Rc3Run, "id" | "status" | "error">;

export type RunDisplayKind = "running" | "ready" | "blocked" | "failed" | "stopped";

export interface RunDisplay {
  kind: RunDisplayKind;
  tone: StatusTone;
  labelKey: TranslationKey;
  /** An unfinished run with a newer `ready` run in its part (spec D5, D6). */
  superseded: boolean;
}

/**
 * The message the handler writes when the PD presses Stop (`rc3_script_generation.py:386`, the only place a run doc
 * gets it). If the handler's text changes, a Stop shows as "Didn't finish": still not red.
 */
export const STOPPED_MESSAGE = "cancelled";

/** Spec D14: the handler writes `{stage, message}`; the reaper and a worker refusal write a plain string. */
export function runErrorText(run: Pick<Rc3Run, "error">): string {
  const { error } = run;
  if (!error) return "";
  if (typeof error === "string") return error;
  return typeof error.message === "string" ? error.message : "";
}

export function runErrorStage(run: Pick<Rc3Run, "error">): string | null {
  const { error } = run;
  return error && typeof error === "object" ? error.stage ?? null : null;
}

/** Intent decision 1: a Stop is read from the existing doc (`failed` + `"cancelled"`), no backend status. */
export function isStoppedRun(run: Pick<Rc3Run, "status" | "error">): boolean {
  return run.status === "failed" && runErrorText(run) === STOPPED_MESSAGE;
}

/** A run "running" for longer than this lost its worker. Same age as the backend's `STUCK_AFTER`. */
const RUN_STUCK_MS = 2 * 60 * 60 * 1000;

/** The run holds its part: it is being written, and is not one a lost worker left behind. */
export function isWritingRun(run: Pick<Rc3Run, "status" | "createdAt">, now: number): boolean {
  // No `createdAt` yet: just made, its server time has not landed.
  return run.status === "running" && now - (run.createdAt?.toMillis?.() ?? now) <= RUN_STUCK_MS;
}

const DISPLAY: Record<RunDisplayKind, { tone: StatusTone; labelKey: TranslationKey }> = {
  running: { tone: "running", labelKey: "rc3_script_status_running" },
  ready: { tone: "ready", labelKey: "rc3_script_status_ready" },
  blocked: { tone: "blocked", labelKey: "rc3_script_status_blocked" },
  // Intent decision 3: for the PD a failed run means what a blocked one does, so it is yellow too.
  failed: { tone: "blocked", labelKey: "rc3_script_status_failed" },
  // Grey: what the PD chose. A tone of the shared map, so other stages' colours stay (spec fact 9).
  stopped: { tone: "neutral", labelKey: "rc3_script_status_stopped" },
};

function kindOf(run: RunLike): RunDisplayKind {
  if (run.status === "failed") return isStoppedRun(run) ? "stopped" : "failed";
  return run.status;
}

/**
 * `partRuns` is the part's list as the PD sees it, newest first (`sortRc3Runs`). A run is superseded when it did not
 * finish and a `ready` run comes before it there (spec D6). A run not in the list is never superseded.
 */
export function runDisplay(run: RunLike, partRuns: readonly RunLike[]): RunDisplay {
  const kind = kindOf(run);
  let superseded = false;
  if (kind === "blocked" || kind === "failed" || kind === "stopped") {
    const index = partRuns.findIndex((other) => other.id === run.id);
    superseded = index > 0 && partRuns.slice(0, index).some((other) => other.status === "ready");
  }
  return { kind, ...DISPLAY[kind], superseded };
}
