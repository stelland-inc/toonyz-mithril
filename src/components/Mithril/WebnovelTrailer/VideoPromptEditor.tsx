"use client";

import { useMemo, useState } from "react";
import { Pencil } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/shadcnUI/Dialog";
import type { TranslationKey } from "@/lib/i18n";
import {
  composeVideoPrompt,
  fieldOrderFor,
  parseVideoPrompt,
  type VideoPromptFieldKey,
} from "./utils/videoPromptFields";

const FIELD_LABEL_KEYS: Record<VideoPromptFieldKey, TranslationKey> = {
  action: "vpe_action",
  camera: "vpe_camera",
  angle: "vpe_angle",
  characters: "vpe_characters",
  dialogue: "vpe_dialogue",
  style: "vpe_style",
  direction: "vpe_direction",
  light: "vpe_light",
  avoid: "vpe_avoid",
};

const FIELD_HINT_KEYS: Record<VideoPromptFieldKey, TranslationKey> = {
  action: "vpe_action_hint",
  camera: "vpe_camera_hint",
  angle: "vpe_angle_hint",
  characters: "vpe_characters_hint",
  dialogue: "vpe_dialogue_hint",
  style: "vpe_style_hint",
  direction: "vpe_direction_hint",
  light: "vpe_light_hint",
  avoid: "vpe_avoid_hint",
};

interface Props {
  /** The prompt as shown (the Korean reading when one is on screen). */
  value: string;
  disabled?: boolean;
  /** Called with the rebuilt prompt whenever a field changes. */
  onChange: (next: string) => void;
  /** The edit window opened / closed: one edit session per visit, not per keystroke or field. */
  onFocus?: () => void;
  onBlur?: () => void;
  /** Characters in this clip, read from the storyboard; shown until the director types their own. */
  detectedCharacters?: string[];
  /** The clip's dialogue from the storyboard, offered as a placeholder for the dialogue field. */
  dialogueHint?: string;
  placeholder?: string;
}

/**
 * The video prompt for people: a short read-only summary (action, camera, angle, characters, dialogue, style,
 * direction) instead of the raw "Action: ... Camera: ..." text. Clicking the summary opens a window where the
 * fields (or the raw prompt) can be edited; editing a field rewrites the prompt behind it.
 */
export function VideoPromptEditor({ value, disabled, onChange, onFocus, onBlur, detectedCharacters = [], dialogueHint, placeholder }: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [raw, setRaw] = useState(false);
  const parsed = useMemo(() => parseVideoPrompt(value), [value]);

  const shown = (key: VideoPromptFieldKey): string => {
    if (key === "characters" && !parsed.fields.characters) return detectedCharacters.join(", ");
    return parsed.fields[key] ?? "";
  };

  const update = (key: VideoPromptFieldKey, next: string) => {
    // A prompt without labels is one block of text: editing it as the action keeps it that way, so a plain
    // prompt only gets labels once the director fills in another field.
    if (!parsed.labelled && key === "action") {
      onChange(next);
      return;
    }
    onChange(composeVideoPrompt({ ...parsed.fields, [key]: next }, { lead: parsed.lead, lang: parsed.lang, format: parsed.format }));
  };

  const openEditor = () => {
    if (disabled) return;
    setOpen(true);
    onFocus?.();
  };
  const closeEditor = () => {
    setOpen(false);
    onBlur?.();
  };

  // Beat prompts (#923) show the setting, the beats, Light and Avoid as fields of their own.
  const fieldOrder = fieldOrderFor(parsed.format);
  const filled = fieldOrder.filter((key) => shown(key).trim());

  return (
    <>
      <button
        type="button"
        onClick={openEditor}
        disabled={disabled}
        title={t("vpe_click_to_edit")}
        className="group flex w-full min-h-[120px] flex-1 flex-col gap-1.5 rounded border border-gray-700 bg-gray-950 p-2.5 text-left transition-colors hover:border-[#619CD1]/60 disabled:opacity-60"
      >
        {filled.length === 0 ? (
          <span className="text-sm text-gray-500">{placeholder || t("vpe_empty")}</span>
        ) : (
          filled.map((key) => (
            <span key={key} className="flex gap-2 text-[13px] leading-snug">
              <span className="w-[4.5rem] shrink-0 text-gray-500">{t(FIELD_LABEL_KEYS[key])}</span>
              <span className="min-w-0 flex-1 line-clamp-2 text-gray-200">{shown(key)}</span>
            </span>
          ))
        )}
        <span className="mt-auto flex items-center gap-1 pt-1 text-[11px] text-[#8DB9E3] opacity-70 group-hover:opacity-100">
          <Pencil className="h-3 w-3" />
          {t("vpe_click_to_edit")}
        </span>
      </button>

      <Dialog open={open} onOpenChange={(next) => (next ? openEditor() : closeEditor())}>
        <DialogContent
          showCloseButton
          closeOnOutsideClick
          overlayClassName="!bg-black/90 !bg-none !backdrop-blur-none"
          className="max-h-[80vh] max-w-lg overflow-y-auto border-white/10 bg-black p-5 text-white"
        >
          <DialogHeader>
            <DialogTitle>{t("vpe_dialog_title")}</DialogTitle>
          </DialogHeader>
          <div className="flex justify-end">
            <button type="button" onClick={() => setRaw((v) => !v)} className="text-xs text-gray-500 transition-colors hover:text-gray-300">
              {raw ? t("vpe_show_fields") : t("vpe_show_raw")}
            </button>
          </div>

          {raw ? (
            <Textarea
              className="min-h-[180px] w-full rounded border-gray-700 bg-gray-950 p-2.5 !text-sm text-gray-300 focus-visible:ring-1 focus-visible:ring-[#619CD1]"
              value={value}
              onChange={(e) => onChange(e.target.value)}
              placeholder={placeholder}
            />
          ) : (
            <div className="flex flex-col gap-3">
              {fieldOrder.map((key) => (
                <label key={key} className="flex flex-col gap-1">
                  <span className="text-xs font-semibold text-gray-400">{t(FIELD_LABEL_KEYS[key])}</span>
                  <Textarea
                    rows={key === "action" && parsed.format === "beats" ? 5 : key === "action" || key === "direction" ? 2 : 1}
                    className="w-full resize-y rounded border-gray-700 bg-gray-950 p-2 !text-sm text-gray-200 focus-visible:ring-1 focus-visible:ring-[#619CD1]"
                    value={shown(key)}
                    onChange={(e) => update(key, e.target.value)}
                    placeholder={key === "dialogue" && dialogueHint ? dialogueHint : t(FIELD_HINT_KEYS[key])}
                  />
                </label>
              ))}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
