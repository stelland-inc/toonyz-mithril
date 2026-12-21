"use client";

import { ArrowRight } from "lucide-react";

import { requestFix } from "@/lib/nav/fixTarget";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3FactGate, Rc3FactGateTask } from "../../services/firestore/types";
import { TechnicalDetails } from "./DirectionReviewRail";
import { shotLabel } from "../utils/shotLabels";

/**
 * Fact authority (Slice 2): the fact check's task list on the storyboard. Each row says, in plain words, what is missing
 * or contradicted, which step fixes it, and which shots wait for it (each shot opens). Shots are drawn only from facts
 * you approved, so a held shot is never drawn until its task is done. The check's own code and message stay in the
 * technical fold (owner rule: no codes on the main surface).
 */

export const FACT_WORDS: Record<string, TranslationKey> = {
  FACT_PLACE_NOT_APPROVED: "rc3_fact_place_not_approved",
  FACT_PLACE_NO_REFERENCE: "rc3_fact_place_no_reference",
  FACT_VIEW_MISSING: "rc3_fact_view_missing",
  FACT_WORLD_UNPLACED: "rc3_fact_world_unplaced",
  FACT_CAST_NOT_APPROVED: "rc3_fact_cast_not_approved",
  FACT_CAST_NO_REFERENCE: "rc3_fact_cast_no_reference",
  FACT_PROP_UNLINKED: "rc3_fact_prop_unlinked",
  FACT_PROP_NOT_APPROVED: "rc3_fact_prop_not_approved",
  FACT_PROP_NO_REFERENCE: "rc3_fact_prop_no_reference",
  FACT_DOOR_CONFLICT: "rc3_fact_door_conflict",
  FACT_OUTFIT_CONFLICT: "rc3_fact_outfit_conflict",
  FACT_SOURCE_UNAVAILABLE: "rc3_fact_source_unavailable",
  FACT_STALE: "rc3_fact_stale",
  FACT_PICTURE_NOT_APPROVED: "rc3_fact_picture_not_approved",
  FACT_REFERENCE_NOT_APPROVED: "rc3_fact_reference_not_approved",
  FACT_REFERENCE_UNTRACED: "rc3_fact_reference_untraced",
  FACT_SHEET_NOT_STEP3_CARD: "rc3_fact_sheet_not_step3_card",
  FACT_SHEET_OTHER_VERSION: "rc3_fact_sheet_other_version",
  FACT_KEYFRAME_UNCHECKED: "rc3_fact_keyframe_unchecked",
  FACT_KEYFRAME_STALE: "rc3_fact_keyframe_stale",
  FACT_PICTURE_CHANGED: "rc3_fact_picture_changed",
  FACT_PROP_DRESSING_UNLINKED: "rc3_fact_prop_dressing",
  FACT_DOOR_UNCONFIRMED: "rc3_fact_door_unconfirmed",
  FACT_OUTFIT_LATER: "rc3_fact_outfit_later",
  FACT_ANCHOR_LEFT_OUT: "rc3_fact_anchor_left_out",
  FACT_PLACE_LAYOUT_UNAPPROVED: "rc3_fact_layout_note",
  FACT_OBJECT_DESIGN_MISSING: "rc3_fact_object_design_missing",
  FACT_HEIGHT_UNKNOWN: "rc3_fact_height_unknown",
  // The Direction's own checks, in the words its page uses
  FACT_VIEWPOINT_MISSING: "rc4_fact_viewpoint_title",
  FACT_VIEWPOINT_UNKNOWN: "rc4_fact_viewpoint_unknown_title",
  FACT_VIEWPOINT_CONFLICT: "rc4_fact_viewpoint_conflict_title",
  FACT_FIRST_MOMENT: "rc4_fact_first_moment_title",
  FACT_OBJECT_CONFLICT: "rc4_fact_object_title",
  // Slice 4: the render contract
  RC_OBJECT_REFERENCE_MISSING: "rc3_contract_object_reference_missing",
  RC_OBJECT_REFERENCE_STALE: "rc3_contract_object_reference_stale",
  RC_REFERENCE_BUDGET: "rc3_contract_reference_budget",
  RC_KEYFRAME_UNCOMPILED: "rc3_contract_keyframe_uncompiled",
  RC_KEYFRAME_STALE: "rc3_contract_keyframe_stale",
  RC_CONTRACT_UNAVAILABLE: "rc3_contract_unavailable",
  RC_PROSE_CAMERA: "rc3_contract_prose_removed",
  RC_PROSE_NOT_IN_VIEW: "rc3_contract_prose_removed",
  RC_PROSE_ORIENTATION: "rc3_contract_prose_removed",
  RC_PROSE_FINISH: "rc3_contract_prose_removed",
  RC_PROSE_LOOK: "rc3_contract_prose_removed",
  RC_UNAPPROVED_BLOCK: "rc3_contract_unapproved_block",
  RC_DESIGN_NOT_SHOWN: "rc3_contract_design_not_shown",
  RC_NO_STORY: "rc3_contract_no_story",
  // Slice 5: a clip waits for a keyframe that passed its hard fact checks
  VF_KEYFRAME_FAILED: "rc3_facts_keyframe_failed",
  VF_KEYFRAME_UNCHECKED: "rc3_facts_keyframe_unchecked",
  // A rule about the shot itself that stops its keyframe (``rc3_keyframe_start``)
  background_binding: "rc3_keyframes_reason_background",
  shot_input_changed: "rc3_keyframes_reason_direction_changed",
  staging_stale: "rc3_keyframes_reason_staging",
};

