"use client";

import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { AdaptedClip } from "../../services/firestore/types";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { ClipCallbackLine } from "./ClipCallbackLine";
import { GlossaryIdWarning } from "../../shared/GlossaryIdWarning";
import { humanizeIdTokens } from "../../shared/displayName";
import type { ClipPosition } from "../utils/clipCallback";

interface ClipRowProps {
  clip: AdaptedClip;
  /** 1-based position within the scene, used for display numbering.
   *  Positional rather than clip.clipIndex, which the model emits 1-based
   *  (and sometimes as a running counter across scenes). */
  number: number;
  onChange: (patch: Partial<AdaptedClip>) => void;
  /** uid → current position, for the read-only callback line (#929). */
  clipPositions?: Map<string, ClipPosition>;
}

interface CharacterEmotionEditorProps {
  emotions: Record<string, string>;
  onChange: (emotions: Record<string, string>) => void;
}

function CharacterEmotionEditor({ emotions, onChange }: CharacterEmotionEditorProps) {
  const { t } = useLanguage();
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");

  const entries = Object.entries(emotions);

  const handleStartEdit = (key: string, value: string) => {
    setEditingKey(key);
    setEditValue(value);
  };

  const handleCommitEdit = (key: string) => {
    if (editingKey !== key) return;
    const next = { ...emotions, [key]: editValue };
    onChange(next);
    setEditingKey(null);
  };

  if (entries.length === 0) {
    return <span className="text-xs text-gray-400 dark:text-gray-600">—</span>;
  }

  return (
    <div className="flex flex-wrap gap-1">
      {entries.map(([char, emotion]) => (
        <span
          key={char}
          className="inline-flex items-center gap-0.5 rounded border border-gray-300 bg-gray-50 px-1.5 py-0.5 text-[10px] dark:border-gray-700 dark:bg-gray-800 cursor-pointer hover:border-[#619CD1]"
          title={t("story_adaptation_clip_edit_emotion")}
          onClick={() => handleStartEdit(char, emotion)}
        >
          <span className="font-semibold text-gray-700 dark:text-gray-300">{char}:</span>
          {editingKey === char ? (
            <Input
              autoFocus
              className="h-auto w-20 p-0 border-0 shadow-none bg-transparent !text-xs text-gray-200 focus-visible:ring-0"
              value={editValue}
              onChange={(e) => setEditValue(e.target.value)}
              onBlur={() => handleCommitEdit(char)}
              onKeyDown={(e) => { if (e.key === "Enter") handleCommitEdit(char); }}
              onClick={(e) => e.stopPropagation()}
            />
          ) : (
            <span className="text-gray-500 dark:text-gray-400">{emotion}</span>
          )}
        </span>
      ))}
    </div>
  );
}

