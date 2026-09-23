"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, BookOpen } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { RagReference } from "../../services/firestore/types";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";

interface RagProvenancePanelProps {
  references?: RagReference[];
  skipped?: boolean;
  idPrefix?: string;
}

export function RagProvenancePanel({ references, skipped, idPrefix = "" }: RagProvenancePanelProps) {
  const { t } = useLanguage();
  const [isExpanded, setIsExpanded] = useState(false);

  const hasReferences = !skipped && Array.isArray(references) && references.length > 0;

  // Empty / skip state — single muted, non-expandable line.
  if (!hasReferences) {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-gray-200 bg-gray-100 px-4 py-2.5 text-sm text-gray-500 dark:border-gray-800 dark:bg-gray-900/60 dark:text-gray-500">
        <BookOpen className="h-4 w-4 shrink-0" />
        <span>{t("story_adaptation_rag_skipped")}</span>
      </div>
    );
  }

  const refs = references as RagReference[];

  return (
    <Card className="rounded-lg border-gray-200 dark:border-gray-800 overflow-hidden p-0 gap-0">
      {/* Header */}
      <Button
        type="button"
        variant="ghost"
        className="h-auto w-full justify-start gap-3 rounded-none bg-gray-100 px-4 py-3 text-left font-normal hover:bg-gray-200 dark:bg-gray-900/60 dark:hover:bg-gray-900/80"
        onClick={() => setIsExpanded((prev) => !prev)}
      >
        <span className="shrink-0 text-gray-400 dark:text-gray-500">
          {isExpanded ? (
            <ChevronDown className="h-4 w-4" />
          ) : (
            <ChevronRight className="h-4 w-4" />
          )}
        </span>
        <BookOpen className="h-4 w-4 shrink-0 text-[#619CD1]" />
        <span className="flex-1 text-sm font-semibold text-gray-900 dark:text-gray-100">
          {t("story_adaptation_rag_grounded_prefix")} {refs.length}
          {t("story_adaptation_rag_grounded_suffix")}
        </span>
      </Button>

      {/* Reference rows */}
      {isExpanded && (
        <div className="space-y-2 bg-white px-4 py-3 dark:bg-gray-950/40">
          {refs.map((ref, index) => {
            const n = index + 1;
            return (
              <div
                key={n}
                id={`${idPrefix}rag-ref-${n}`}
                className="scroll-mt-24 rounded border border-gray-200 bg-gray-50 px-3 py-2.5 dark:border-gray-800 dark:bg-gray-800/60"
              >
                <div className="flex items-start gap-2">
                  <span className="shrink-0 rounded-full bg-[#619CD1]/15 px-2 py-0.5 text-[10px] font-semibold text-[#619CD1]">
                    {t("story_adaptation_rag_case")} {n}
                  </span>
                  <div className="flex-1 space-y-1 text-xs text-gray-700 dark:text-gray-300">
                    {ref.structureSlot && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_slot")}</span>
                        {ref.structureSlot}
                      </p>
                    )}
                    {ref.hookTypeEn && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_hook")}</span>
                        {ref.hookTypeEn}
                        {ref.hookDefinition ? ` — ${ref.hookDefinition}` : ""}
                      </p>
                    )}
                    {typeof ref.hookStrength === "number" && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_hook_strength")}</span>
                        {ref.hookStrength}/5
                      </p>
                    )}
                    {ref.adaptationAction && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_action")}</span>
                        {ref.adaptationAction}
                      </p>
                    )}
                    {ref.keyLine && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_key_line")}</span>
                        {ref.keyLine}
                      </p>
                    )}
                    {ref.transitionNote && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_transition")}</span>
                        {ref.transitionNote}
                      </p>
                    )}
                    {ref.mgSceneType && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_mg_scene_type")}</span>
                        {ref.mgSceneType}
                      </p>
                    )}
                    {ref.mgDirection && (
                      <p>
                        <span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_rag_mg_direction")}</span>
                        {ref.mgDirection}
                      </p>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
