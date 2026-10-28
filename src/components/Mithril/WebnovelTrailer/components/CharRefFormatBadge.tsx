"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { CHAR_REF_FORMAT_LABEL_KEYS } from "../../StoryAdaptation/CharRefFormatControl";
import type { CharacterRefFormat } from "../../services/firestore/types";

/** Admin-only chip showing which character reference format a clip was made with (#978). Temporary. */
export function CharRefFormatBadge({ isAdmin, format }: { isAdmin: boolean; format: CharacterRefFormat | undefined }) {
  const { t } = useLanguage();
  if (!isAdmin) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-gray-600 bg-gray-800 px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap text-gray-300">
      {t("video_gen_char_ref_made_with")}: {t(CHAR_REF_FORMAT_LABEL_KEYS[format ?? "default"])}
    </span>
  );
}
