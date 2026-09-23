"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { AdaptedScene, ImportanceRanking } from "../../services/firestore/types";
import { Input } from "@/components/shadcnUI/Input";

interface SceneReasoningPanelProps {
  scene: AdaptedScene;
  onUpdateImportance?: (patch: Partial<ImportanceRanking>) => void;
}

function formatEnumLabel(value: string): string {
  return value.replace(/_/g, " ");
}

/** Read-only reasoning (transparency: what drove the direction goal) + editable
 *  importance (re-feeds RS-3 directionGoal + downstream storyboard on edit).
 *  Renders nothing when the scene has no `reasoning` (RS-2 fail-open case). */
export function SceneReasoningPanel({ scene, onUpdateImportance }: SceneReasoningPanelProps) {
  // Called before the fail-open early return — hooks must not be conditional.
  const { t } = useLanguage();
  const { reasoning, importance } = scene;
  if (!reasoning) return null;

  const inputCls =
    "h-auto w-full rounded border-gray-300 bg-white px-2 py-1 !text-xs text-gray-800 focus-visible:border-[#619CD1] focus-visible:ring-1 focus-visible:ring-[#619CD1]/30 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200";
  const labelCls = "block text-[10px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500 mb-0.5";

  return (
    <div className="rounded-md border border-violet-200 bg-violet-50/60 p-3 dark:border-violet-900 dark:bg-violet-950/30 space-y-2">
      <div className="flex items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-violet-600 dark:text-violet-400">
          {t("story_adaptation_reasoning")}
        </span>
        <span className="rounded-full border border-violet-200 bg-white px-1.5 py-0.5 text-[10px] font-medium text-violet-700 dark:border-violet-800 dark:bg-violet-950 dark:text-violet-300">
          {formatEnumLabel(reasoning.narrativeFunction)}
        </span>
        {typeof reasoning.confidence === "number" && (
          <span className="text-[10px] text-gray-400 dark:text-gray-600">
            {Math.round(reasoning.confidence * 100)}% {t("story_adaptation_reasoning_confidence")}
          </span>
        )}
      </div>

      {/* Read-only: sceneGoal, emotionalArc, audienceMustNotice */}
      <div className="space-y-1 text-xs text-gray-700 dark:text-gray-300">
        <p><span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_reasoning_goal")}</span>{reasoning.sceneGoal}</p>
        <p>
          <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_reasoning_arc")}</span>
          {reasoning.emotionalArc.from} → {reasoning.emotionalArc.to}
        </p>
        <p><span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_reasoning_must_notice")}</span>{reasoning.audienceMustNotice}</p>
        {reasoning.audienceQuestion && (
          <p><span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_reasoning_question")}</span>{reasoning.audienceQuestion}</p>
        )}
      </div>

      {/* Editable: importance.primaryFocus / .ignore */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 border-t border-dashed border-violet-200 dark:border-violet-900 pt-2">
        <div>
          <label className={labelCls}>{t("story_adaptation_reasoning_primary_focus")}</label>
          <Input
            type="text"
            className={inputCls}
            value={importance?.primaryFocus ?? ""}
            placeholder={t("story_adaptation_reasoning_primary_focus_placeholder")}
            disabled={!onUpdateImportance}
            onChange={(e) => onUpdateImportance?.({ primaryFocus: e.target.value })}
            onBlur={(e) => onUpdateImportance?.({ primaryFocus: e.target.value })}
          />
        </div>
        <div>
          <label className={labelCls}>{t("story_adaptation_reasoning_ignore")}</label>
          <Input
            type="text"
            className={inputCls}
            value={(importance?.ignore ?? []).join(", ")}
            placeholder={t("story_adaptation_reasoning_ignore_placeholder")}
            disabled={!onUpdateImportance}
            onChange={(e) =>
              onUpdateImportance?.({ ignore: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })
            }
            onBlur={(e) =>
              onUpdateImportance?.({ ignore: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })
            }
          />
        </div>
      </div>
    </div>
  );
}
