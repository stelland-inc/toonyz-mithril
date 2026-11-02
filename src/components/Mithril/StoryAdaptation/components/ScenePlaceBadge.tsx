"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";

interface Props {
  /** Only the two states that need attention get a badge. */
  state: "outside" | "none";
  /** Display name of the scene's place, used in the tooltip of an `outside` scene. */
  place?: string;
}

/** #970: on a scene set in a place the source does not support, or in no place. Warn-only: approval
 *  is not blocked. The tooltip says what to do next. */
export function ScenePlaceBadge({ state, place }: Props) {
  const { t } = useLanguage();
  const title =
    state === "outside"
      ? interpolate(t("story_adaptation_place_outside_title"), { place: place ?? "" })
      : t("story_adaptation_place_none_title");
  return (
    <span
      title={title}
      className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-400"
    >
      {state === "outside" ? t("story_adaptation_place_outside") : t("story_adaptation_place_none")}
    </span>
  );
}
