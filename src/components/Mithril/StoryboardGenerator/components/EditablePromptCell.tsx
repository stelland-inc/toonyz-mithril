"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import { Pencil, Check, RotateCcw } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { useTranslateOnSave } from "../../hooks/useTranslateOnSave";
import TranslationBadge from "../../shared/TranslationBadge";
import PromptReadingBadge from "../../shared/PromptReadingBadge";
import type { PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import { GlossaryIdWarning } from "../../shared/GlossaryIdWarning";

export default function EditablePromptCell({
  value,
  originalValue,
  onSave,
  placeholderKey,
  translateKind,
  projectId,
  sourceKo,
  onSaveSourceKo,
  readTranslateKind,
  readTranslation,
  showOriginals,
  disabled = false,
  disabledHint,
  warnGlossaryIds = false,
}: {
  value: string;
  originalValue: string | null;
  onSave: (newValue: string) => void;
  placeholderKey?: string;
  /**
   * When set, edits to this field are translated Korean->English on save
   * (#803). Requires `projectId` and `onSaveSourceKo` to also be set.
   */
  translateKind?: "image" | "video";
  projectId?: string;
  /** Korean source text currently stored for this field, if any. */
  sourceKo?: string | null;
  /** Writes/clears `promptSourceKo[field]` for this cell's field. */
  onSaveSourceKo?: (value: string | null) => void;
  /**
   * When set, the display (non-editing) value renders a machine EN->KO
   * translation of `value` when the language is Korean (#804) — a read-only
   * rendering layer, never persisted. Requires `readTranslation` too.
   */
  readTranslateKind?: "image" | "video";
  readTranslation?: PromptReadingTranslation;
  /** Table-level "show originals" toggle — always renders raw English when true. */
  showOriginals?: boolean;
  /** Locks editing (no pencil, no reset); `disabledHint` shows as a tooltip. */
  disabled?: boolean;
  disabledHint?: string;
  /** Warn about glossary IDs left in the text, live on the draft while editing (#939). */
  warnGlossaryIds?: boolean;
}) {
  const { t } = useLanguage();
  const { save: translateOnSave, isTranslating } = useTranslateOnSave();
  const [isEditing, setIsEditing] = useState(false);
  const [editValue, setEditValue] = useState(value);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const cellNodeRef = useRef<HTMLDivElement | null>(null);

  const readActive =
    !!readTranslateKind && !!readTranslation?.active && !showOriginals;

  const display = readActive
    ? readTranslation!.getDisplay(value, sourceKo)
    : { text: value, isTranslated: false, isLoading: false };

  const setCellNode = useCallback(
    (el: HTMLDivElement | null) => {
      cellNodeRef.current = el;
      if (readTranslateKind && readTranslation?.active && el) {
        readTranslation.registerNode(el, value, readTranslateKind);
      }
    },
    [readTranslateKind, readTranslation, value]
  );

  // Sync editValue when value prop changes (e.g., after reset)
  useEffect(() => {
    if (!isEditing) {
      setEditValue(value);
    }
  }, [value, isEditing]);

  // Auto-focus and auto-resize textarea when entering edit mode
  useEffect(() => {
    if (isEditing && textareaRef.current) {
      textareaRef.current.focus();
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = textareaRef.current.scrollHeight + "px";
    }
  }, [isEditing]);

  const handleSave = async () => {
    // A lock can arrive while the editor is open (e.g. direction analysis starts); keep the draft, block the write.
    if (disabled) return;
    if (translateKind && projectId && onSaveSourceKo) {
      const result = await translateOnSave(editValue, translateKind, projectId);
      onSave(result.finalValue);
      onSaveSourceKo(result.sourceKo);
      setEditValue(result.finalValue);
    } else {
      onSave(editValue);
    }
    setIsEditing(false);
  };

  const handleReset = () => {
    if (originalValue !== null) {
      onSave(originalValue);
      setEditValue(originalValue);
      // Reset means "back to the generated prompt", never "back to my
      // Korean" — always clear the stored Korean source on reset.
      onSaveSourceKo?.(null);
    }
    setIsEditing(false);
  };

  const handleKeepKorean = () => {
    if (sourceKo == null || disabled) return;
    onSave(sourceKo);
    setEditValue(sourceKo);
    onSaveSourceKo?.(null);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      setEditValue(value);
      setIsEditing(false);
    } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      handleSave();
    }
  };

  const hasChanges = originalValue !== null && value !== originalValue;

  if (isEditing) {
    return (
      <div className="flex flex-col gap-2">
        <textarea
          ref={textareaRef}
          value={editValue}
          onChange={(e) => {
            setEditValue(e.target.value);
            e.target.style.height = "auto";
            e.target.style.height = e.target.scrollHeight + "px";
          }}
          onKeyDown={handleKeyDown}
          placeholder={placeholderKey ? t(placeholderKey as TranslationKey) : ""}
          className="w-full min-h-[60px] p-2 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none resize-none"
        />
        <div className="flex items-center gap-2">
          <button
            onClick={handleSave}
            disabled={isTranslating || disabled}
            className="flex items-center gap-1 px-2 py-1 text-xs bg-green-600 hover:bg-green-700 disabled:opacity-60 text-white rounded transition-colors"
            title={t("storyboard_edit_save_hint")}
          >
            <Check className="w-3 h-3" />
            {isTranslating ? t("prompt_translate_translating") : t("storyboard_edit_save")}
          </button>
          {originalValue !== null && (
            <button
              onClick={handleReset}
              disabled={disabled}
              className="flex items-center gap-1 px-2 py-1 text-xs bg-gray-500 hover:bg-gray-600 disabled:opacity-60 text-white rounded transition-colors"
              title={t("storyboard_edit_reset_hint")}
            >
              <RotateCcw className="w-3 h-3" />
              {t("storyboard_edit_reset")}
            </button>
          )}
        </div>
        {warnGlossaryIds && <GlossaryIdWarning text={editValue} className="!mt-0" />}
        {disabled && disabledHint && <p className="text-xs text-amber-500">{disabledHint}</p>}
      </div>
    );
  }

  return (
    <div className="group relative" ref={setCellNode} title={disabled ? disabledHint : undefined}>
      <div className="whitespace-pre-wrap pr-6">
        {display.text || <span className="text-gray-400 italic">{t("storyboard_edit_empty")}</span>}
      </div>
      {warnGlossaryIds && <GlossaryIdWarning text={value} />}
      {sourceKo && (
        <div className="mt-1">
          <TranslationBadge sourceKo={sourceKo} onKeepKorean={handleKeepKorean} />
        </div>
      )}
      {!sourceKo && readActive && display.isTranslated && (
        <div className="mt-1">
          <PromptReadingBadge englishText={value} />
        </div>
      )}
      {!disabled && (
      <div className="absolute top-0 right-0 flex items-center gap-1">
        <button
          onClick={() => setIsEditing(true)}
          className="p-1 text-gray-400 hover:text-[#619CD1] opacity-0 group-hover:opacity-100 transition-opacity"
          title={t("storyboard_edit_button")}
        >
          <Pencil className="w-3.5 h-3.5" />
        </button>
        {hasChanges && (
          <button
            onClick={handleReset}
            className="p-1 text-amber-500 hover:text-amber-600 opacity-0 group-hover:opacity-100 transition-opacity"
            title={t("storyboard_edit_reset_hint")}
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
      )}
      {hasChanges && (
        <div className="absolute top-0 left-0 w-1 h-full bg-amber-400 rounded-l -ml-2" title={t("storyboard_edit_modified")} />
      )}
    </div>
  );
}
