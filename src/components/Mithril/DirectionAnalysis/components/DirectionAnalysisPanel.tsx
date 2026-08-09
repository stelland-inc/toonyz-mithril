"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { DirectionAnalysis } from "../../services/firestore/types";
import { ArchetypeBadge } from "./ArchetypeBadge";

interface DirectionAnalysisPanelProps {
  directionAnalysis: DirectionAnalysis;
  videoPrompt?: string;
}

// Backend field identifiers, not UI copy — deliberately untranslated so the label
// matches the storyboard field it comes from.
const VARIANT_LABELS: Record<string, string> = {
  A: "attention_device",
  B: "attention_action",
  C: "attention_expression",
  D: "attention_mood",
};

export function DirectionAnalysisPanel({ directionAnalysis, videoPrompt }: DirectionAnalysisPanelProps) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);

  const variants = [
    { key: "A", desc: directionAnalysis.dynamicDescriptionA || directionAnalysis.dynamicDescription || "" },
    { key: "B", desc: directionAnalysis.dynamicDescriptionB || "" },
    { key: "C", desc: directionAnalysis.dynamicDescriptionC || "" },
    { key: "D", desc: directionAnalysis.dynamicDescriptionD || "" },
  ];

  return (
    <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-gray-700">
      <button
        className="flex w-full items-center gap-2 bg-gray-50 px-3 py-2 text-left text-sm transition-colors hover:bg-gray-100 dark:bg-gray-800 dark:hover:bg-gray-700"
        onClick={() => setOpen(!open)}
      >
        {open ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-gray-500" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-gray-500" />}
        <ArchetypeBadge archetype={directionAnalysis.sceneArchetype} />
        <span className="truncate text-gray-600 dark:text-gray-300">{directionAnalysis.styleMood}</span>
      </button>

      {open && (
        <div className="space-y-3 p-3 text-sm">
          <div className="grid grid-cols-2 gap-2 text-xs text-gray-500 dark:text-gray-400">
            <span>
              {t("direction_analysis_category")}<strong className="text-gray-800 dark:text-gray-200">{directionAnalysis.archetypeCategory}</strong>
            </span>
            <span>
              {t("direction_analysis_archetype")}<strong className="text-gray-800 dark:text-gray-200">{directionAnalysis.sceneArchetype}</strong>
            </span>
          </div>

          <div className="space-y-2">
            {variants.map(({ key, desc }) => desc ? (
              <div key={key}>
                <p className="mb-0.5 text-xs font-semibold text-gray-500 dark:text-gray-400">
                  {t("direction_analysis_dynamic")} {key} <span className="font-normal">({VARIANT_LABELS[key]})</span>
                </p>
                <p className="text-xs leading-relaxed text-gray-700 dark:text-gray-300">{desc}</p>
              </div>
            ) : null)}
          </div>

          <div>
            <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_static_description")}</p>
            <p className="text-xs leading-relaxed text-gray-600 dark:text-gray-400">{directionAnalysis.staticDescription}</p>
          </div>

          {directionAnalysis.lightingNotes && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_lighting")}</p>
              <p className="text-xs leading-relaxed text-gray-600 dark:text-gray-400">{directionAnalysis.lightingNotes}</p>
            </div>
          )}

          {directionAnalysis.negativeConstraints && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_avoid")}</p>
              <p className="text-xs text-gray-600 dark:text-gray-400">{directionAnalysis.negativeConstraints}</p>
            </div>
          )}

          {directionAnalysis.audioNotes && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_audio_notes")}</p>
              <p className="text-xs text-gray-600 dark:text-gray-400">{directionAnalysis.audioNotes}</p>
            </div>
          )}

          {videoPrompt && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_video_prompt_a")}</p>
              <p className="rounded bg-gray-100 px-2 py-1.5 font-mono text-xs leading-relaxed text-gray-700 dark:bg-gray-800 dark:text-gray-300">{videoPrompt}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
