"use client";

import { CheckCircle, Clock, Languages } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { usePromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import { DirectionAnalysisPanel } from "./DirectionAnalysisPanel";
import type { Scene } from "../../StoryboardGenerator/types";

interface DirectionAnalysisTableProps {
  scenes: Scene[];
  isCompleted: boolean;
  projectId: string | null;
}

export function DirectionAnalysisTable({ scenes, isCompleted, projectId }: DirectionAnalysisTableProps) {
  const { t } = useLanguage();
  const readTranslation = usePromptReadingTranslation(projectId);
  const [showOriginals, setShowOriginals] = useState(false);

  if (scenes.length === 0) {
    return (
      <p className="text-sm italic text-gray-500 dark:text-gray-400">
        {t("direction_analysis_table_empty")}
      </p>
    );
  }

  const allClips = scenes.flatMap((scene, sceneIndex) =>
    scene.clips.map((clip, clipIndex) => ({ scene, clip, sceneIndex, clipIndex }))
  );

  return (
    <div className="space-y-2">
      {readTranslation.active && (
        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => setShowOriginals((v) => !v)}
            className="flex items-center gap-1.5 text-sm text-[#619CD1] hover:text-[#4A84BA]"
          >
            <Languages className="w-4 h-4" />
            {showOriginals ? t("prompt_reading_show_translations") : t("prompt_reading_show_originals")}
          </button>
        </div>
      )}
      <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-800">
        <table className="w-full border-collapse text-sm">
          <thead className="bg-gray-50 dark:bg-gray-900/60">
            <tr>
              <th className="w-20 border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">{t("direction_analysis_table_scene")}</th>
              <th className="w-16 border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">{t("direction_analysis_table_clip")}</th>
              <th className="border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">{t("direction_analysis_table_story")}</th>
              <th className="w-80 border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">{t("direction_analysis_table_direction")}</th>
              <th className="w-14 border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">{t("direction_analysis_table_status")}</th>
            </tr>
          </thead>
          <tbody>
            {allClips.map(({ scene, clip, sceneIndex, clipIndex }) => {
              const hasAnalysis = !!clip.directionAnalysis;
              return (
                <tr key={`${sceneIndex}-${clipIndex}`} className="align-top hover:bg-gray-50/70 dark:hover:bg-gray-900/40">
                  <td className="border-b border-gray-200 px-3 py-2 text-xs text-gray-500 dark:border-gray-800 dark:text-gray-400">
                    {clipIndex === 0 ? (
                      <span className="font-semibold text-gray-900 dark:text-gray-100">{scene.sceneTitle}</span>
                    ) : null}
                  </td>
                  <td className="border-b border-gray-200 px-3 py-2 text-xs text-gray-500 dark:border-gray-800 dark:text-gray-400">{clipIndex + 1}</td>
                  <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                    <p className="line-clamp-3 text-xs leading-relaxed text-gray-700 dark:text-gray-300">{clip.story}</p>
                  </td>
                  <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                    {hasAnalysis ? (
                      <DirectionAnalysisPanel
                        directionAnalysis={clip.directionAnalysis!}
                        videoPrompt={clip.videoPrompt || ""}
                        readTranslation={readTranslation}
                        showOriginals={showOriginals}
                      />
                    ) : (
                      <span className="text-xs italic text-gray-400 dark:text-gray-500">
                        {isCompleted ? t("direction_analysis_no_result") : t("direction_analysis_pending")}
                      </span>
                    )}
                  </td>
                  <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                    {hasAnalysis ? (
                      <CheckCircle className="h-4 w-4 text-emerald-500" />
                    ) : (
                      <Clock className="h-4 w-4 text-gray-400" />
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
