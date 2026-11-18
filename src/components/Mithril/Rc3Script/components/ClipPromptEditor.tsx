"use client";

import { useState } from "react";
import { Button, Field, Input, Textarea } from "@/ui";
import { FormActions, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3PromptEdit, Rc3VideoPlan } from "../../services/firestore/types";
import type { useRc3PromptEdit } from "../hooks/useRc3PromptEdit";
import { modelPrompt, promptDiffersFromModel } from "../utils/video";

/**
 * Clip prompt editor for a ready, current RC3 video plan (#998). One shot at a time: only the
 * prompt text. Length, references and shot ID stay read-only. The backend checks every save; a
 * failed check shows its codes on the shot and nothing is written. The plan subscription brings
 * the saved prompt back.
 */

export type Rc3PromptEditApi = ReturnType<typeof useRc3PromptEdit>;

export const ERROR_KEYS: Record<string, TranslationKey> = {
  empty_text: "rc3_video_prompt_error_empty_text",
  nothing_to_change: "rc3_video_prompt_error_nothing_to_change",
  no_model_generation: "rc3_video_prompt_error_no_model_generation",
  check_failed: "rc3_video_prompt_error_check_failed",
  plan_changed: "rc3_video_prompt_error_plan_changed",
  storyboard_changed: "rc3_video_prompt_error_storyboard_changed",
  direction_changed: "rc3_video_prompt_error_direction_changed",
  script_changed: "rc3_video_prompt_error_script_changed",
  sheets_changed: "rc3_video_prompt_error_sheets_changed",
  plan_not_editable: "rc3_video_prompt_error_plan_not_editable",
  plan_busy: "rc3_video_prompt_error_plan_busy",
  plan_not_found: "rc3_video_prompt_error_plan_not_found",
  shot_not_found: "rc3_video_prompt_error_shot_not_found",
  edit_limit: "rc3_video_prompt_error_edit_limit",
  network_error: "rc3_video_prompt_error_network_error",
  edit_failed: "rc3_video_prompt_error_edit_failed",
};

/** The codes of a failed save, shown under the shot they belong to (null = every shot). */
export function PromptEditErrors({ edit, shotId }: { edit: Rc3PromptEditApi; shotId: string | null }) {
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

interface ClipPromptEditorProps {
  shotId: string;
  prompt: string;
  edit: Rc3PromptEditApi;
  onClose: () => void;
}

export function ClipPromptEditor({ shotId, prompt, edit, onClose }: ClipPromptEditorProps) {
  const { t } = useLanguage();
  const [text, setText] = useState(prompt);
  const [reason, setReason] = useState("");

  const handleSave = async () => {
    if (text === prompt) {
      onClose();
      return;
    }
    const result = await edit.save(shotId, text, reason.trim() || undefined);
    if (result.success) onClose();
  };

  return (
    <div className="space-y-5 rounded-2xl border border-brand-strong/30 bg-white/[0.02] p-4 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.08)]">
      {/* The section heading right above names this box, so it carries its label for assistive tech only. */}
      <Textarea
        autoGrow
        maxRows={16}
        aria-label={t("rc3_video_prompt_label")}
        className="px-3.5 py-2.5 text-small"
        rows={6}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />

      <Field label={t("rc3_video_prompt_reason")}>
        <Input
          aria-label={t("rc3_video_prompt_reason")}
          className="h-10 px-3.5 text-small"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </Field>

      <FormActions status={text !== prompt ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            edit.clearError();
            onClose();
          }}
          disabled={edit.pending}
        >
          {t("rc3_video_prompt_cancel")}
        </Button>
        <Button size="sm" onClick={handleSave} loading={edit.pending}>
          {edit.pending ? t("rc3_video_prompt_saving") : t("rc3_video_prompt_save")}
        </Button>
      </FormActions>
    </div>
  );
}

/** What the model first wrote for a shot, when it differs from the prompt now. */
export function ClipPromptOriginal({ plan, shotId }: { plan: Rc3VideoPlan; shotId: string }) {
  const { t } = useLanguage();
  if (!promptDiffersFromModel(plan, shotId)) return null;
  const original = modelPrompt(plan, shotId);
  return (
    <details className="rounded-xl bg-white/[0.03] px-3.5 py-2.5 text-xs leading-relaxed text-ink-muted">
      <summary className="cursor-pointer select-none font-medium text-ink-subtle transition-colors hover:text-ink">
        {t("rc3_video_prompt_original")}
      </summary>
      <p className="mt-2 whitespace-pre-wrap">{original}</p>
    </details>
  );
}

function logLine(t: (key: TranslationKey) => string, edit: Rc3PromptEdit): string {
  const name = edit.by?.name ?? "";
  const shot = edit.shotId;
  if (edit.kind === "reset_all") return interpolate(t("rc3_video_prompt_log_reset_all"), { name, shot });
  if (edit.kind === "reset_shot") return interpolate(t("rc3_video_prompt_log_reset_shot"), { name, shot });
  if (edit.kind === "keep") return interpolate(t("rc3_video_prompt_log_keep"), { name, shot });
  return interpolate(t("rc3_video_prompt_log_edit"), { name, shot });
}

/** Append-only edit log, newest first. */
export function PromptEditLog({ edits }: { edits: Rc3PromptEdit[] }) {
  const { t } = useLanguage();
  return (
    <section className="space-y-3">
      <h5 className="flex items-center gap-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle after:h-px after:flex-1 after:bg-line after:content-['']">
        {t("rc3_video_prompt_log")}
      </h5>
      {edits.length === 0 ? (
        <p className="text-small text-ink-subtle">{t("rc3_video_prompt_log_empty")}</p>
      ) : (
        <ul className="divide-y divide-line overflow-clip rounded-2xl border border-line bg-white/[0.02] text-small text-ink-muted">
          {[...edits].reverse().map((edit, index) => (
            <li key={`${edit.newRevision}-${edit.shotId}-${index}`} className="px-4 py-2.5">
              {logLine(t, edit)}
              {edit.reason ? (
                <span className="text-ink-subtle"> · {interpolate(t("rc3_video_prompt_log_reason"), { reason: edit.reason })}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
