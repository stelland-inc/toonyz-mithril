"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { AdaptedScene, DirectionType } from "../../services/firestore/types";

const DIRECTION_TYPE_LABEL_KEYS: Record<DirectionType, TranslationKey> = {
  emotional: "story_adaptation_direction_type_emotional",
  action: "story_adaptation_direction_type_action",
  psychological: "story_adaptation_direction_type_psychological",
  default: "story_adaptation_direction_type_default",
};

const BASE = "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide";
const PLAIN = "border-gray-200 bg-gray-50 text-gray-600 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300";
const BORROWED = "border-fuchsia-200 bg-fuchsia-50 text-fuchsia-700 dark:border-fuchsia-900 dark:bg-fuchsia-950/60 dark:text-fuchsia-300";

/** #921: which direction-rule set directs the scene; marked when it differs from the work's. */
export function DirectionTypeBadge({ scene }: { scene: Pick<AdaptedScene, "directionType" | "directionTypeBorrowed"> }) {
  const { t } = useLanguage();
  const type = scene.directionType;
  const labelKey = type ? DIRECTION_TYPE_LABEL_KEYS[type] : undefined;
  if (!labelKey) return null;
  const borrowed = scene.directionTypeBorrowed === true;
  return (
    <span
      title={borrowed ? t("story_adaptation_direction_type_borrowed_title") : t("story_adaptation_direction_type_title")}
      className={`${BASE} ${borrowed ? BORROWED : PLAIN}`}
    >
      {t(labelKey)}
      {borrowed && <span aria-hidden className="text-[9px] leading-none">↗</span>}
    </span>
  );
}
