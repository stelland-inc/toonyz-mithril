"use client";

import { useState } from "react";
import { Button, Field, Input, Textarea } from "@/ui";
import { FormActions, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type {
  Rc3FrameTextField,
  Rc3Storyboard,
  Rc3StoryboardEdit,
  Rc3StoryboardFrame,
} from "../../services/firestore/types";
import type { Rc3StoryboardEditFields, useRc3StoryboardEdit } from "../hooks/useRc3StoryboardEdit";

/**
 * Frame text editor for a ready, current RC3 storyboard (#997). One frame at a time: the two
 * text fields. `shot_id` and the frame's sheets stay read-only. The backend checks every
 * save; a failed check shows its codes on the frame and nothing is written. The storyboard
 * subscription brings the saved frame back.
 */

export type Rc3StoryboardEditApi = ReturnType<typeof useRc3StoryboardEdit>;

export const FRAME_TEXT_FIELDS: Array<{ field: Rc3FrameTextField; label: TranslationKey }> = [
  { field: "start_state", label: "rc3_storyboard_frame_start_state" },
  { field: "visual_instruction", label: "rc3_storyboard_frame_instruction" },
];

const FIELD_LABELS: Record<Rc3FrameTextField, TranslationKey> = {
  start_state: "rc3_storyboard_frame_start_state",
  visual_instruction: "rc3_storyboard_frame_instruction",
};

export const ERROR_KEYS: Record<string, TranslationKey> = {
  empty_text: "rc3_storyboard_edit_error_empty_text",
  unknown_field: "rc3_storyboard_edit_error_unknown_field",
  nothing_to_change: "rc3_storyboard_edit_error_nothing_to_change",
  no_model_storyboard: "rc3_storyboard_edit_error_no_model_storyboard",
  check_failed: "rc3_storyboard_edit_error_check_failed",
  storyboard_changed: "rc3_storyboard_edit_error_storyboard_changed",
  direction_changed: "rc3_storyboard_edit_error_direction_changed",
  script_changed: "rc3_storyboard_edit_error_script_changed",
  sheets_changed: "rc3_storyboard_edit_error_sheets_changed",
  storyboard_not_editable: "rc3_storyboard_edit_error_storyboard_not_editable",
  storyboard_busy: "rc3_storyboard_edit_error_storyboard_busy",
  storyboard_not_found: "rc3_storyboard_edit_error_storyboard_not_found",
  shot_not_found: "rc3_storyboard_edit_error_shot_not_found",
  edit_limit: "rc3_storyboard_edit_error_edit_limit",
  network_error: "rc3_storyboard_edit_error_network_error",
  edit_failed: "rc3_storyboard_edit_error_edit_failed",
  // Slice 4: the rewrite from the Direction
  recompile_needed: "rc3_storyboard_edit_error_recompile_needed",
  recompile_off: "rc3_storyboard_edit_error_recompile_off",
  recompile_unavailable: "rc3_storyboard_edit_error_recompile_unavailable",
};

/** The codes of a failed save, shown under the frame they belong to (null = whole storyboard). */
export function StoryboardEditErrors({ edit, shotId }: { edit: Rc3StoryboardEditApi; shotId: string | null }) {
  const { t } = useLanguage();
  if (edit.errorShotId !== shotId || edit.errorCodes.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-2" role="alert">
      {edit.errorCodes.map((code) => (
        <li key={code} className="rounded-full border border-status-failed/30 bg-status-failed/10 px-2.5 py-1 text-xs text-status-failed">
          {ERROR_KEYS[code] ? t(ERROR_KEYS[code]) : <span className="font-mono">{code}</span>}
        </li>
      ))}
    </ul>
  );
}

interface StoryboardFrameEditorProps {
  frame: Rc3StoryboardFrame;
  /** The PD's Korean originals for this frame (#1010 D6). The editor opens on them. */
  sourceKo?: { start_state?: string; visual_instruction?: string };
  edit: Rc3StoryboardEditApi;
  onClose: () => void;
}

export function StoryboardFrameEditor({ frame, sourceKo, edit, onClose }: StoryboardFrameEditorProps) {
  const { t } = useLanguage();
  // Open on what the PD wrote (Korean) if they edited in Korean, else on the stored text.
  const [initial] = useState<Record<Rc3FrameTextField, string>>({
    start_state: sourceKo?.start_state ?? frame.start_state,
    visual_instruction: sourceKo?.visual_instruction ?? frame.visual_instruction,
  });
  const [text, setText] = useState<Record<Rc3FrameTextField, string>>(initial);
  const [reason, setReason] = useState("");

  const handleSave = async () => {
    const fields: Rc3StoryboardEditFields = {};
    for (const { field } of FRAME_TEXT_FIELDS) if (text[field] !== initial[field]) fields[field] = text[field];
    if (Object.keys(fields).length === 0) {
      onClose();
      return;
    }
    const result = await edit.save(frame.shot_id, fields, reason.trim() || undefined);
    if (result.success) onClose();
  };

  const dirty = FRAME_TEXT_FIELDS.some(({ field }) => text[field] !== initial[field]);

  return (
    <div className="space-y-5 rounded-2xl border border-brand-strong/30 bg-white/[0.02] p-4 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.08)]">
      {FRAME_TEXT_FIELDS.map(({ field, label }) => (
        <Field key={field} label={t(label)}>
          <Textarea
            autoGrow
            maxRows={10}
            aria-label={t(label)}
            className="px-3.5 py-2.5 text-small"
            rows={3}
            value={text[field]}
            onChange={(e) => setText((prev) => ({ ...prev, [field]: e.target.value }))}
          />
        </Field>
      ))}

      <Field label={t("rc3_storyboard_edit_reason")}>
        <Input
          aria-label={t("rc3_storyboard_edit_reason")}
          className="h-10 px-3.5 text-small"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </Field>

      <FormActions status={dirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            edit.clearError();
            onClose();
          }}
          disabled={edit.pending}
        >
          {t("rc3_storyboard_edit_cancel")}
        </Button>
        <Button size="sm" onClick={handleSave} loading={edit.pending}>
          {edit.pending ? t("rc3_storyboard_edit_saving") : t("rc3_storyboard_edit_save")}
        </Button>
      </FormActions>
    </div>
  );
}

