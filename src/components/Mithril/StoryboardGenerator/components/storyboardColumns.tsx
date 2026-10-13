"use client";

import type { ReactNode } from "react";
import { phrase } from "@/utils/phrases";
import { Dictionary, Language } from "@/components/Types";
import type { Continuity } from "../types";
import type { EditableClipField } from "../../MithrilContext";
import type { PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import EditablePromptCell from "./EditablePromptCell";

export type OnUpdatePrompt = (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string) => void;
export type GetOriginalPrompt = (sceneIndex: number, clipIndex: number, field: EditableClipField) => string | null;
export type OnUpdatePromptSourceKo = (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string | null) => void;

export interface StoryboardColumnRenderCtx {
  onUpdatePrompt: OnUpdatePrompt;
  getOriginalPrompt: GetOriginalPrompt;
  onUpdatePromptSourceKo: OnUpdatePromptSourceKo;
  projectId: string | null;
  /** #804 reading-layer translation, shared per-table. */
  readTranslation: PromptReadingTranslation;
  /** Table-level "show originals" toggle — always renders raw English when true. */
  showOriginals: boolean;
}

export interface StoryboardColumnDef {
  key: string;
  category: "basic" | "detail";
  header: string;
  tdClassName: string;
  render: (
    row: Continuity,
    sceneIndex: number,
    clipIndex: number,
    ctx: StoryboardColumnRenderCtx
  ) => ReactNode;
}

interface BuildColumnsCtx {
  dictionary: Dictionary;
  language: Language;
  showTrailerColumns: boolean;
}

// Fields whose manual edits get translated Korean->English on save (#803).
// Everything else (story, dialogue*, sfx*, bgm*, backgroundId*, attention*)
// is out of scope — those never reach an image/video provider directly.
export const TRANSLATE_KIND_BY_FIELD: Partial<Record<EditableClipField, "image" | "video">> = {
  imagePromptA: "image",
  imagePromptB: "image",
  imagePromptC: "image",
  imagePromptD: "image",
  videoPromptA: "video",
  videoPromptB: "video",
  videoPromptC: "video",
  videoPromptD: "video",
  videoPrompt: "video",
  soraVideoPrompt: "video",
  veoVideoPrompt: "video",
};

// Read-side (#804) allowlist — fields shown as a Korean rendering when the UI
// language is Korean. Broader than TRANSLATE_KIND_BY_FIELD above (includes
// backgroundPrompt and attention*, which #803's write-side never touches).
// Explicitly excluded: story, dialogue*, narration*, sfx*, bgm*,
// backgroundId*, trailerScript*, clipNumber, length, accumulatedTime.
export const READ_TRANSLATE_KIND_BY_FIELD: Partial<Record<EditableClipField, "image" | "video">> = {
  imagePromptA: "image",
  imagePromptB: "image",
  imagePromptC: "image",
  imagePromptD: "image",
  videoPromptA: "video",
  videoPromptB: "video",
  videoPromptC: "video",
  videoPromptD: "video",
  videoPrompt: "video",
  soraVideoPrompt: "video",
  veoVideoPrompt: "video",
  backgroundPrompt: "image",
  attentionDevice: "image",
  attentionAction: "image",
  attentionExpression: "image",
  attentionMood: "image",
};

// Simple field-backed column: value = row[field], edits go through onUpdatePrompt/getOriginalPrompt for `field`.
function fieldColumn(
  key: EditableClipField,
  category: "basic" | "detail",
  header: string,
  tdClassName: string,
  options?: { placeholderKey?: string; getValue?: (row: Continuity) => string; warnGlossaryIds?: boolean }
): StoryboardColumnDef {
  return {
    key,
    category,
    header,
    tdClassName,
    render: (row, sceneIndex, clipIndex, { onUpdatePrompt, getOriginalPrompt, onUpdatePromptSourceKo, projectId, readTranslation, showOriginals }) => (
      <EditablePromptCell
        value={options?.getValue ? options.getValue(row) : (row[key as keyof Continuity] as string) || ""}
        originalValue={getOriginalPrompt(sceneIndex, clipIndex, key)}
        onSave={(newValue) => onUpdatePrompt(sceneIndex, clipIndex, key, newValue)}
        placeholderKey={options?.placeholderKey}
        warnGlossaryIds={options?.warnGlossaryIds}
        translateKind={TRANSLATE_KIND_BY_FIELD[key]}
        projectId={projectId ?? undefined}
        sourceKo={row.promptSourceKo?.[key] ?? null}
        onSaveSourceKo={(value) => onUpdatePromptSourceKo(sceneIndex, clipIndex, key, value)}
        readTranslateKind={READ_TRANSLATE_KIND_BY_FIELD[key]}
        readTranslation={readTranslation}
        showOriginals={showOriginals}
      />
    ),
  };
}

export function buildStoryboardColumns({ dictionary, language, showTrailerColumns }: BuildColumnsCtx): StoryboardColumnDef[] {
  const columns: StoryboardColumnDef[] = [
    {
      key: "clipNumber",
      category: "basic",
      header: phrase(dictionary, "table_clip", language),
      tdClassName: "whitespace-nowrap px-4 py-4 text-sm font-medium text-gray-700 dark:text-gray-300 w-16 text-center",
      render: (_row, sceneIndex, clipIndex) => `${sceneIndex + 1}.${clipIndex + 1}`,
    },
    {
      key: "length",
      category: "detail",
      header: phrase(dictionary, "table_length", language),
      tdClassName: "whitespace-nowrap px-4 py-4 text-sm text-gray-600 dark:text-gray-300 w-20 text-center",
      render: (row) => row.length,
    },
    {
      key: "accumulatedTime",
      category: "detail",
      header: phrase(dictionary, "table_accumulated_time", language),
      tdClassName: "whitespace-nowrap px-4 py-4 text-sm text-gray-600 dark:text-gray-300 w-24 text-center",
      render: (row) => row.accumulatedTime,
    },
    fieldColumn("backgroundId", "detail", phrase(dictionary, "table_background_id", language), "px-4 py-4 text-sm text-[#619CD1] min-w-[120px] text-center font-mono"),
    fieldColumn("backgroundPrompt", "detail", phrase(dictionary, "table_background", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[200px]"),
    fieldColumn("backgroundIdA", "detail", "Bg ID (A)", "px-4 py-4 text-sm text-[#619CD1]/70 min-w-[120px] text-center font-mono"),
    fieldColumn("backgroundIdB", "detail", "Bg ID (B)", "px-4 py-4 text-sm text-[#619CD1]/70 min-w-[120px] text-center font-mono"),
    fieldColumn("backgroundIdC", "detail", "Bg ID (C)", "px-4 py-4 text-sm text-[#619CD1]/70 min-w-[120px] text-center font-mono"),
    fieldColumn("backgroundIdD", "detail", "Bg ID (D)", "px-4 py-4 text-sm text-[#619CD1]/70 min-w-[120px] text-center font-mono"),
    fieldColumn("story", "basic", phrase(dictionary, "table_story", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[200px]"),
    fieldColumn("attentionDevice", "detail", "Attention Device", "px-4 py-4 text-sm text-orange-600 dark:text-orange-300 min-w-[150px]"),
    fieldColumn("attentionAction", "detail", "Attention Action", "px-4 py-4 text-sm text-orange-600 dark:text-orange-300 min-w-[150px]"),
    fieldColumn("attentionExpression", "detail", "Attention Expression", "px-4 py-4 text-sm text-orange-600 dark:text-orange-300 min-w-[150px]"),
    fieldColumn("attentionMood", "detail", "Attention Mood", "px-4 py-4 text-sm text-orange-600 dark:text-orange-300 min-w-[150px]"),
    fieldColumn("imagePromptA", "detail", "Image Prompt A", "px-4 py-4 text-sm text-teal-600 dark:text-teal-300 min-w-[200px]"),
    fieldColumn("imagePromptB", "detail", "Image Prompt B", "px-4 py-4 text-sm text-teal-600 dark:text-teal-300 min-w-[200px]"),
    fieldColumn("imagePromptC", "detail", "Image Prompt C", "px-4 py-4 text-sm text-teal-600 dark:text-teal-300 min-w-[200px]"),
    fieldColumn("imagePromptD", "detail", "Image Prompt D", "px-4 py-4 text-sm text-teal-600 dark:text-teal-300 min-w-[200px]"),
    fieldColumn("videoPromptA", "detail", "Video Prompt A", "px-4 py-4 text-sm text-purple-600 dark:text-purple-300 min-w-[200px]"),
    fieldColumn("videoPromptB", "detail", "Video Prompt B", "px-4 py-4 text-sm text-purple-600 dark:text-purple-300 min-w-[200px]"),
    fieldColumn("videoPromptC", "detail", "Video Prompt C", "px-4 py-4 text-sm text-purple-600 dark:text-purple-300 min-w-[200px]"),
    fieldColumn("videoPromptD", "detail", "Video Prompt D", "px-4 py-4 text-sm text-purple-600 dark:text-purple-300 min-w-[200px]"),
    fieldColumn("videoPrompt", "detail", phrase(dictionary, "table_video_prompt", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[200px]", {
      placeholderKey: "storyboard_edit_video_prompt_placeholder",
    }),
    {
      key: "soraVideoPrompt",
      category: "detail",
      header: phrase(dictionary, "table_sora_video_prompt", language),
      tdClassName: "px-4 py-4 text-sm text-blue-600 dark:text-blue-300 min-w-[200px]",
      render: (row, sceneIndex, clipIndex, { onUpdatePrompt, getOriginalPrompt, onUpdatePromptSourceKo, projectId, readTranslation, showOriginals }) =>
        row.directionAnalysis ? (
          <EditablePromptCell
            value={row.soraVideoPrompt}
            originalValue={getOriginalPrompt(sceneIndex, clipIndex, "soraVideoPrompt")}
            onSave={(newValue) => onUpdatePrompt(sceneIndex, clipIndex, "soraVideoPrompt", newValue)}
            translateKind="video"
            projectId={projectId ?? undefined}
            sourceKo={row.promptSourceKo?.soraVideoPrompt ?? null}
            onSaveSourceKo={(value) => onUpdatePromptSourceKo(sceneIndex, clipIndex, "soraVideoPrompt", value)}
            readTranslateKind="video"
            readTranslation={readTranslation}
            showOriginals={showOriginals}
          />
        ) : (
          <span className="badge badge-ghost badge-sm text-xs opacity-50">
            {phrase(dictionary, "storyboard_pending_direction_analysis", language)}
          </span>
        ),
    },
    {
      key: "veoVideoPrompt",
      category: "detail",
      header: phrase(dictionary, "table_veo_video_prompt", language),
      tdClassName: "px-4 py-4 text-sm text-purple-600 dark:text-purple-300 min-w-[200px]",
      render: (row, sceneIndex, clipIndex, { onUpdatePrompt, getOriginalPrompt, onUpdatePromptSourceKo, projectId, readTranslation, showOriginals }) =>
        row.directionAnalysis ? (
          <EditablePromptCell
            value={row.veoVideoPrompt}
            originalValue={getOriginalPrompt(sceneIndex, clipIndex, "veoVideoPrompt")}
            onSave={(newValue) => onUpdatePrompt(sceneIndex, clipIndex, "veoVideoPrompt", newValue)}
            translateKind="video"
            projectId={projectId ?? undefined}
            sourceKo={row.promptSourceKo?.veoVideoPrompt ?? null}
            onSaveSourceKo={(value) => onUpdatePromptSourceKo(sceneIndex, clipIndex, "veoVideoPrompt", value)}
            readTranslateKind="video"
            readTranslation={readTranslation}
            showOriginals={showOriginals}
          />
        ) : (
          <span className="badge badge-ghost badge-sm text-xs opacity-50">
            {phrase(dictionary, "storyboard_pending_direction_analysis", language)}
          </span>
        ),
    },
    fieldColumn("dialogue", "basic", phrase(dictionary, "table_dialogue_ko", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[150px]", {
      placeholderKey: "storyboard_edit_dialogue_placeholder",
      warnGlossaryIds: true,
    }),
    fieldColumn("dialogueEn", "basic", phrase(dictionary, "table_dialogue_en", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[150px]", {
      placeholderKey: "storyboard_edit_dialogue_en_placeholder",
      warnGlossaryIds: true,
    }),
    fieldColumn("narration", "detail", phrase(dictionary, "table_narration_ko", language), "px-4 py-4 text-sm text-yellow-600 dark:text-yellow-300 min-w-[150px]", { warnGlossaryIds: true }),
    fieldColumn("narrationEn", "detail", phrase(dictionary, "table_narration_en", language), "px-4 py-4 text-sm text-yellow-500 dark:text-yellow-100 min-w-[150px]", { warnGlossaryIds: true }),
    fieldColumn("sfx", "basic", phrase(dictionary, "table_sfx_ko", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[120px]", {
      placeholderKey: "storyboard_edit_sfx_placeholder",
    }),
    fieldColumn("sfxEn", "basic", phrase(dictionary, "table_sfx_en", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[120px]", {
      placeholderKey: "storyboard_edit_sfx_en_placeholder",
    }),
    fieldColumn("bgm", "detail", phrase(dictionary, "table_bgm_ko", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[120px]", {
      placeholderKey: "storyboard_edit_bgm_placeholder",
    }),
    fieldColumn("bgmEn", "detail", phrase(dictionary, "table_bgm_en", language), "px-4 py-4 text-sm text-gray-600 dark:text-gray-400 min-w-[120px]", {
      placeholderKey: "storyboard_edit_bgm_en_placeholder",
    }),
  ];

  if (showTrailerColumns) {
    columns.push(
      fieldColumn("trailerScriptKo", "detail", "Trailer Script (Ko)", "px-4 py-4 text-sm text-teal-600 dark:text-teal-300 min-w-[200px]"),
      fieldColumn("trailerScriptEn", "detail", "Trailer Script (En)", "px-4 py-4 text-sm text-teal-500 dark:text-teal-100 min-w-[200px]")
    );
  }

  return columns;
}
