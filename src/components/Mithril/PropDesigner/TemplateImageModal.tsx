"use client";

import React from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { ALL_TEMPLATES } from "./characterTemplates";
import type { CustomMannequinTemplate } from "../services/firestore/mannequinTemplates";

/**
 * Everything this dialog reads off its subject. Structural so both PropDesigner's
 * `Prop` and CharacterSheetGenerator's `Character` satisfy it.
 */
export interface TemplateSubject {
  name: string;
  role?: string;
  age?: string;
  gender?: string;
  personality?: string;
}

interface TemplateImageModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** The character the picked templates apply to. */
  prop?: TemplateSubject;
  imageUrl?: string | null;
  selectedPaths: string[];
  onSelectionChange: (paths: string[]) => void;
  customTemplates?: CustomMannequinTemplate[];
  onDeleteCustomTemplate?: (id: string) => void;
  promptValue: string;
  onPromptChange: (value: string) => void;
  onGenerate: () => void;
  isGenerating?: boolean;
}

const CheckIcon = ({ className }: { className: string }) => (
  <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className={className}>
    <path
      fillRule="evenodd"
      d="M19.916 4.626a.75.75 0 0 1 .208 1.04l-9 13.5a.75.75 0 0 1-1.154.114l-6-6a.75.75 0 0 1 1.06-1.06l5.353 5.353 8.493-12.74a.75.75 0 0 1 1.04-.207Z"
      clipRule="evenodd"
    />
  </svg>
);

/**
 * The Template Images dialog (#595): a two-column template grid on the left and the
 * target character's detail pane on the right, so a pick can be judged against the
 * character and generated without leaving the dialog.
 *
 * Replaces the inline MannequinTemplatesPanel sidebar. Selection keeps that panel's
 * rule: at most two templates, oldest evicted first.
 */
