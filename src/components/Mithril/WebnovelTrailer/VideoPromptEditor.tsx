"use client";

import { useMemo, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Textarea } from "@/components/shadcnUI/Textarea";
import type { TranslationKey } from "@/lib/i18n";
import {
  VIDEO_PROMPT_FIELD_ORDER,
  composeVideoPrompt,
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
};

const FIELD_HINT_KEYS: Record<VideoPromptFieldKey, TranslationKey> = {
  action: "vpe_action_hint",
  camera: "vpe_camera_hint",
  angle: "vpe_angle_hint",
  characters: "vpe_characters_hint",
  dialogue: "vpe_dialogue_hint",
  style: "vpe_style_hint",
  direction: "vpe_direction_hint",
};

interface Props {
  /** The prompt as shown (the Korean reading when one is on screen). */
  value: string;
  disabled?: boolean;
  /** Called with the rebuilt prompt whenever a field changes. */
  onChange: (next: string) => void;
  onFocus?: () => void;
  onBlur?: () => void;
  /** Characters in this clip, read from the storyboard; shown in the field until the director types their own. */
  detectedCharacters?: string[];
  /** The clip's dialogue from the storyboard, offered as a placeholder for the dialogue field. */
  dialogueHint?: string;
  placeholder?: string;
}

/**
 * The video prompt as plain fields (action, camera, angle, characters, dialogue, style, direction) instead of
 * the raw "Action: ... Camera: ..." text. Editing a field rewrites the prompt behind it; "원문 보기" switches to
 * the raw text for anyone who wants it.
 */
export function VideoPromptEditor({ value, disabled, onChange, onFocus, onBlur, detectedCharacters = [], dialogueHint, placeholder }: Props) {
  const { t } = useLanguage();
  const [raw, setRaw] = useState(false);
  const parsed = useMemo(() => parseVideoPrompt(value), [value]);

  const update = (key: VideoPromptFieldKey, next: string) => {
    // A prompt without labels is one block of text: editing it as the action keeps it that way, so a plain
    // prompt only gets labels once the director fills in another field.
    if (!parsed.labelled && key === "action") {
      onChange(next);
      return;
    }
    onChange(composeVideoPrompt({ ...parsed.fields, [key]: next }, { lead: parsed.lead, lang: parsed.lang }));
  };

  const shown = (key: VideoPromptFieldKey): string => {
    if (key === "characters" && !parsed.fields.characters) return detectedCharacters.join(", ");
    return parsed.fields[key];
  };

  return (
    <div className="flex flex-1 min-h-0 flex-col gap-2">
      <div className="flex justify-end">
        <button
          type="button"
          onClick={() => setRaw((v) => !v)}
          className="text-[10px] text-gray-500 transition-colors hover:text-gray-300"
        >
          {raw ? t("vpe_show_fields") : t("vpe_show_raw")}
        </button>
      </div>

      {raw ? (
        <Textarea
          className="w-full flex-1 min-h-[200px] bg-gray-950 border-gray-700 rounded p-2.5 !text-sm text-gray-300 focus-visible:ring-1 focus-visible:ring-[#619CD1] resize-vertical"
          value={value}
          disabled={disabled}
          onFocus={onFocus}
          onBlur={onBlur}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
        />
      ) : (
        <div className="flex flex-col gap-2.5 overflow-y-auto">
          {VIDEO_PROMPT_FIELD_ORDER.map((key) => (
            <label key={key} className="flex flex-col gap-1">
              <span className="text-[11px] font-semibold text-gray-400">{t(FIELD_LABEL_KEYS[key])}</span>
              <Textarea
                rows={key === "action" || key === "direction" ? 3 : 2}
                className="w-full bg-gray-950 border-gray-700 rounded p-2 !text-sm text-gray-200 focus-visible:ring-1 focus-visible:ring-[#619CD1] resize-y"
                value={shown(key)}
                disabled={disabled}
                onFocus={onFocus}
                onBlur={onBlur}
                onChange={(e) => update(key, e.target.value)}
                placeholder={key === "dialogue" && dialogueHint ? dialogueHint : t(FIELD_HINT_KEYS[key])}
              />
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
