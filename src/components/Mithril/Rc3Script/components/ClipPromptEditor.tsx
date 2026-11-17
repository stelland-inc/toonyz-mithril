"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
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
        <li key={code} className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-700 dark:bg-red-900/40 dark:text-red-300">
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
    <div className="space-y-3">
      <label className="block text-xs font-bold text-gray-600 dark:text-gray-400">
        {t("rc3_video_prompt_label")}
        <textarea
          aria-label={t("rc3_video_prompt_label")}
          className="mt-1 w-full rounded border border-gray-300 p-2 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
          rows={6}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </label>

      <label className="block text-xs font-bold text-gray-600 dark:text-gray-400">
        {t("rc3_video_prompt_reason")}
        <input
          aria-label={t("rc3_video_prompt_reason")}
          className="mt-1 w-full rounded border border-gray-300 p-1 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>

      <div className="flex gap-2">
        <Button className="h-auto gap-2 px-3 py-1 text-sm" onClick={handleSave} disabled={edit.pending}>
          {edit.pending && <Loader2 className="h-3 w-3 animate-spin" />}
          {edit.pending ? t("rc3_video_prompt_saving") : t("rc3_video_prompt_save")}
        </Button>
        <Button
          variant="outline"
          className="h-auto px-3 py-1 text-sm"
          onClick={() => {
            edit.clearError();
            onClose();
          }}
          disabled={edit.pending}
        >
          {t("rc3_video_prompt_cancel")}
        </Button>
      </div>
    </div>
  );
}

/** What the model first wrote for a shot, when it differs from the prompt now. */
export function ClipPromptOriginal({ plan, shotId }: { plan: Rc3VideoPlan; shotId: string }) {
  const { t } = useLanguage();
  if (!promptDiffersFromModel(plan, shotId)) return null;
  const original = modelPrompt(plan, shotId);
  return (
    <details className="text-xs text-gray-600 dark:text-gray-400">
      <summary className="cursor-pointer">{t("rc3_video_prompt_original")}</summary>
      <p className="whitespace-pre-wrap">{original}</p>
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
    <section className="space-y-1">
      <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_video_prompt_log")}</h5>
      {edits.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">{t("rc3_video_prompt_log_empty")}</p>
      ) : (
        <ul className="space-y-1 text-sm text-gray-700 dark:text-gray-300">
          {[...edits].reverse().map((edit, index) => (
            <li key={`${edit.newRevision}-${edit.shotId}-${index}`}>
              {logLine(t, edit)}
              {edit.reason ? (
                <span className="text-gray-500"> · {interpolate(t("rc3_video_prompt_log_reason"), { reason: edit.reason })}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
