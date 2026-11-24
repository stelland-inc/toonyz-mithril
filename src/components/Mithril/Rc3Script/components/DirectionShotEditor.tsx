"use client";

import { useState } from "react";
import { Wand2 } from "lucide-react";
import { Button, Checkbox, Field, Input, Textarea, cn } from "@/ui";
import { FieldGroup, FormActions, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type {
  Rc3Acting,
  Rc3Direction,
  Rc3DirectionEdit,
  Rc3Shot,
  Rc3ShotTextField,
} from "../../services/firestore/types";
import type { Rc3DirectionEditFields, useRc3DirectionEdit } from "../hooks/useRc3DirectionEdit";
import { autoLinkedAssetIds, sheetImageUrl } from "../utils/direction";
import { shotRuleLabel } from "../utils/directionReading";
import { shotLabel } from "../utils/shotLabels";

/**
 * Shot editor for a ready, current RC3 direction (#996). One shot at a time: the seven text
 * fields, one textarea per acting instruction (actor and beat stay read-only), and the shot's
 * sheets. The backend checks every save; a failed check shows its codes on the shot and
 * nothing is written. The direction subscription brings the saved shot back.
 */

export type Rc3DirectionEditApi = ReturnType<typeof useRc3DirectionEdit>;

export const TEXT_FIELDS: Array<{ field: Rc3ShotTextField; label: TranslationKey }> = [
  { field: "purpose", label: "rc3_direction_shot_purpose" },
  { field: "entry_state", label: "rc3_direction_edit_entry_state" },
  { field: "exit_state", label: "rc3_direction_edit_exit_state" },
  { field: "camera_movement", label: "rc3_direction_shot_camera" },
  { field: "focus", label: "rc3_direction_shot_focus" },
  { field: "composition", label: "rc3_direction_shot_composition" },
  { field: "audio_intent", label: "rc3_direction_shot_audio" },
];

const FIELD_LABELS = Object.fromEntries(TEXT_FIELDS.map((f) => [f.field, f.label])) as Record<
  Rc3ShotTextField,
  TranslationKey
>;

export const ERROR_KEYS: Record<string, TranslationKey> = {
  empty_text: "rc3_direction_edit_error_empty_text",
  acting_locked: "rc3_direction_edit_error_acting_locked",
  asset_unknown: "rc3_direction_edit_error_asset_unknown",
  unknown_field: "rc3_direction_edit_error_unknown_field",
  nothing_to_change: "rc3_direction_edit_error_nothing_to_change",
  no_model_direction: "rc3_direction_edit_error_no_model_direction",
  check_failed: "rc3_direction_edit_error_check_failed",
  direction_changed: "rc3_direction_edit_error_direction_changed",
  script_changed: "rc3_direction_edit_error_script_changed",
  sheets_changed: "rc3_direction_edit_error_sheets_changed",
  direction_not_editable: "rc3_direction_edit_error_direction_not_editable",
  direction_busy: "rc3_direction_edit_error_direction_busy",
  direction_not_found: "rc3_direction_edit_error_direction_not_found",
  shot_not_found: "rc3_direction_edit_error_shot_not_found",
  edit_limit: "rc3_direction_edit_error_edit_limit",
  network_error: "rc3_direction_edit_error_network_error",
  edit_failed: "rc3_direction_edit_error_edit_failed",
};

/**
 * The codes of a failed save, shown under the shot they belong to (null = whole direction). A refused check
 * (`check_failed`) says first that nothing was saved, then each problem the edit would add in plain words; Step 4's
 * shot rules (one framing, text policy) say what to change (fix B1). A code with no sentence stays as it is, in mono.
 */
export function DirectionEditErrors({ edit, shotId }: { edit: Rc3DirectionEditApi; shotId: string | null }) {
  const { t } = useLanguage();
  if (edit.errorShotId !== shotId || edit.errorCodes.length === 0) return null;
  const checkCodes = edit.errorCode === "check_failed" && !edit.errorCodes.includes("check_failed");
  return (
    <div className="space-y-1.5" role="alert">
      {checkCodes && <p className="text-xs font-medium text-status-failed">{t("rc3_direction_edit_error_check_failed")}</p>}
      <ul className="flex flex-wrap gap-2">
        {edit.errorCodes.map((code) => {
          const plain = ERROR_KEYS[code] ? t(ERROR_KEYS[code]) : shotRuleLabel(t, code, "edit");
          return (
            <li
              key={code}
              title={plain && !ERROR_KEYS[code] ? code : undefined}
              className="rounded-full border border-status-failed/30 bg-status-failed/10 px-2.5 py-1 text-xs text-status-failed"
            >
              {plain ?? <span className="font-mono">{code}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

interface DirectionShotEditorProps {
  shot: Rc3Shot;
  direction: Rc3Direction;
  edit: Rc3DirectionEditApi;
  onClose: () => void;
  /** The character's readable name for an actor ref; the ref itself when absent. */
  actorName?: (ref: string) => string;
  /** A sheet's readable name (a sheet named by its id shows the story's name). */
  readableName?: (value: string) => string;
}

const KIND_KEYS: Record<string, TranslationKey> = {
  character: "rc3_kind_character",
  background: "rc3_kind_background",
  prop: "rc3_kind_prop",
};

export function DirectionShotEditor({ shot, direction, edit, onClose, actorName, readableName }: DirectionShotEditorProps) {
  const { t } = useLanguage();
  const [text, setText] = useState<Record<Rc3ShotTextField, string>>(
    () => Object.fromEntries(TEXT_FIELDS.map(({ field }) => [field, shot[field]])) as Record<Rc3ShotTextField, string>
  );
  const [instructions, setInstructions] = useState<string[]>(() => shot.acting.map((a) => a.instruction));
  const [assetIds, setAssetIds] = useState<string[]>(shot.asset_ids);
  const [reason, setReason] = useState("");

  const auto = autoLinkedAssetIds(direction, shot.shot_id);
  // Checked sheets first, in the PD's order; the rest follow in the snapshot's order.
  const assets = direction.assets;
  const ordered = [
    ...assetIds.flatMap((id) => assets.filter((a) => a.asset_id === id)),
    ...assets.filter((a) => !assetIds.includes(a.asset_id)),
  ];

  const toggleAsset = (assetId: string) =>
    setAssetIds((ids) => (ids.includes(assetId) ? ids.filter((id) => id !== assetId) : [...ids, assetId]));

  const handleSave = async () => {
    const fields: Rc3DirectionEditFields = {};
    for (const { field } of TEXT_FIELDS) if (text[field] !== shot[field]) fields[field] = text[field];
    if (instructions.some((instruction, i) => instruction !== shot.acting[i].instruction)) {
      fields.acting = shot.acting.map(
        (entry, i): Rc3Acting => ({ beat_id: entry.beat_id, actor_ref: entry.actor_ref, instruction: instructions[i] })
      );
    }
    if (JSON.stringify(assetIds) !== JSON.stringify(shot.asset_ids)) fields.asset_ids = assetIds;
    if (Object.keys(fields).length === 0) {
      onClose();
      return;
    }
    const result = await edit.save(shot.shot_id, fields, reason.trim() || undefined);
    if (result.success) onClose();
  };

  const dirty =
    TEXT_FIELDS.some(({ field }) => text[field] !== shot[field]) ||
    instructions.some((instruction, i) => instruction !== shot.acting[i].instruction) ||
    JSON.stringify(assetIds) !== JSON.stringify(shot.asset_ids);

  const textField = (field: Rc3ShotTextField, label: TranslationKey, wide = false) => (
    <Field key={field} label={t(label)} className={cn(wide && "md:col-span-2")}>
      <Textarea
        autoGrow
        maxRows={10}
        aria-label={t(label)}
        rows={2}
        className="px-3.5 py-2.5 text-small"
        value={text[field]}
        onChange={(e) => setText((prev) => ({ ...prev, [field]: e.target.value }))}
      />
    </Field>
  );

  return (
    <div className="space-y-7">
      <FieldGroup title={t("rc3_direction_group_moment")}>
        <div className="grid gap-4 md:grid-cols-2">
          {textField("purpose", "rc3_direction_shot_purpose", true)}
          {textField("entry_state", "rc3_direction_edit_entry_state")}
          {textField("exit_state", "rc3_direction_edit_exit_state")}
        </div>
      </FieldGroup>

      <FieldGroup title={t("rc3_direction_group_camera")}>
        <div className="grid gap-4 md:grid-cols-2">
          {textField("camera_movement", "rc3_direction_shot_camera")}
          {textField("focus", "rc3_direction_shot_focus")}
          {textField("composition", "rc3_direction_shot_composition", true)}
          {textField("audio_intent", "rc3_direction_shot_audio", true)}
        </div>
      </FieldGroup>

      {shot.acting.length > 0 && (
        <FieldGroup title={t("rc3_direction_shot_acting")}>
          <div className="space-y-4">
            {shot.acting.map((entry, i) => {
              const label = interpolate(t("rc3_direction_edit_acting_for"), {
                actor: entry.actor_ref,
                beat: entry.beat_id,
              });
              const name = actorName?.(entry.actor_ref) ?? entry.actor_ref;
              return (
                <Field
                  key={`${entry.beat_id}|${entry.actor_ref}`}
                  label={
                    <span className="inline-flex items-center gap-2">
                      <span className="font-semibold text-brand-strong">{name}</span>
                      <span className="font-label text-xs text-ink-muted">{entry.beat_id}</span>
                    </span>
                  }
                >
                  <Textarea
                    autoGrow
                    maxRows={8}
                    aria-label={label}
                    rows={2}
                    className="px-3.5 py-2.5 text-small"
                    value={instructions[i]}
                    onChange={(e) =>
                      setInstructions((prev) => prev.map((value, j) => (j === i ? e.target.value : value)))
                    }
                  />
                </Field>
              );
            })}
          </div>
        </FieldGroup>
      )}

      <fieldset className="space-y-4">
        <legend className="sr-only">{t("rc3_direction_shot_assets")}</legend>
        <FieldGroup title={t("rc3_direction_shot_assets")}>
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
            {ordered.map((asset) => {
              const source = direction.assetSources[asset.asset_id];
              const url = sheetImageUrl(source?.imageRef);
              const name = source?.name ?? asset.entity_ref;
              const checked = assetIds.includes(asset.asset_id);
              return (
                <li key={asset.asset_id}>
                  <label
                    title={asset.asset_id}
                    className={cn(
                      "group relative flex h-full cursor-pointer flex-col overflow-hidden rounded-2xl border bg-black/20 transition-[border-color,box-shadow,background-color] duration-200",
                      checked
                        ? "border-brand-strong/60 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.18)]"
                        : "border-line opacity-80 hover:border-line-strong hover:opacity-100"
                    )}
                  >
                    <span className="relative flex aspect-[4/3] items-center justify-center bg-black/40">
                      {url && (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={url} alt="" loading="lazy" className="h-full w-full object-cover" />
                      )}
                      <Checkbox
                        aria-label={name}
                        checked={checked}
                        onChange={() => toggleAsset(asset.asset_id)}
                        wrapperClassName="absolute left-2.5 top-2.5 rounded-[6px] shadow-[0_2px_8px_rgb(0_0_0/0.5)]"
                      />
                      {auto.includes(asset.asset_id) && (
                        <span className="absolute right-2 top-2 rounded-full bg-black/60 px-2 py-0.5 text-[10px] font-semibold text-ink backdrop-blur">
                          {t("rc3_direction_edit_assets_auto")}
                        </span>
                      )}
                    </span>
                    <span className="flex min-w-0 flex-col gap-0.5 px-3 py-2">
                      <span className="truncate text-xs font-medium text-ink">{readableName ? readableName(name) : name}</span>
                      <span className="text-xs text-ink-muted">{KIND_KEYS[asset.kind] ? t(KIND_KEYS[asset.kind]) : asset.kind}</span>
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
          <Button variant="ghost" size="sm" className="-ml-2" onClick={() => setAssetIds(auto)}>
            <Wand2 aria-hidden />
            {t("rc3_direction_edit_assets_use_auto")}
          </Button>
        </FieldGroup>
      </fieldset>

      <Field label={t("rc3_direction_edit_reason")}>
        <Input
          aria-label={t("rc3_direction_edit_reason")}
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
          {t("rc3_direction_edit_cancel")}
        </Button>
        <Button size="sm" onClick={handleSave} loading={edit.pending}>
          {edit.pending ? t("rc3_direction_edit_saving") : t("rc3_direction_edit_save")}
        </Button>
      </FormActions>
    </div>
  );
}

/** What the model first wrote for a shot, for the fields that differ now. */
export function DirectionOriginal({ direction, shotId }: { direction: Rc3Direction; shotId: string }) {
  const { t } = useLanguage();
  const model = direction.modelDirection?.shots.find((s) => s.shot_id === shotId);
  const live = direction.direction?.shots.find((s) => s.shot_id === shotId);
  if (!model || !live) return null;

  const lines: string[] = [];
  for (const { field } of TEXT_FIELDS) {
    if (model[field] !== live[field]) {
      lines.push(interpolate(t("rc3_direction_edit_original_value"), { label: t(FIELD_LABELS[field]), text: model[field] }));
    }
  }
  model.acting.forEach((entry, i) => {
    if (entry.instruction !== live.acting[i]?.instruction) {
      lines.push(
        interpolate(t("rc3_direction_edit_original_value"), {
          label: interpolate(t("rc3_direction_edit_acting_for"), { actor: entry.actor_ref, beat: entry.beat_id }),
          text: entry.instruction,
        })
      );
    }
  });
  if (JSON.stringify(model.asset_ids) !== JSON.stringify(live.asset_ids)) {
    lines.push(interpolate(t("rc3_direction_edit_assets_original_ids"), { ids: model.asset_ids.join(", ") || "-" }));
  }
  if (lines.length === 0) return null;

  return (
    <details className="text-sm leading-relaxed text-ink-muted">
      <summary className="inline-flex min-h-7 cursor-pointer items-center rounded outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60">{t("rc3_direction_edit_original")}</summary>
      {lines.map((line) => (
        <p key={line} className="mt-1.5">
          {line}
        </p>
      ))}
    </details>
  );
}

function logLine(t: (key: TranslationKey) => string, edit: Rc3DirectionEdit): string {
  const name = edit.by?.name ?? "";
  const shot = edit.shotId ? shotLabel(t, edit.shotId) : "";
  if (edit.kind === "reset_all") return interpolate(t("rc3_direction_edit_log_reset_all"), { name });
  if (edit.kind === "reset_shot") return interpolate(t("rc3_direction_edit_log_reset_shot"), { name, shot });
  if (edit.field === "acting") {
    return interpolate(t("rc3_direction_edit_log_acting"), { name, shot, key: edit.actingKey ?? "" });
  }
  if (edit.field === "asset_ids") return interpolate(t("rc3_direction_edit_log_assets"), { name, shot });
  const field = edit.field ? t(FIELD_LABELS[edit.field]) : "";
  return interpolate(t("rc3_direction_edit_log_field"), { name, shot, field });
}

/** Append-only edit log, newest first. */
export function DirectionEditLog({ edits }: { edits: Rc3DirectionEdit[] }) {
  const { t } = useLanguage();
  return (
    <section className="space-y-1">
      <h5 className="text-sm font-bold text-ink-muted">{t("rc3_direction_edit_log")}</h5>
      {edits.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("rc3_direction_edit_log_empty")}</p>
      ) : (
        <ul className="space-y-1 text-sm text-ink-muted">
          {[...edits].reverse().map((edit, index) => (
            <li key={`${edit.newDigest}-${index}`}>
              {logLine(t, edit)}
              {edit.reason ? (
                <span className="text-ink-muted"> · {interpolate(t("rc3_direction_edit_log_reason"), { reason: edit.reason })}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
