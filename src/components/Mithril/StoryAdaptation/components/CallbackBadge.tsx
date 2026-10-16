"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { AdaptedScene } from "../../services/firestore/types";

interface CallbackBadgeProps {
  /** The scene this badge sits on. */
  scene: Pick<AdaptedScene, "sceneUid">;
  /** `callbackTargets(scenes)` of the live scene list: callback scene uid -> earlier target uid. */
  targets: Map<string, string>;
  /** Scenes in the same list, to name the target in the tooltip. */
  scenes: Pick<AdaptedScene, "sceneUid" | "sceneTitle">[];
}

/** #949: a scene whose clip deliberately returns to an earlier scene. The order check treats it as
 *  marked, so the PD must see the marker. Renders nothing for any other scene. */
export function CallbackBadge({ scene, targets, scenes }: CallbackBadgeProps) {
  const { t } = useLanguage();
  const targetUid = scene.sceneUid ? targets.get(scene.sceneUid) : undefined;
  if (!targetUid) return null;
  const targetIndex = scenes.findIndex((s) => s.sceneUid === targetUid);
  const targetName = scenes[targetIndex]?.sceneTitle || `${targetIndex + 1}`;
  return (
    <span
      title={t("story_adaptation_callback_title").replace("{scene}", `${targetIndex + 1}. ${targetName}`)}
      className="inline-flex items-center rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold tracking-wide text-indigo-700 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300"
    >
      {t("story_adaptation_callback")}
    </span>
  );
}
