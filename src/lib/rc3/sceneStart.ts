/**
 * RC4 U-E4-8 (owner decisions T-1 to T-5, 2026-11-18): how a v4 scene starts, in plain words, from the mode its stamp
 * stores (`graph.stamp.reader.release`). Frontend only; a v1 scene, a missing stamp or an unknown mode shows nothing.
 */
import { ArrowRight, BookOpen, Clock, Sparkles, type LucideIcon } from "lucide-react";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3SceneGraphEntry } from "@/components/Mithril/services/firestore/types";

export type SceneStartMode = "none" | "positions" | "all" | "episode_none" | "episode_positions";

export const SCENE_START: Record<SceneStartMode, { title: TranslationKey; line: TranslationKey; icon: LucideIcon }> = {
  none: { title: "rc3_scene_start_none_title", line: "rc3_scene_start_none_line", icon: ArrowRight },
  positions: { title: "rc3_scene_start_positions_title", line: "rc3_scene_start_positions_line", icon: Clock },
  all: { title: "rc3_scene_start_all_title", line: "rc3_scene_start_all_line", icon: Sparkles },
  episode_none: { title: "rc3_scene_start_episode_none_title", line: "rc3_scene_start_episode_none_line", icon: BookOpen },
  episode_positions: {
    title: "rc3_scene_start_episode_positions_title",
    line: "rc3_scene_start_episode_positions_line",
    icon: BookOpen,
  },
};

/** The scene's start mode when its stamp names one of the five known modes; null otherwise (no guessing). */
export function sceneStartMode(entry: Pick<Rc3SceneGraphEntry, "graph"> | null | undefined): SceneStartMode | null {
  const release = entry?.graph?.stamp?.reader?.release;
  return typeof release === "string" && Object.prototype.hasOwnProperty.call(SCENE_START, release)
    ? (release as SceneStartMode)
    : null;
}
