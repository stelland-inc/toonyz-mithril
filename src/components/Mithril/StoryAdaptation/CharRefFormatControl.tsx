"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n/translations.generated";
import type { CharacterRefFormat } from "../services/firestore/types";

export const CHAR_REF_FORMAT_LABEL_KEYS: Record<CharacterRefFormat | "default", TranslationKey> = {
  default: "story_adaptation_char_ref_format_default",
  id_only: "story_adaptation_char_ref_format_id_only",
  id_appearance: "story_adaptation_char_ref_format_id_appearance",
};

interface CharRefFormatControlProps {
  isAdmin: boolean;
  /** The project setting; undefined is Default. */
  value: CharacterRefFormat | undefined;
  /** The format the selected part's storyboard scenes were stamped with; undefined is Default. */
  madeWith: CharacterRefFormat | undefined;
  /** False until the selected part has a storyboard, so a missing stamp isn't read as "Default". */
  hasStoryboard: boolean;
  disabled: boolean;
  onChange: (next: CharacterRefFormat | undefined) => void;
}

/** Admin-only selector for the character reference A/B switch (#978). Temporary. */
export function CharRefFormatControl({ isAdmin, value, madeWith, hasStoryboard, disabled, onChange }: CharRefFormatControlProps) {
  const { t } = useLanguage();
  if (!isAdmin) return null;

  const mismatch = hasStoryboard && value !== madeWith;

  return (
    <div className="flex flex-col items-center gap-1 text-sm">
      <div className="flex flex-wrap items-center justify-center gap-2">
        <label htmlFor="char-ref-format" className="font-medium text-gray-700 dark:text-gray-300">
          {t("story_adaptation_char_ref_format")}
        </label>
        <select
          id="char-ref-format"
          value={value ?? ""}
          disabled={disabled}
          onChange={(e) => onChange((e.target.value || undefined) as CharacterRefFormat | undefined)}
          className="rounded-lg border border-gray-300 bg-white p-2 text-sm text-gray-900 focus:border-[#619CD1] focus:outline-none focus:ring-[#619CD1] disabled:opacity-50 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200"
        >
          <option value="">{t(CHAR_REF_FORMAT_LABEL_KEYS.default)}</option>
          <option value="id_only">{t(CHAR_REF_FORMAT_LABEL_KEYS.id_only)}</option>
          <option value="id_appearance">{t(CHAR_REF_FORMAT_LABEL_KEYS.id_appearance)}</option>
        </select>
        {hasStoryboard && (
          <span className="text-xs text-gray-500 dark:text-gray-400">
            {t("story_adaptation_char_ref_format_made_with")}: {t(CHAR_REF_FORMAT_LABEL_KEYS[madeWith ?? "default"])}
          </span>
        )}
      </div>
      {mismatch && (
        <p className="text-xs text-amber-700 dark:text-amber-300">{t("story_adaptation_char_ref_format_mismatch_note")}</p>
      )}
    </div>
  );
}
