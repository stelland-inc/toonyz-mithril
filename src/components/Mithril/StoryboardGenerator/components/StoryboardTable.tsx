"use client";

import React, { useState } from "react";
import { Image as ImageIcon, ChevronDown, ChevronUp, Languages } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { useMithril } from "../../MithrilContext";
import type { Scene, VoicePrompt, CharacterIdSummary } from "../types";
import { ALL_STYLE_IDS } from "@/lib/ai/directing-style/registry";
import { usePromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import ClipTableRow from "./ClipTableRow";
import { buildStoryboardColumns } from "./storyboardColumns";
import { Button } from "@/components/shadcnUI/Button";

interface StoryboardTableProps {
  data: Scene[];
  voicePrompts: VoicePrompt[];
  characterIdSummary?: CharacterIdSummary[];
  genre?: string;
  showTrailerColumns?: boolean;
}

export default function StoryboardTable({
  data,
  voicePrompts,
  characterIdSummary,
  genre,
  showTrailerColumns = false,
}: StoryboardTableProps) {
  const { language, dictionary, t } = useLanguage();
  const { updateClipPrompt, updateClipPromptSourceKo, getOriginalClipPrompt, updateSceneStyle, currentProjectId } = useMithril();
  const [showDetails, setShowDetails] = useState(false);
  const [showOriginals, setShowOriginals] = useState(false);
  const readTranslation = usePromptReadingTranslation(currentProjectId);

  const columns = buildStoryboardColumns({ dictionary, language, showTrailerColumns });
  const visibleColumns = columns.filter((c) => c.category === "basic" || showDetails);
  const clipHeaders = visibleColumns.map((c) => c.header);

  if (data.length === 0) {
    return (
      <div className="flex items-center justify-center h-64 bg-gray-50 dark:bg-gray-800/50 rounded-lg border-2 border-dashed border-gray-300 dark:border-gray-700">
        <div className="text-center text-gray-500 dark:text-gray-400">
          <ImageIcon className="mx-auto h-12 w-12 text-gray-400 dark:text-gray-500" />
          <h3 className="mt-2 text-sm font-semibold">
            {phrase(dictionary, "table_empty_title", language)}
          </h3>
          <p className="mt-1 text-sm">
            {phrase(dictionary, "table_empty_desc", language)}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end gap-4">
        {readTranslation.active && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => setShowOriginals((v) => !v)}
            className="h-auto p-0 gap-1.5 text-sm text-[#619CD1] hover:text-[#4A84BA] hover:bg-transparent"
          >
            <Languages className="w-4 h-4" />
            {showOriginals ? t("prompt_reading_show_translations") : t("prompt_reading_show_originals")}
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          onClick={() => setShowDetails((v) => !v)}
          className="h-auto p-0 gap-1.5 text-sm text-[#619CD1] hover:text-[#4A84BA] hover:bg-transparent"
        >
          {showDetails ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          {showDetails ? "Hide details" : "Show details"}
        </Button>
      </div>

      {/* Table */}
      <div className="overflow-auto max-h-[100vh] rounded-lg bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-700">
        {voicePrompts.length > 0 && (
          <details className="bg-gray-50 dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700 group">
            <summary className="p-4 cursor-pointer flex justify-between items-center hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors list-none">
              <div className="flex items-center space-x-2">
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  fill="none"
                  viewBox="0 0 24 24"
                  strokeWidth={2}
                  stroke="currentColor"
                  className="w-5 h-5 text-[#619CD1] group-open:rotate-180 transition-transform"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="m19.5 8.25-7.5 7.5-7.5-7.5"
                  />
                </svg>
                <h3 className="text-lg font-semibold text-gray-900 dark:text-gray-200">
                  {phrase(dictionary, "table_voice_prompts", language)} ({voicePrompts.length})
                </h3>
              </div>
            </summary>
            <div className="p-4 pt-0 space-y-4">
              <dl className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {voicePrompts.map((vp, index) => (
                  <div
                    key={index}
                    className="text-sm bg-white dark:bg-gray-900 p-3 rounded-md border border-gray-200 dark:border-gray-700 border-l-4 border-l-[#619CD1]"
                  >
                    <dt className="font-bold text-[#619CD1] mb-2">
                      {phrase(dictionary, "table_prompt", language)} {index + 1}
                    </dt>
                    <dd className="mb-2">
                      <span className="text-xs font-semibold text-gray-500 uppercase block mb-1">
                        {phrase(dictionary, "table_korean", language)}
                      </span>
                      <span className="text-gray-700 dark:text-gray-300 leading-relaxed">
                        {vp.promptKo}
                      </span>
                    </dd>
                    <dd>
                      <span className="text-xs font-semibold text-gray-500 uppercase block mb-1">
                        English
                      </span>
                      <span className="text-gray-700 dark:text-gray-300 leading-relaxed italic">
                        {vp.promptEn}
                      </span>
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </details>
        )}
        <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
          <thead className="bg-gray-100 dark:bg-gray-800 sticky top-0 z-10">
            <tr>
              {clipHeaders.map((header) => (
                <th
                  key={header}
                  scope="col"
                  className="px-4 py-3.5 text-left text-sm font-semibold text-gray-700 dark:text-gray-300 whitespace-nowrap"
                >
                  {header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200 dark:divide-gray-700 bg-white dark:bg-gray-900">
            {data.map((scene, sceneIndex) => (
              <React.Fragment key={`scene-${sceneIndex}`}>
                {/* Scene Header Row */}
                <tr className="bg-gray-200 dark:bg-gray-700 sticky top-[53px] z-10">
                  <td
                    colSpan={clipHeaders.length}
                    className="px-4 py-3"
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-lg font-bold text-gray-900 dark:text-gray-100">
                        {phrase(dictionary, "table_scene", language)} {sceneIndex + 1}: {scene.sceneTitle}
                      </span>
                      {/* <select
                        value={scene.styleId ?? ""}
                        onChange={(e) => updateSceneStyle(sceneIndex, e.target.value || null)}
                        className="ml-4 text-xs font-normal bg-gray-100 dark:bg-gray-600 border border-gray-300 dark:border-gray-500 rounded px-2 py-1 text-gray-800 dark:text-gray-200"
                        title="Per-scene directing style (overrides project default)"
                      >
                        <option value="">Inherit project style</option>
                        {ALL_STYLE_IDS.map((id) => (
                          <option key={id} value={id}>{id}</option>
                        ))}
                      </select> */}
                    </div>
                  </td>
                </tr>
                {scene.clips.map((row, clipIndex) => (
                  <ClipTableRow
                    key={`scene-${sceneIndex}-clip-${clipIndex}`}
                    row={row}
                    sceneIndex={sceneIndex}
                    clipIndex={clipIndex}
                    columns={visibleColumns}
                    onUpdatePrompt={updateClipPrompt}
                    getOriginalPrompt={getOriginalClipPrompt}
                    onUpdatePromptSourceKo={updateClipPromptSourceKo}
                    projectId={currentProjectId}
                    readTranslation={readTranslation}
                    showOriginals={showOriginals}
                  />
                ))}
              </React.Fragment>
            ))}
          </tbody>
        </table>
      </div>

      {/* Character ID Summary Footer */}
      {characterIdSummary && characterIdSummary.length > 0 && (
        <div className="bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg p-6">
          <h3 className="text-lg font-bold text-gray-900 dark:text-gray-200 mb-4 flex items-center">
            <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-5 h-5 mr-2 text-[#619CD1]">
              <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 6a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0ZM4.501 20.118a7.5 7.5 0 0 1 14.998 0A17.933 17.933 0 0 1 12 21.75c-2.676 0-5.216-.584-7.499-1.632Z" />
            </svg>
            {phrase(dictionary, "table_character_id_summary", language)}
          </h3>
          <div className="bg-white dark:bg-gray-900 rounded-lg border border-gray-200 dark:border-gray-700 overflow-hidden">
            <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
              <thead className="bg-gray-100 dark:bg-gray-800">
                <tr>
                  <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider w-1/4">
                    Character ID
                  </th>
                  <th scope="col" className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                    Description
                  </th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-900 divide-y divide-gray-200 dark:divide-gray-700">
                {characterIdSummary.map((char, idx) => (
                  <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-gray-800/50 transition-colors">
                    <td className="px-6 py-4 whitespace-nowrap text-sm font-bold text-[#619CD1] font-mono">
                      {char.characterId}
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-700 dark:text-gray-300">
                      {char.description}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Genre Footer */}
      {genre && (
        <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg px-6 py-4 flex items-center gap-3">
          <span className="text-sm font-semibold text-gray-600 dark:text-gray-400 uppercase">
            {phrase(dictionary, "table_genre", language)}
          </span>
          <span className="text-sm font-bold text-blue-800 dark:text-blue-300">
            {genre}
          </span>
        </div>
      )}
    </div>
  );
}