/** What the model first wrote for a frame, for the fields that differ now. */
export function StoryboardFrameOriginal({ storyboard, shotId }: { storyboard: Rc3Storyboard; shotId: string }) {
  const { t } = useLanguage();
  const model = storyboard.modelStoryboard?.frames.find((f) => f.shot_id === shotId);
  const live = storyboard.storyboard?.frames.find((f) => f.shot_id === shotId);
  if (!model || !live) return null;

  const lines = FRAME_TEXT_FIELDS.filter(({ field }) => model[field] !== live[field]).map(({ field }) =>
    interpolate(t("rc3_storyboard_edit_original_value"), { label: t(FIELD_LABELS[field]), text: model[field] })
  );
  if (lines.length === 0) return null;

  return (
    <details className="rounded-xl bg-white/[0.03] px-3.5 py-2.5 text-xs leading-relaxed text-ink-muted">
      <summary className="cursor-pointer select-none font-medium text-ink-subtle transition-colors hover:text-ink">
        {t("rc3_storyboard_edit_original")}
      </summary>
      <div className="mt-2 space-y-1">
        {lines.map((line) => (
          <p key={line}>{line}</p>
        ))}
      </div>
    </details>
  );
}

function logLine(t: (key: TranslationKey) => string, edit: Rc3StoryboardEdit): string {
  const name = edit.by?.name ?? "";
  const shot = edit.shotId ?? "";
  if (edit.kind === "reset_all") return interpolate(t("rc3_storyboard_edit_log_reset_all"), { name });
  if (edit.kind === "reset_shot") return interpolate(t("rc3_storyboard_edit_log_reset_shot"), { name, shot });
  const field = edit.field ? t(FIELD_LABELS[edit.field]) : "";
  return interpolate(t("rc3_storyboard_edit_log_field"), { name, shot, field });
}

/** Append-only edit log, newest first. */
export function StoryboardEditLog({ edits }: { edits: Rc3StoryboardEdit[] }) {
  const { t } = useLanguage();
  return (
    <section className="space-y-3">
      {/* The heading stays a direct sibling of the list (the hairline is a pseudo-element). */}
      <h5 className="flex items-center gap-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle after:h-px after:flex-1 after:bg-line after:content-['']">
        {t("rc3_storyboard_edit_log")}
      </h5>
      {edits.length === 0 ? (
        <p className="text-small text-ink-subtle">{t("rc3_storyboard_edit_log_empty")}</p>
      ) : (
        <ul className="divide-y divide-line overflow-clip rounded-2xl border border-line bg-white/[0.02] text-small text-ink-muted">
          {[...edits].reverse().map((edit, index) => (
            <li key={`${edit.newDigest}-${index}`} className="px-4 py-2.5">
              {logLine(t, edit)}
              {edit.reason ? (
                <span className="text-ink-subtle"> · {interpolate(t("rc3_storyboard_edit_log_reason"), { reason: edit.reason })}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
