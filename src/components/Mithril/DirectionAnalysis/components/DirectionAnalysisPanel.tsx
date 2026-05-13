"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import type { DirectionAnalysis } from "../../services/firestore/types";
import { ArchetypeBadge } from "./ArchetypeBadge";

interface DirectionAnalysisPanelProps {
  directionAnalysis: DirectionAnalysis;
  soraVideoPrompt: string;
  veoVideoPrompt: string;
}

export function DirectionAnalysisPanel({
  directionAnalysis,
  veoVideoPrompt,
}: DirectionAnalysisPanelProps) {
  const [open, setOpen] = useState(false);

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
              Category: <strong className="text-gray-800 dark:text-gray-200">{directionAnalysis.archetypeCategory}</strong>
            </span>
            <span>
              Archetype: <strong className="text-gray-800 dark:text-gray-200">{directionAnalysis.sceneArchetype}</strong>
            </span>
          </div>

          <div>
            <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">Dynamic Description</p>
            <p className="text-xs leading-relaxed text-gray-700 dark:text-gray-300">{directionAnalysis.dynamicDescription}</p>
          </div>

          <div>
            <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">Static Description</p>
            <p className="text-xs leading-relaxed text-gray-600 dark:text-gray-400">{directionAnalysis.staticDescription}</p>
          </div>

          {directionAnalysis.audioNotes && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">Audio Notes</p>
              <p className="text-xs text-gray-600 dark:text-gray-400">{directionAnalysis.audioNotes}</p>
            </div>
          )}

          {veoVideoPrompt && (
            <div>
              <p className="mb-1 text-xs font-semibold text-gray-500 dark:text-gray-400">Veo Prompt</p>
              <p className="rounded bg-gray-100 px-2 py-1.5 font-mono text-xs leading-relaxed text-gray-700 dark:bg-gray-800 dark:text-gray-300">{veoVideoPrompt}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
