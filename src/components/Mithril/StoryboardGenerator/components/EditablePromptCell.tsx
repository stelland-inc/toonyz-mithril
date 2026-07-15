"use client";

import React, { useState, useEffect, useRef } from "react";
import { Pencil, Check, RotateCcw } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";

export default function EditablePromptCell({
  value,
  originalValue,
  onSave,
  placeholderKey,
}: {
  value: string;
  originalValue: string | null;
  onSave: (newValue: string) => void;
  placeholderKey?: string;
}) {
  const { language, dictionary } = useLanguage();
  const [isEditing, setIsEditing] = useState(false);
  const [editValue, setEditValue] = useState(value);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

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

  const handleSave = () => {
    onSave(editValue);
    setIsEditing(false);
  };

  const handleReset = () => {
    if (originalValue !== null) {
      onSave(originalValue);
      setEditValue(originalValue);
    }
    setIsEditing(false);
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
          placeholder={placeholderKey ? phrase(dictionary, placeholderKey, language) : ""}
          className="w-full min-h-[60px] p-2 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-lg focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none resize-none"
        />
        <div className="flex items-center gap-2">
          <button
            onClick={handleSave}
            className="flex items-center gap-1 px-2 py-1 text-xs bg-green-600 hover:bg-green-700 text-white rounded transition-colors"
            title={phrase(dictionary, "storyboard_edit_save_hint", language)}
          >
            <Check className="w-3 h-3" />
            {phrase(dictionary, "storyboard_edit_save", language)}
          </button>
          {originalValue !== null && (
            <button
              onClick={handleReset}
              className="flex items-center gap-1 px-2 py-1 text-xs bg-gray-500 hover:bg-gray-600 text-white rounded transition-colors"
              title={phrase(dictionary, "storyboard_edit_reset_hint", language)}
            >
              <RotateCcw className="w-3 h-3" />
              {phrase(dictionary, "storyboard_edit_reset", language)}
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="group relative">
      <div className="whitespace-pre-wrap pr-6">
        {value || <span className="text-gray-400 italic">{phrase(dictionary, "storyboard_edit_empty", language)}</span>}
      </div>
      <div className="absolute top-0 right-0 flex items-center gap-1">
        <button
          onClick={() => setIsEditing(true)}
          className="p-1 text-gray-400 hover:text-[#619CD1] opacity-0 group-hover:opacity-100 transition-opacity"
          title={phrase(dictionary, "storyboard_edit_button", language)}
        >
          <Pencil className="w-3.5 h-3.5" />
        </button>
        {hasChanges && (
          <button
            onClick={handleReset}
            className="p-1 text-amber-500 hover:text-amber-600 opacity-0 group-hover:opacity-100 transition-opacity"
            title={phrase(dictionary, "storyboard_edit_reset_hint", language)}
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
      {hasChanges && (
        <div className="absolute top-0 left-0 w-1 h-full bg-amber-400 rounded-l -ml-2" title={phrase(dictionary, "storyboard_edit_modified", language)} />
      )}
    </div>
  );
}