/** Slice 4: a held frame whose own storyboard text (05) contradicts the corrected Direction or the approved facts can be
 * written again from the Direction. */
export const RECOMPILE_CODES = new Set(["FACT_FIRST_MOMENT", "FACT_DOOR_CONFLICT", "FACT_OBJECT_CONFLICT"]);

export function textHeldAtStep5(gate: Rc3FactGate | null | undefined): boolean {
  return (gate?.tasks ?? []).some((t) => t.level === "hold" && t.step === "step5" && RECOMPILE_CODES.has(t.code));
}

/** What one press on its Step 3 card settles: the row opens that card. */
const APPROVE_HERE: Record<string, true> = { FACT_PLACE_NOT_APPROVED: true, FACT_CAST_NOT_APPROVED: true, FACT_PROP_NOT_APPROVED: true };

const STEP_WORDS: Record<string, TranslationKey> = {
  step2: "rc3_fact_step_script",
  step3: "rc3_fact_step_characters_places",
  step4: "rc3_fact_step_direction",
  step5: "rc3_fact_step_storyboard",
};

interface FactGateTasksProps {
  gate: Rc3FactGate | null | undefined;
  onOpenShot?: (shotId: string) => void;
}

export function FactGateTasks({ gate, onOpenShot }: FactGateTasksProps) {
  const { t } = useLanguage();
  const tasks = gate?.tasks ?? [];
  if (tasks.length === 0) return null;
  const holds = tasks.filter((task) => task.level === "hold");
  const notes = tasks.filter((task) => task.level !== "hold");
  return (
    <section className="space-y-2" data-testid="fact-gate-tasks">
      <h4 className="font-bold text-ink">{t("rc3_fact_tasks_title")}</h4>
      <p className="text-sm text-ink-muted">{t(holds.length > 0 ? "rc3_fact_tasks_hint" : "rc3_fact_tasks_notes_only")}</p>
      <ul className="space-y-2">
        {holds.map((task) => (
          <TaskRow key={`${task.code}:${task.subject}`} task={task} onOpenShot={onOpenShot} />
        ))}
      </ul>
      {notes.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-ink-muted">{t("rc3_fact_notes_title")}</summary>
          <ul className="mt-2 space-y-2">
            {notes.map((task) => (
              <TaskRow key={`${task.code}:${task.subject}`} task={task} onOpenShot={onOpenShot} />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function TaskRow({ task, onOpenShot }: { task: Rc3FactGateTask; onOpenShot?: (shotId: string) => void }) {
  const { t } = useLanguage();
  const hold = task.level === "hold";
  return (
    <li className="rounded-md border border-line p-2" data-testid="fact-gate-task" data-level={task.level}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${hold ? "border border-status-failed/40 text-status-failed" : "border border-line text-ink-muted"}`}>
          {t(hold ? "rc3_fact_level_hold" : "rc3_fact_level_note")}
        </span>
        <span className="font-semibold text-ink">{t(FACT_WORDS[task.code] ?? "rc3_fact_other")}</span>
        {task.name && <span className="text-ink">· {task.name}</span>}
      </div>
      <p className="mt-1 text-sm text-ink">
        {t("rc3_fact_fix_at")} <strong>{t(STEP_WORDS[task.step] ?? "rc3_fact_step_other")}</strong>
        {APPROVE_HERE[task.code] && task.subject && (
          <button
            type="button"
            onClick={() => requestFix({ stage: 41, id: `sheet:${task.subject.replace(/^(CHAR|BG|ITEM):/, "")}` })}
            className="ml-2 inline-flex items-center gap-1 rounded-full border border-status-draft/40 bg-status-draft/10 px-2.5 py-0.5 text-xs font-medium text-ink transition-colors hover:border-status-draft hover:bg-status-draft/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          >
            {t("rc3_src_approve")}
            <ArrowRight aria-hidden className="size-3" />
          </button>
        )}
      </p>
      {task.shots.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1 text-sm">
          <span className="text-ink-muted">{t("rc3_fact_shots")}</span>
          {task.shots.map((shotId) =>
            onOpenShot ? (
              <button key={shotId} type="button" className="rounded border border-line px-1.5 text-ink hover:bg-white/[0.06]"
                onClick={() => onOpenShot(shotId)}>
                {shotLabel(t, shotId)}
              </button>
            ) : (
              <span key={shotId} className="rounded border border-line px-1.5 text-ink">{shotLabel(t, shotId)}</span>
            )
          )}
        </div>
      )}
      <TechnicalDetails label={t("rc3_fact_technical")}>{`${task.code} · ${task.subject} · ${task.message}`}</TechnicalDetails>
    </li>
  );
}
