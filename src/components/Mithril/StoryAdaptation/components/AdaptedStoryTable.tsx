"use client";

import { HookTypeBadge } from "./HookTypeBadge";
import { DirectionArchetypeBadge } from "./DirectionArchetypeBadge";
import type { AdaptedScene } from "../../services/firestore/types";

interface AdaptedStoryTableProps {
  scenes: AdaptedScene[];
  onUpdateScene: (index: number, field: keyof AdaptedScene, value: string) => void;
}

export function AdaptedStoryTable({ scenes, onUpdateScene }: AdaptedStoryTableProps) {
  return (
    <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-800">
      <table className="w-full border-collapse text-sm">
        <thead className="bg-gray-50 dark:bg-gray-900/60">
          <tr>
            <th className="w-10 border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">#</th>
            <th className="min-w-[160px] border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Scene Title</th>
            <th className="w-36 border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Hook Type</th>
            <th className="min-w-[280px] border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Narrative Beat</th>
            <th className="w-24 border-b border-gray-200 px-3 py-2 text-center text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Clips</th>
            <th className="min-w-[160px] border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Characters</th>
            <th className="min-w-[200px] border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Key Dialogue</th>
            <th className="min-w-[160px] border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Direction</th>
            <th className="min-w-[220px] border-b border-gray-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-gray-600 dark:border-gray-800 dark:text-gray-400">Cinematic Approach</th>
          </tr>
        </thead>
        <tbody>
          {scenes.map((scene, index) => (
            <tr key={index} className="align-top hover:bg-gray-50/70 dark:hover:bg-gray-900/40">
              <td className="border-b border-gray-200 px-3 py-2 font-mono text-xs text-gray-500 dark:border-gray-800 dark:text-gray-400">{index + 1}</td>
              <td className="border-b border-gray-200 px-3 py-2 font-medium text-gray-900 dark:border-gray-800 dark:text-gray-100">{scene.sceneTitle}</td>
              <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                <HookTypeBadge hookType={scene.hookType} />
              </td>
              <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                <textarea
                  className="min-h-[72px] w-full resize-none rounded-md border border-gray-300 bg-white px-3 py-2 text-sm leading-snug text-gray-800 outline-none transition focus:border-[#619CD1] focus:ring-2 focus:ring-[#619CD1]/20 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
                  value={scene.narrativeBeat}
                  onChange={(e) => onUpdateScene(index, "narrativeBeat", e.target.value)}
                />
              </td>
              <td className="border-b border-gray-200 px-3 py-2 text-center font-mono text-sm text-gray-700 dark:border-gray-800 dark:text-gray-300">
                {scene.estimatedClipCount}
              </td>
              <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                <div className="flex flex-wrap gap-1">
                  {scene.charactersFeatured.map((character, characterIndex) => (
                    <span
                      key={characterIndex}
                      className="inline-flex items-center rounded-full border border-gray-300 bg-gray-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300"
                    >
                      {character}
                    </span>
                  ))}
                </div>
              </td>
              <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                <input
                  type="text"
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-800 outline-none transition focus:border-[#619CD1] focus:ring-2 focus:ring-[#619CD1]/20 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
                  value={scene.keyDialogue ?? ""}
                  placeholder="-"
                  onChange={(e) => onUpdateScene(index, "keyDialogue", e.target.value)}
                />
              </td>
              <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                {scene.directionArchetype && (
                  <DirectionArchetypeBadge archetype={scene.directionArchetype} />
                )}
                {scene.directionStyleMood && (
                  <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{scene.directionStyleMood}</p>
                )}
                {!scene.directionArchetype && !scene.directionStyleMood && (
                  <span className="text-xs text-gray-400 dark:text-gray-600">—</span>
                )}
              </td>
              <td className="border-b border-gray-200 px-3 py-2 dark:border-gray-800">
                <p className="text-xs leading-snug text-gray-700 dark:text-gray-300">
                  {scene.cinematicApproach ?? "—"}
                </p>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
