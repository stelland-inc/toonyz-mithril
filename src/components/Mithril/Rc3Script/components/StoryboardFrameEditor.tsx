"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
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
};

/** The codes of a failed save, shown under the frame they belong to (null = whole storyboard). */
export function StoryboardEditErrors({ edit, shotId }: { edit: Rc3StoryboardEditApi; shotId: string | null }) {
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

  return (
    <div className="space-y-3">
      {FRAME_TEXT_FIELDS.map(({ field, label }) => (
        <label key={field} className="block text-xs font-bold text-gray-600 dark:text-gray-400">
          {t(label)}
          <textarea
            aria-label={t(label)}
            className="mt-1 w-full rounded border border-gray-300 p-2 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
            rows={3}
            value={text[field]}
            onChange={(e) => setText((prev) => ({ ...prev, [field]: e.target.value }))}
          />
        </label>
      ))}

      <label className="block text-xs font-bold text-gray-600 dark:text-gray-400">
        {t("rc3_storyboard_edit_reason")}
        <input
          aria-label={t("rc3_storyboard_edit_reason")}
          className="mt-1 w-full rounded border border-gray-300 p-1 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>

      <div className="flex gap-2">
        <Button className="h-auto gap-2 px-3 py-1 text-sm" onClick={handleSave} disabled={edit.pending}>
          {edit.pending && <Loader2 className="h-3 w-3 animate-spin" />}
          {edit.pending ? t("rc3_storyboard_edit_saving") : t("rc3_storyboard_edit_save")}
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
          {t("rc3_storyboard_edit_cancel")}
        </Button>
      </div>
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
    <details className="text-xs text-gray-600 dark:text-gray-400">
      <summary className="cursor-pointer">{t("rc3_storyboard_edit_original")}</summary>
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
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
    <section className="space-y-1">
      <h5 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_storyboard_edit_log")}</h5>
      {edits.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">{t("rc3_storyboard_edit_log_empty")}</p>
      ) : (
        <ul className="space-y-1 text-sm text-gray-700 dark:text-gray-300">
          {[...edits].reverse().map((edit, index) => (
            <li key={`${edit.newDigest}-${index}`}>
              {logLine(t, edit)}
              {edit.reason ? (
                <span className="text-gray-500"> · {interpolate(t("rc3_storyboard_edit_log_reason"), { reason: edit.reason })}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
