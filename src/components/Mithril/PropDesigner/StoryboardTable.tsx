"use client";

import React, { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/shadcnUI/Table";

// Matches CSV: Scene,Clip,Length,Accumulated Time,Background ID,Background Prompt,Story,
// Image Prompt (Start),Image Prompt (End),Video Prompt,Sora Video Prompt,
// Dialogue (Ko),Dialogue (En),SFX (Ko),SFX (En),BGM (Ko),BGM (En),Reference Image
interface Clip {
  story?: string;
  imagePrompt?: string;
  imagePromptEnd?: string;
  videoPrompt?: string;
  dialogue?: string;
  dialogueEn?: string;
  backgroundId?: string;
  backgroundPrompt?: string;
  length?: string;
  accumulatedTime?: string;
  soraVideoPrompt?: string;
  sfx?: string;
  sfxEn?: string;
  bgm?: string;
  bgmEn?: string;
  refFileName?: string;
}

interface Scene {
  clips: Clip[];
}

interface StoryboardTableProps {
  scenes: Scene[];
  totalClips: number;
  onRequestImageSample?: (sceneIndex: number, clipIndex: number) => Promise<void>;
  generatedImages?: Record<string, string>; // key: "sIdx-cIdx", value: base64 or URL
}

function Spinner() {
  return (
    <svg className="animate-spin h-4 w-4 text-cyan-500 mx-auto" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
    </svg>
  );
}

export default function StoryboardTable({ scenes, totalClips, onRequestImageSample, generatedImages = {} }: StoryboardTableProps) {
  const { t } = useLanguage();

  // The "(Ko)" / "(En)" markers name the language of the *stored value*, not the UI
  // language, so they stay literal in both translations.
  const allHeaders = [
    t("propdesigner_col_clip"),                // 0
    t("propdesigner_col_visual"),              // 1 - GEN button / generated image
    t("propdesigner_col_length"),              // 2
    t("propdesigner_col_accumulated_time"),    // 3
    t("propdesigner_col_background_id"),       // 4
    t("propdesigner_col_background_prompt"),   // 5
    t("propdesigner_col_story"),               // 6
    t("propdesigner_col_image_prompt_start"),  // 7
    t("propdesigner_col_image_prompt_end"),    // 8
    t("propdesigner_col_video_prompt"),        // 9
    t("propdesigner_col_sora_video_prompt"),   // 10
    t("propdesigner_col_reference_image"),     // 11 - refFileName
    t("propdesigner_col_dialogue_ko"),         // 12
    t("propdesigner_col_dialogue_en"),         // 13
    t("propdesigner_col_sfx_ko"),              // 14
    t("propdesigner_col_sfx_en"),              // 15
    t("propdesigner_col_bgm_ko"),              // 16
    t("propdesigner_col_bgm_en"),              // 17
  ];

  // Default collapsed columns - show only essential ones initially
  // Visible: Clip(0), Story(6), Image Prompt Start(7), Video Prompt(9), Dialogue Ko(12)
  const [collapsedCols, setCollapsedCols] = useState<Set<number>>(
    new Set([1, 2, 3, 5, 8, 10, 11, 13, 14, 15, 16, 17])
  );

  const [loadingMap, setLoadingMap] = useState<Record<string, boolean>>({});

  const toggleColumn = (idx: number) => {
    const next = new Set(collapsedCols);
    if (next.has(idx)) next.delete(idx);
    else next.add(idx);
    setCollapsedCols(next);
  };

  const handleGenImage = async (sIdx: number, cIdx: number) => {
    if (!onRequestImageSample) return;
    const key = `${sIdx}-${cIdx}`;
    setLoadingMap(prev => ({ ...prev, [key]: true }));
    try {
      await onRequestImageSample(sIdx, cIdx);
    } finally {
      setLoadingMap(prev => ({ ...prev, [key]: false }));
    }
  };

  if (scenes.length === 0) {
    return null;
  }

  // Helper to get cell value safely
  const getVal = (clip: Clip, field: keyof Clip): string => {
    const val = clip[field];
    return typeof val === "string" ? val : "-";
  };

  return (
    <Card className="bg-gray-800/50 border-gray-700 rounded-lg overflow-hidden">
      {/* Header with column toggles */}
      <div className="bg-gray-800 border-b border-gray-700 p-2">
        <div className="flex items-center justify-between mb-2">
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-bold text-gray-300">{t("propdesigner_storyboard_data")}</h3>
            <span className="text-[10px] text-gray-500 bg-gray-900 px-2 py-0.5 rounded">
              {totalClips}{t("propdesigner_clip_count_suffix")}
            </span>
          </div>
        </div>

        {/* Column toggles */}
        <div className="flex flex-wrap items-center gap-1 overflow-x-auto">
          <span className="text-[9px] font-black text-gray-500 uppercase px-2 mr-1 border-r border-gray-700 shrink-0">
            {t("propdesigner_cols")}
          </span>
          {allHeaders.map((header, idx) => (
            <Button
              key={idx}
              variant="outline"
              onClick={() => toggleColumn(idx)}
              className={`h-auto px-2 py-0.5 rounded text-[9px] font-bold shrink-0 ${
                collapsedCols.has(idx)
                  ? "bg-gray-800 border-gray-700 text-gray-500 hover:bg-gray-800"
                  : "bg-[#619CD1]/15 border-[#619CD1]/50 text-[#619CD1] hover:bg-[#619CD1]/15"
              }`}
            >
              {header}
            </Button>
          ))}
        </div>
      </div>

      {/* Table */}
      <div className="overflow-auto max-h-[350px]">
        <Table className="min-w-full">
          <TableHeader className="bg-gray-800 sticky top-0 z-10 [&_tr]:border-b-0">
            <TableRow className="border-b-0 hover:bg-transparent">
              {allHeaders.map(
                (header, idx) =>
                  !collapsedCols.has(idx) && (
                    <TableHead
                      key={idx}
                      className="h-auto px-3 py-2 text-left text-[9px] font-black text-gray-500 uppercase tracking-tighter bg-gray-800 border-r border-gray-700/30 whitespace-nowrap"
                    >
                      {header}
                    </TableHead>
                  )
              )}
            </TableRow>
          </TableHeader>
          <TableBody className="divide-y divide-gray-800 bg-gray-900">
            {scenes.flatMap((scene, sIdx) =>
              scene.clips.map((clip, cIdx) => {
                const key = `${sIdx}-${cIdx}`;
                return (
                  <TableRow
                    key={key}
                    className="hover:bg-gray-800/40"
                  >
                    {/* 0: Clip */}
                    {!collapsedCols.has(0) && (
                      <TableCell className="px-3 py-2 text-[10px] text-cyan-500 font-mono border-r border-gray-800/50 whitespace-nowrap">
                        {`${sIdx + 1}.${cIdx + 1}`}
                      </TableCell>
                    )}
                    {/* 1: Visual (GEN button / generated image) */}
                    {!collapsedCols.has(1) && (
                      <TableCell className="px-3 py-2 border-r border-gray-800/50">
                        {generatedImages[key] ? (
                          <img
                            src={generatedImages[key]}
                            className="w-20 h-12 object-cover rounded border border-gray-700 cursor-pointer hover:border-cyan-500 transition-colors"
                            onClick={() => handleGenImage(sIdx, cIdx)}
                            title={t("propdesigner_click_to_regenerate")}
                          />
                        ) : (
                          <Button
                            variant="outline"
                            onClick={() => handleGenImage(sIdx, cIdx)}
                            disabled={!onRequestImageSample || loadingMap[key]}
                            className="w-20 h-12 h-auto border-dashed border-gray-700 bg-transparent rounded text-[8px] font-black text-gray-600 hover:text-[#619CD1] hover:border-[#619CD1]/60 hover:bg-transparent disabled:opacity-30"
                          >
                            {loadingMap[key] ? <Spinner /> : t("propdesigner_gen")}
                          </Button>
                        )}
                      </TableCell>
                    )}
                    {/* 2: Length */}
                    {!collapsedCols.has(2) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-400 border-r border-gray-800/50">
                        {getVal(clip, "length")}
                      </TableCell>
                    )}
                    {/* 3: Accumulated Time */}
                    {!collapsedCols.has(3) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-400 font-mono border-r border-gray-800/50">
                        {getVal(clip, "accumulatedTime")}
                      </TableCell>
                    )}
                    {/* 4: Background ID */}
                    {!collapsedCols.has(4) && (
                      <TableCell className="px-3 py-2 text-[10px] text-[#619CD1] font-mono border-r border-gray-800/50">
                        {getVal(clip, "backgroundId")}
                      </TableCell>
                    )}
                    {/* 5: Background Prompt */}
                    {!collapsedCols.has(5) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-500 italic border-r border-gray-800/50 max-w-[150px] truncate" title={getVal(clip, "backgroundPrompt")}>
                        {getVal(clip, "backgroundPrompt")}
                      </TableCell>
                    )}
                    {/* 6: Story */}
                    {!collapsedCols.has(6) && (
                      <TableCell className="px-3 py-2 text-[11px] text-gray-300 border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "story")}>
                        {getVal(clip, "story")}
                      </TableCell>
                    )}
                    {/* 7: Image Prompt (Start) */}
                    {!collapsedCols.has(7) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-400 italic border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "imagePrompt")}>
                        {getVal(clip, "imagePrompt")}
                      </TableCell>
                    )}
                    {/* 8: Image Prompt (End) */}
                    {!collapsedCols.has(8) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-400 italic border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "imagePromptEnd")}>
                        {getVal(clip, "imagePromptEnd")}
                      </TableCell>
                    )}
                    {/* 9: Video Prompt */}
                    {!collapsedCols.has(9) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-300 border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "videoPrompt")}>
                        {getVal(clip, "videoPrompt")}
                      </TableCell>
                    )}
                    {/* 10: Sora Video Prompt */}
                    {!collapsedCols.has(10) && (
                      <TableCell className="px-3 py-2 text-[10px] text-blue-400 font-mono border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "soraVideoPrompt")}>
                        {getVal(clip, "soraVideoPrompt")}
                      </TableCell>
                    )}
                    {/* 11: Reference Image (refFileName) */}
                    {!collapsedCols.has(11) && (
                      <TableCell className="px-3 py-2 text-[9px] text-[#A3E635] font-black border-r border-gray-800/50 uppercase tracking-tighter">
                        {getVal(clip, "refFileName")}
                      </TableCell>
                    )}
                    {/* 12: Dialogue (Ko) */}
                    {!collapsedCols.has(12) && (
                      <TableCell className="px-3 py-2 text-[11px] text-gray-200 border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "dialogue")}>
                        {getVal(clip, "dialogue")}
                      </TableCell>
                    )}
                    {/* 13: Dialogue (En) */}
                    {!collapsedCols.has(13) && (
                      <TableCell className="px-3 py-2 text-[10px] text-gray-500 italic border-r border-gray-800/50 max-w-[200px] truncate" title={getVal(clip, "dialogueEn")}>
                        {getVal(clip, "dialogueEn")}
                      </TableCell>
                    )}
                    {/* 14: SFX (Ko) */}
                    {!collapsedCols.has(14) && (
                      <TableCell className="px-3 py-2 text-[10px] text-[#619CD1] border-r border-gray-800/50">
                        {getVal(clip, "sfx")}
                      </TableCell>
                    )}
                    {/* 15: SFX (En) */}
                    {!collapsedCols.has(15) && (
                      <TableCell className="px-3 py-2 text-[9px] text-gray-600 border-r border-gray-800/50">
                        {getVal(clip, "sfxEn")}
                      </TableCell>
                    )}
                    {/* 16: BGM (Ko) */}
                    {!collapsedCols.has(16) && (
                      <TableCell className="px-3 py-2 text-[10px] text-green-400 border-r border-gray-800/50">
                        {getVal(clip, "bgm")}
                      </TableCell>
                    )}
                    {/* 17: BGM (En) */}
                    {!collapsedCols.has(17) && (
                      <TableCell className="px-3 py-2 text-[9px] text-gray-600">
                        {getVal(clip, "bgmEn")}
                      </TableCell>
                    )}
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>
    </Card>
  );
}
