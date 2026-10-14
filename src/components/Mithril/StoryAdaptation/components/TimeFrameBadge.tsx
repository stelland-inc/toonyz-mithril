"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { AdaptedScene } from "../../services/firestore/types";

type TimeFrame = NonNullable<AdaptedScene["timeFrame"]>;

const TIME_FRAME_LABEL_KEYS: Record<Exclude<TimeFrame, "present">, TranslationKey> = {
  earlier: "story_adaptation_time_frame_earlier",
  flashback: "story_adaptation_time_frame_flashback",
  dream: "story_adaptation_time_frame_dream",
  future: "story_adaptation_time_frame_future",
  imagined: "story_adaptation_time_frame_imagined",
};

const CLASSNAME =
  "border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300";

interface TimeFrameBadgeProps {
  scene: Pick<AdaptedScene, "timeFrame" | "timeLabel">;
}

/** Marks a scene that is not in the story's present, or that carries a time label. Renders
 *  nothing for an unmarked or plain `present` scene, so the common case adds no visual noise.
 *  A label alone still shows: the order audit counts it as a marker, so the PD must see it. */
export function TimeFrameBadge({ scene }: TimeFrameBadgeProps) {
  const { t } = useLanguage();
  const { timeFrame } = scene;
  const timeLabel = scene.timeLabel?.trim();
  const marked = Boolean(timeFrame && timeFrame !== "present");
  if (!marked && !timeLabel) return null;

  // An unknown frame (backend added one the UI has no key for) shows the raw value.
  const labelKey = marked ? TIME_FRAME_LABEL_KEYS[timeFrame as Exclude<TimeFrame, "present">] : undefined;
  const frameName = marked ? (labelKey ? t(labelKey) : String(timeFrame)) : null;
  // The viewer-facing wording (e.g. "5개월 전") wins; the frame name is the fallback.
  const label = timeLabel || frameName;

  return (
    <span
      title={frameName ? `${t("story_adaptation_time_frame_title")}: ${frameName}` : t("story_adaptation_time_frame_title")}
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide ${CLASSNAME}`}
    >
      {label}
    </span>
  );
}
