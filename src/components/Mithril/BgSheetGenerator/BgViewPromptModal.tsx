"use client";

import React, { useEffect, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import PromptReadingBadge from "../shared/PromptReadingBadge";

interface BgViewPromptModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** Slot label, e.g. "1-3". */
  slotLabel: string;
  backgroundName: string;
  imageSrc: string | null;
  /** Canonical English — the text the provider receives. */
  prompt: string;
  /** Persists the edited prompt back onto the image slot. */
  onPromptChange: (prompt: string) => void;
  /** Regenerates this one slot with the edited prompt. */
  onRegenerate: (prompt: string) => void;
  isGenerating: boolean;
  /**
   * #804 reading layer. When present the editor shows `reading.text` — a Korean
   * rendering of `prompt` — and an edit is translated back on the way out.
   * Both callbacks still receive English unless the director actually typed.
   */
  reading?: {
    text: string;
    isLoading: boolean;
    isTranslated: boolean;
    registerNode: (el: HTMLElement | null) => void;
  };
}

/**
 * The reference-view prompt popup (#596). Clicking a generated reference-view image
 * opens this dialog to edit that slot's prompt and regenerate just that image —
 * previously only reachable through the small inline prompt toggle under the card.
 *
 * The prompt is edited locally and pushed up on regenerate or save, so an abandoned
 * edit does not mutate the sheet.
 */
export default function BgViewPromptModal({
  isOpen,
  onClose,
  slotLabel,
  backgroundName,
  imageSrc,
  prompt,
  onPromptChange,
  onRegenerate,
  isGenerating,
  reading,
}: BgViewPromptModalProps) {
  const { t } = useLanguage();
  const [draft, setDraft] = useState(prompt);
  // Whether the director actually typed. Without this, opening the dialog on a
  // Korean rendering and pressing Regenerate would translate that rendering
  // back into English — replacing the prompt with a paraphrase of itself.
  const [isDirty, setIsDirty] = useState(false);

  const displaySource = reading ? reading.text : prompt;

  // Re-seed whenever the dialog opens on a different slot, and again if the
  // Korean rendering lands after opening — but never over live typing.
  useEffect(() => {
    if (!isOpen || isDirty) return;
    setDraft(displaySource);
  }, [isOpen, isDirty, displaySource, slotLabel]);

  // A fresh dialog is never dirty, even when it reuses the same mounted node.
  useEffect(() => {
    setIsDirty(false);
  }, [isOpen, slotLabel]);

  if (!isOpen) return null;

  // An untouched draft is the rendering, not an edit — hand back the canonical
  // English so nothing round-trips. Only a real edit goes out as typed, for the
  // caller to translate.
  const outgoingPrompt = () => (isDirty ? draft : prompt);

  // Only `onRegenerate` fires here. It commits the draft itself — a Korean
  // draft has to round-trip to English before it can be generated from, and
  // calling `onPromptChange` as well would start a second, redundant commit.
  const handleRegenerate = () => {
    onRegenerate(outgoingPrompt());
  };

  const handleSave = () => {
    // Nothing typed means nothing to persist; the canonical prompt already
    // holds what this dialog was showing.
    if (isDirty) onPromptChange(draft);
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/70 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl max-h-[90vh] overflow-y-auto bg-gray-900 border border-gray-700 rounded-xl shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3 border-b border-gray-700">
          <div className="min-w-0">
            <h3 className="text-base font-bold text-gray-100 truncate">
              {backgroundName} — {slotLabel}
            </h3>
            <p className="text-[10px] text-gray-500 mt-0.5">{t("bgsheet_view_modal_hint")}</p>
          </div>
          <button
            onClick={onClose}
            className="shrink-0 w-7 h-7 flex items-center justify-center rounded border border-gray-700 hover:bg-gray-800 text-gray-300"
            title={t("close")}
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="w-4 h-4">
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 p-5">
          {/* Image */}
          <div className="relative aspect-video rounded-lg overflow-hidden border border-gray-700 bg-gray-800">
            {imageSrc ? (
              <img src={imageSrc} alt={slotLabel} className="w-full h-full object-contain" />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center text-xs text-gray-500">
                {t("bgsheet_no_image_yet")}
              </div>
            )}
            {isGenerating && (
              <div className="absolute inset-0 bg-black/60 flex flex-col items-center justify-center backdrop-blur-sm">
                <div className="animate-spin rounded-full h-6 w-6 border-t-2 border-b-2 border-[#619CD1]" />
                <span className="mt-2 text-xs text-white">{t("bgsheet_generating")}</span>
              </div>
            )}
          </div>

          {/* Prompt editor */}
          <div className="flex flex-col gap-3" ref={reading?.registerNode}>
            <div className="flex items-center gap-2">
              <label className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">{t("bgsheet_prompt")}</label>
              {reading?.isTranslated && <PromptReadingBadge englishText={prompt} />}
              {reading?.isLoading && (
                <span className="text-[10px] text-gray-500">{t("prompt_translate_translating")}</span>
              )}
            </div>
            <textarea
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value);
                setIsDirty(true);
              }}
              disabled={!!reading?.isLoading}
              rows={10}
              placeholder={t("bgsheet_view_prompt_placeholder")}
              className="flex-1 w-full bg-gray-800 border border-gray-600 rounded-lg px-3 py-2 text-xs text-gray-200 placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-[#619CD1] resize-none disabled:opacity-60"
            />

            <div className="flex gap-2">
              <button
                onClick={handleSave}
                disabled={isGenerating}
                className="flex-1 px-3 py-2 bg-gray-700 hover:bg-gray-600 disabled:opacity-50 text-gray-200 rounded-lg text-xs font-bold transition-colors"
              >
                {t("bgsheet_save")}
              </button>
              <button
                onClick={handleRegenerate}
                disabled={isGenerating || !draft.trim()}
                className="flex-1 px-3 py-2 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-700 disabled:opacity-50 text-white rounded-lg text-xs font-bold transition-colors"
              >
                {imageSrc ? t("bgsheet_regenerate") : t("bgsheet_generate")}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
