"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { DirectionAnalysis } from "../../services/firestore/types";
import type { PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import PromptReadingBadge from "../../shared/PromptReadingBadge";
import { formatFinalShot } from "../../StoryAdaptation/utils/finalShotText";
import { ArchetypeBadge } from "./ArchetypeBadge";

interface DirectionAnalysisPanelProps {
  directionAnalysis: DirectionAnalysis;
  videoPrompt?: string;
  /** #804 reading-layer translation, shared per-table by the caller. */
  readTranslation: PromptReadingTranslation;
  /** Table-level "show originals" toggle — always renders raw English when true. */
  showOriginals: boolean;
}

// Backend field identifiers, not UI copy — deliberately untranslated so the label
// matches the storyboard field it comes from.
const VARIANT_LABELS: Record<string, string> = {
  A: "attention_device",
  B: "attention_action",
  C: "attention_expression",
  D: "attention_mood",
};

/** Renders `text` translated to Korean when active, with a hover marker to reveal the English original. Read-only — never persisted. */
function TranslatedField({
  text,
  readTranslation,
  showOriginals,
  className,
}: {
  text: string;
  readTranslation: PromptReadingTranslation;
  showOriginals: boolean;
  className?: string;
}) {
  const readActive = readTranslation.active && !showOriginals;
  const display = readActive
    ? readTranslation.getDisplay(text, null)
    : { text, isTranslated: false, isLoading: false };

  return (
    <div
      ref={(el) => readTranslation.registerNode(el, text, "video")}
    >
      <p className={className}>{display.text}</p>
      {display.isTranslated && (
        <div className="mt-0.5">
          <PromptReadingBadge englishText={text} />
        </div>
      )}
    </div>
  );
}

export function DirectionAnalysisPanel({ directionAnalysis, videoPrompt, readTranslation, showOriginals }: DirectionAnalysisPanelProps) {
  const { t, language } = useLanguage();
  const [open, setOpen] = useState(false);
  const finalShot = formatFinalShot(directionAnalysis.finalShot, language === "ko" ? "ko" : "en", t);
  // A beat clip's prompt carries no shot size, so these descriptions never reach the video model (#969).
  const descriptionsAreArchive = (directionAnalysis.beats?.length ?? 0) > 0;

  const styleMoodReadActive = readTranslation.active && !showOriginals;
  const styleMoodDisplay = styleMoodReadActive
    ? readTranslation.getDisplay(directionAnalysis.styleMood, null)
    : { text: directionAnalysis.styleMood, isTranslated: false, isLoading: false };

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
        <span
          className="truncate text-gray-600 dark:text-gray-300"
          ref={(el) => readTranslation.registerNode(el, directionAnalysis.styleMood, "video")}
        >
          {styleMoodDisplay.text}
        </span>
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

          <div className="text-xs text-gray-500 dark:text-gray-400">
            {finalShot ? (
              <>
                <div className="grid grid-cols-2 gap-2">
                  {finalShot.shot && (
                    <span>
                      {t("direction_final_shot")}: <strong className="text-gray-800 dark:text-gray-200">{finalShot.shot}</strong>
                    </span>
                  )}
                  {finalShot.camera && (
                    <span>
                      {t("direction_final_camera")}: <strong className="text-gray-800 dark:text-gray-200">{finalShot.camera}</strong>
                    </span>
                  )}
                </div>
                {finalShot.source && <p className="mt-0.5">({finalShot.source})</p>}
              </>
            ) : (
              <p>
                {t("direction_final_shot")}: {t("direction_final_shot_not_decided")}
              </p>
            )}
          </div>

          <div className="space-y-2">
            {descriptionsAreArchive && variants.some(({ desc }) => desc) && (
              <p className="text-xs italic text-gray-500 dark:text-gray-400">{t("direction_archive_description_note")}</p>
            )}
            {variants.map(({ key, desc }) => desc ? (
              <div key={key}>
                <p className="mb-0.5 text-xs font-semibold text-gray-500 dark:text-gray-400">
                  {t("direction_analysis_dynamic")} {key} <span className="font-normal">({VARIANT_LABELS[key]})</span>
                </p>
                <TranslatedField
                  text={desc}
                  readTranslation={readTranslation}
                  showOriginals={showOriginals}
                  className="text-xs leading-relaxed text-gray-700 dark:text-gray-300"
                />
              </div>
            ) : null)}
          </div>

          <div>
            <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_static_description")}</p>
            <TranslatedField
              text={directionAnalysis.staticDescription}
              readTranslation={readTranslation}
              showOriginals={showOriginals}
              className="text-xs leading-relaxed text-gray-600 dark:text-gray-400"
            />
          </div>

          {directionAnalysis.narrativeAction && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_narrative_action")}</p>
              <TranslatedField
                text={directionAnalysis.narrativeAction}
                readTranslation={readTranslation}
                showOriginals={showOriginals}
                className="text-xs leading-relaxed text-gray-600 dark:text-gray-400"
              />
            </div>
          )}

          {directionAnalysis.lightingNotes && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_lighting")}</p>
              <TranslatedField
                text={directionAnalysis.lightingNotes}
                readTranslation={readTranslation}
                showOriginals={showOriginals}
                className="text-xs leading-relaxed text-gray-600 dark:text-gray-400"
              />
            </div>
          )}

          {directionAnalysis.negativeConstraints && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">{t("direction_analysis_avoid")}</p>
              <TranslatedField
                text={directionAnalysis.negativeConstraints}
                readTranslation={readTranslation}
                showOriginals={showOriginals}
                className="text-xs text-gray-600 dark:text-gray-400"
              />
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