export default function TemplateImageModal({
  isOpen,
  onClose,
  prop,
  imageUrl,
  selectedPaths,
  onSelectionChange,
  customTemplates = [],
  onDeleteCustomTemplate,
  promptValue,
  onPromptChange,
  onGenerate,
  isGenerating = false,
}: TemplateImageModalProps) {
  const { t } = useLanguage();

  if (!isOpen) return null;

  const handleCardClick = (path: string) => {
    if (selectedPaths.includes(path)) {
      onSelectionChange(selectedPaths.filter((p) => p !== path));
    } else if (selectedPaths.length < 2) {
      onSelectionChange([...selectedPaths, path]);
    } else {
      // FIFO: drop oldest, add new
      onSelectionChange([selectedPaths[1], path]);
    }
  };

  const chips = [
    prop?.role && `${t("propdesigner_role_prefix")}${prop.role}`,
    prop?.age && `${t("propdesigner_age_prefix")}${prop.age}`,
    prop?.gender && `${t("propdesigner_gender_prefix")}${prop.gender}`,
    prop?.personality && `${t("propdesigner_personality_prefix")}${prop.personality}`,
  ].filter(Boolean) as string[];

  const card = (
    path: string,
    label: string,
    onDelete?: () => void,
  ) => {
    const isSelected = selectedPaths.includes(path);
    return (
      <div key={path} className="relative group">
        <button
          onClick={() => handleCardClick(path)}
          className={`w-full rounded-lg border-2 overflow-hidden text-left transition-all ${
            isSelected ? "border-[#619CD1]" : "border-transparent hover:border-gray-600"
          }`}
        >
          <div className="relative w-full aspect-[3/2] bg-gray-300 flex items-center justify-center">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={path}
              alt={label}
              className="w-full h-full object-contain"
              onError={(e) => {
                (e.target as HTMLImageElement).style.display = "none";
              }}
            />
            {isSelected && (
              <div className="absolute top-2 right-2 w-5 h-5 rounded-full bg-[#619CD1] border-2 border-[#7FB0DE] flex items-center justify-center">
                <CheckIcon className="w-3 h-3 text-white" />
              </div>
            )}
          </div>
        </button>
        {onDelete && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
            className="absolute top-2 left-2 w-5 h-5 bg-red-900/80 rounded-full text-white opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center text-[11px] font-black"
            title={t("propdesigner_remove_custom_template")}
          >
            &times;
          </button>
        )}
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-[110] flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm">
      <div className="bg-[#1c1c1c] border border-gray-800 rounded-xl shadow-2xl w-full max-w-[96rem] h-[85vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 flex items-center justify-between border-b border-gray-800">
          <h2 className="text-xl font-bold text-gray-100">{t("propdesigner_template_images")}</h2>
          <button
            onClick={onClose}
            className="w-8 h-8 flex items-center justify-center rounded hover:bg-gray-800 text-gray-300 text-lg font-bold"
            title={t("propdesigner_close")}
          >
            &times;
          </button>
        </div>

        <div className="flex-1 flex gap-5 p-5 min-h-0">
          {/* Template grid */}
          <div className="flex-1 overflow-y-auto min-w-0">
            {customTemplates.length > 0 && (
              <>
                <div className="text-[10px] font-black text-[#619CD1] uppercase tracking-widest mb-2">
                  {t("propdesigner_custom")}
                </div>
                <div className="grid grid-cols-2 gap-3 mb-5">
                  {customTemplates.map((tpl) =>
                    card(tpl.path, tpl.label, onDeleteCustomTemplate ? () => onDeleteCustomTemplate(tpl.id) : undefined),
                  )}
                </div>
              </>
            )}
            <div className="grid grid-cols-2 gap-3">
              {ALL_TEMPLATES.map((tpl) => card(tpl.path, tpl.label))}
            </div>
          </div>

          {/* Character detail pane */}
          <div className="w-[26rem] shrink-0 bg-[#242424] border border-gray-800 rounded-lg flex flex-col overflow-hidden">
            <div className="p-4 flex flex-col gap-3 overflow-y-auto">
              <div className="w-full aspect-[16/9] bg-gray-300 rounded flex items-center justify-center overflow-hidden">
                {imageUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={imageUrl} alt={prop?.name || t("propdesigner_character")} className="w-full h-full object-contain" />
                ) : (
                  <span className="text-[11px] text-gray-500">{t("propdesigner_no_design_sheet")}</span>
                )}
              </div>

              <div className="flex items-center gap-2">
                <span className="text-yellow-400 text-lg leading-none">★</span>
                <span className="text-base font-bold text-gray-100 truncate">
                  {prop?.name || t("propdesigner_no_character_selected")}
                </span>
              </div>

              {chips.length > 0 && (
                <div className="bg-black/40 rounded px-3 py-2 flex flex-wrap gap-x-4 gap-y-1">
                  {chips.map((c) => (
                    <span key={c} className="text-[11px] font-bold text-gray-200">
                      {c}
                    </span>
                  ))}
                </div>
              )}

              <div>
                <label className="block text-[11px] text-gray-400 mb-1">{t("propdesigner_character_design_prompt")}</label>
                <textarea
                  value={promptValue}
                  onChange={(e) => onPromptChange(e.target.value)}
                  rows={5}
                  disabled={!prop}
                  className="w-full bg-[#3a3a3a] border border-gray-700 rounded p-2 text-[11px] text-gray-200 focus:outline-none focus:ring-1 focus:ring-[#619CD1] resize-none disabled:opacity-50"
                />
              </div>
            </div>

            <div className="mt-auto p-4 border-t border-gray-800">
              <button
                onClick={onGenerate}
                disabled={!prop || isGenerating}
                className="w-full py-2.5 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-700 disabled:opacity-50 text-white text-sm font-bold rounded transition-colors"
              >
                {isGenerating ? t("propdesigner_generating") : t("propdesigner_generate_character")}
              </button>
              <p className="mt-2 text-[10px] text-gray-500 text-center">
                {selectedPaths.length > 0
                  ? `${selectedPaths.length}${t("propdesigner_templates_selected_suffix")}`
                  : t("propdesigner_no_template_selected")}
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