export function ClipRow({ clip, number, onChange, clipPositions }: ClipRowProps) {
  const { t } = useLanguage();
  const [showMore, setShowMore] = useState(false);

  const inputCls =
    "h-auto w-full rounded border-gray-300 bg-white px-2 py-1 !text-xs text-gray-800 focus-visible:border-[#619CD1] focus-visible:ring-1 focus-visible:ring-[#619CD1]/30 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200";

  const labelCls = "block text-[10px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500 mb-0.5";

  return (
    <div className="rounded-md border border-gray-200 bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-800/50 space-y-2">
      {/* Header row */}
      <div className="flex items-center gap-2">
        <span className="shrink-0 rounded bg-gray-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-gray-600 dark:bg-gray-700 dark:text-gray-400">
          #{number}
        </span>
      </div>

      {/* Primary fields — always visible */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <label className={labelCls}>{t("story_adaptation_clip_action")}</label>
          <Textarea
            className={`${inputCls} min-h-[48px] resize-y`}
            rows={2}
            value={clip.action}
            onChange={(e) => onChange({ action: e.target.value })}
            onBlur={(e) => onChange({ action: e.target.value })}
          />
          {clipPositions && <ClipCallbackLine clip={clip} positions={clipPositions} />}
        </div>

        <div>
          <label className={labelCls}>
            {t("story_adaptation_clip_dialogue")}
            {clip.speaker ? ` (${t("glossary_id_speaker")}: ${humanizeIdTokens(clip.speaker)})` : ""}
          </label>
          <Input
            type="text"
            className={inputCls}
            value={clip.dialogue ?? ""}
            placeholder={t("story_adaptation_clip_dialogue_placeholder")}
            onChange={(e) => onChange({ dialogue: e.target.value || undefined })}
            onBlur={(e) => onChange({ dialogue: e.target.value || undefined })}
          />
          <GlossaryIdWarning text={clip.dialogue} />
        </div>

        <div>
          <label className={labelCls}>{t("story_adaptation_clip_emotional_beat")}</label>
          <Input
            type="text"
            className={inputCls}
            value={clip.emotionalBeat}
            onChange={(e) => onChange({ emotionalBeat: e.target.value })}
            onBlur={(e) => onChange({ emotionalBeat: e.target.value })}
          />
        </div>

      </div>

      {/* More toggle */}
      <Button
        type="button"
        variant="ghost"
        className="h-auto p-0 gap-1 text-[10px] font-medium text-[#619CD1] hover:underline hover:bg-transparent"
        onClick={() => setShowMore((prev) => !prev)}
      >
        {showMore ? t("story_adaptation_clip_less") : t("story_adaptation_clip_more")}
        <svg
          className={`h-3 w-3 transition-transform ${showMore ? "rotate-180" : ""}`}
          viewBox="0 0 12 12"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <path d="M2 4l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </Button>

      {/* Optional fields */}
      {showMore && (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 border-t border-dashed border-gray-200 dark:border-gray-700 pt-2">
          <div>
            <label className={labelCls}>{t("story_adaptation_clip_focus_character")}</label>
            <Input
              type="text"
              className={inputCls}
              value={clip.focusCharacter ?? ""}
              placeholder={t("story_adaptation_clip_optional_placeholder")}
              onChange={(e) => onChange({ focusCharacter: e.target.value || undefined })}
              onBlur={(e) => onChange({ focusCharacter: e.target.value || undefined })}
            />
          </div>

          <div>
            <label className={labelCls}>{t("story_adaptation_clip_atmosphere")}</label>
            <Input
              type="text"
              className={inputCls}
              value={clip.atmosphere}
              onChange={(e) => onChange({ atmosphere: e.target.value })}
              onBlur={(e) => onChange({ atmosphere: e.target.value })}
            />
          </div>

          <div>
            <label className={labelCls}>{t("story_adaptation_clip_background_context")}</label>
            <Input
              type="text"
              className={inputCls}
              value={clip.backgroundContext ?? ""}
              placeholder={t("story_adaptation_clip_optional_placeholder")}
              onChange={(e) => onChange({ backgroundContext: e.target.value || undefined })}
              onBlur={(e) => onChange({ backgroundContext: e.target.value || undefined })}
            />
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>{t("story_adaptation_clip_character_emotions")}</label>
            <CharacterEmotionEditor
              emotions={clip.characterEmotions}
              onChange={(emotions) => onChange({ characterEmotions: emotions })}
            />
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>{t("story_adaptation_clip_characters_featured")}</label>
            {clip.charactersFeatured.length === 0 ? (
              <span className="text-xs text-gray-400 dark:text-gray-600">—</span>
            ) : (
              <div className="flex flex-wrap gap-1">
                {clip.charactersFeatured.map((name) => (
                  <span
                    key={name}
                    className="inline-block rounded border border-gray-300 bg-gray-50 px-1.5 py-0.5 text-[10px] font-medium text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300"
                  >
                    {name}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>{t("story_adaptation_clip_internal_thought")}</label>
            <Input
              type="text"
              className={inputCls}
              value={clip.internalThought ?? ""}
              placeholder={t("story_adaptation_clip_optional_placeholder")}
              onChange={(e) => onChange({ internalThought: e.target.value || undefined })}
              onBlur={(e) => onChange({ internalThought: e.target.value || undefined })}
            />
            <GlossaryIdWarning text={clip.internalThought} />
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>{t("story_adaptation_clip_prop_notes")}</label>
            <Input
              type="text"
              className={inputCls}
              value={clip.propNotes ?? ""}
              placeholder={t("story_adaptation_clip_optional_placeholder")}
              onChange={(e) => onChange({ propNotes: e.target.value || undefined })}
              onBlur={(e) => onChange({ propNotes: e.target.value || undefined })}
            />
          </div>
        </div>
      )}
    </div>
  );
}
