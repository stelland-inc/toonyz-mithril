"use client";

import type { AdaptedScene, ImportanceRanking } from "../../services/firestore/types";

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
  const { reasoning, importance } = scene;
  if (!reasoning) return null;

  const inputCls =
    "w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-800 outline-none transition focus:border-[#619CD1] focus:ring-1 focus:ring-[#619CD1]/30 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200";
  const labelCls = "block text-[10px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500 mb-0.5";

  return (
    <div className="rounded-md border border-violet-200 bg-violet-50/60 p-3 dark:border-violet-900 dark:bg-violet-950/30 space-y-2">
      <div className="flex items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-violet-600 dark:text-violet-400">
          Reasoning
        </span>
        <span className="rounded-full border border-violet-200 bg-white px-1.5 py-0.5 text-[10px] font-medium text-violet-700 dark:border-violet-800 dark:bg-violet-950 dark:text-violet-300">
          {formatEnumLabel(reasoning.narrativeFunction)}
        </span>
        {typeof reasoning.confidence === "number" && (
          <span className="text-[10px] text-gray-400 dark:text-gray-600">
            {Math.round(reasoning.confidence * 100)}% confidence
          </span>
        )}
      </div>

      {/* Read-only: sceneGoal, emotionalArc, audienceMustNotice */}
      <div className="space-y-1 text-xs text-gray-700 dark:text-gray-300">
        <p><span className="font-semibold text-gray-500 dark:text-gray-500">Goal: </span>{reasoning.sceneGoal}</p>
        <p>
          <span className="font-semibold text-gray-500 dark:text-gray-500">Arc: </span>
          {reasoning.emotionalArc.from} → {reasoning.emotionalArc.to}
        </p>
        <p><span className="font-semibold text-gray-500 dark:text-gray-500">Must notice: </span>{reasoning.audienceMustNotice}</p>
        {reasoning.audienceQuestion && (
          <p><span className="font-semibold text-gray-500 dark:text-gray-500">Question: </span>{reasoning.audienceQuestion}</p>
        )}
      </div>

      {/* Editable: importance.primaryFocus / .ignore */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 border-t border-dashed border-violet-200 dark:border-violet-900 pt-2">
        <div>
          <label className={labelCls}>Primary Focus</label>
          <input
            type="text"
            className={inputCls}
            value={importance?.primaryFocus ?? ""}
            placeholder="Who/what the audience must see..."
            disabled={!onUpdateImportance}
            onChange={(e) => onUpdateImportance?.({ primaryFocus: e.target.value })}
            onBlur={(e) => onUpdateImportance?.({ primaryFocus: e.target.value })}
          />
        </div>
        <div>
          <label className={labelCls}>Ignore</label>
          <input
            type="text"
            className={inputCls}
            value={(importance?.ignore ?? []).join(", ")}
            placeholder="e.g. background, props"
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
