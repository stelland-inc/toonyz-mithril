"use client";

import React, { useState, useCallback } from "react";
import { useLanguage } from "@/contexts/LanguageContext";

export interface BgDetectionEntry {
  id: string;
  name: string;
  /** Number of reference-view slots that already hold an image. */
  generatedCount: number;
  /** Total reference-view slots for this background. */
  totalCount: number;
  /** Whether a master reference exists — drives the Generate/Regenerate wording. */
  hasReference: boolean;
  /** Storyboard context for this location. Shown once here instead of on every angle card. */
  context?: string;
}

interface BgDetectionPanelProps {
  backgrounds: BgDetectionEntry[];
  /** Runs generation. Receives the checked ids, or undefined when nothing is checked. */
  onGenerateSelected: (selectedIds?: string[]) => void;
  onAddBackground: (name: string) => void;
  onRemoveBackground: (id: string) => void;
  isGenerating: boolean;
  /** Controlled by the parent so the sheet can reserve space for the collapsed rail. */
  isCollapsed: boolean;
  onToggleCollapse: (collapsed: boolean) => void;
}

/**
 * The 탐지된 배경 ID sidebar (#596). Mirrors PropDesigner's DetectionPanel (#595):
 * an overlay panel on the left edge of the sheet whose checkboxes scope generation
 * to a subset of backgrounds. With nothing checked, generation covers every
 * background, matching the pre-#596 behaviour.
 */
export default function BgDetectionPanel({
  backgrounds,
  onGenerateSelected,
  onAddBackground,
  onRemoveBackground,
  isGenerating,
  isCollapsed,
  onToggleCollapse,
}: BgDetectionPanelProps) {
  const { t } = useLanguage();
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [newIdInput, setNewIdInput] = useState("");
  const [isAddingId, setIsAddingId] = useState(false);
  const [openContextId, setOpenContextId] = useState<string | null>(null);

  const toggleSelect = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  // Selects every background, or clears them if they are already all selected.
  const toggleSelectAll = useCallback((ids: string[]) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      const allSelected = ids.length > 0 && ids.every((id) => next.has(id));
      ids.forEach((id) => (allSelected ? next.delete(id) : next.add(id)));
      return next;
    });
  }, []);

  const selected = backgrounds.filter((b) => selectedIds.has(b.id));

  // Every checked background already carrying a master reference means this run is a
  // regeneration, so the button says so (#596).
  const isRegenerate =
    selected.length > 0
      ? selected.every((b) => b.hasReference)
      : backgrounds.length > 0 && backgrounds.every((b) => b.hasReference);

  const handleGenerate = () => {
    onGenerateSelected(selected.length > 0 ? selected.map((b) => b.id) : undefined);
  };

  const handleRemove = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
    onRemoveBackground(id);
  };

  const handleAddId = () => {
    const trimmed = newIdInput.trim();
    if (!trimmed) return;
    onAddBackground(trimmed);
    setNewIdInput("");
  };

  // Collapsed: narrow rail over the left edge of the sheet. The track spans the sheet
  // so the rail can stick while scrolling; `h-fit` keeps the rail itself at content
  // height so it never stretches to the sheet's bottom.
  if (isCollapsed) {
    return (
      <div className="absolute left-0 top-0 bottom-0 z-40 w-10 pointer-events-none">
        <div className="sticky top-4 h-fit pointer-events-auto w-10 bg-gray-800 border border-gray-700 rounded-r-lg shadow-2xl flex flex-col items-center py-3">
          <button
            onClick={() => onToggleCollapse(false)}
            className="w-7 h-7 flex items-center justify-center rounded border border-gray-700 hover:bg-gray-800 text-gray-300"
            title={t("bgsheet_panel_expand")}
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="w-4 h-4">
              <path strokeLinecap="round" strokeLinejoin="round" d="m8.25 4.5 7.5 7.5-7.5 7.5" />
            </svg>
          </button>
          <span className="mt-3 text-[9px] font-black text-gray-400 uppercase tracking-widest [writing-mode:vertical-rl]">
            {t("bgsheet_panel_rail_title")}
          </span>
        </div>
      </div>
    );
  }

  // Expanded: overlays the page body rather than displacing it (#595/#596).
  return (
    <div className="absolute left-0 top-0 bottom-0 z-40 w-96 pointer-events-none">
      <div className="sticky top-4 h-fit pointer-events-auto w-96 bg-gray-800 border border-gray-700 rounded-r-lg shadow-2xl flex flex-col">
        {/* Header */}
        <div className="px-4 pt-4 flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-lg font-bold text-gray-100">{t("bgsheet_panel_title")}</h3>
            <p className="text-[10px] text-gray-500 mt-0.5">{backgrounds.length}{t("bgsheet_panel_count_suffix")}</p>
          </div>
          <button
            onClick={() => onToggleCollapse(true)}
            className="shrink-0 w-7 h-7 flex items-center justify-center rounded border border-gray-700 hover:bg-gray-800 text-gray-300"
            title={t("bgsheet_panel_collapse")}
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="w-4 h-4">
              <path strokeLinecap="round" strokeLinejoin="round" d="m15.75 19.5-7.5-7.5 7.5-7.5" />
            </svg>
          </button>
        </div>

        {/* + NEW ID */}
        <div className="px-4 pt-3 flex justify-end">
          <button
            onClick={() => setIsAddingId((v) => !v)}
            className="px-3 py-1 rounded-full bg-[#8FA9D8] hover:bg-[#7E9BD0] text-[11px] font-black text-gray-900 transition-colors"
          >
            {t("bgsheet_panel_new_id")}
          </button>
        </div>

        {/* Capped rather than flex-1 so the generate button stays above the fold; the
            list scrolls internally instead. */}
        <div className="max-h-[45vh] overflow-y-auto px-4 py-3 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-sm font-bold text-gray-100">Backgrounds ({backgrounds.length})</span>
            <button
              onClick={() => toggleSelectAll(backgrounds.map((b) => b.id))}
              disabled={backgrounds.length === 0}
              className="text-[10px] text-gray-400 hover:text-gray-200 disabled:opacity-40 transition-colors"
            >
              {t("bgsheet_select_all")}
            </button>
          </div>
          <div className="space-y-2">
            {backgrounds.length === 0 ? (
              <span className="text-xs text-gray-600 italic">{t("bgsheet_none_detected")}</span>
            ) : (
              backgrounds.map((b) => (
                <BgRow
                  key={b.id}
                  name={b.name}
                  generatedCount={b.generatedCount}
                  totalCount={b.totalCount}
                  isSelected={selectedIds.has(b.id)}
                  context={b.context}
                  isContextOpen={openContextId === b.id}
                  onToggleContext={() => setOpenContextId((cur) => (cur === b.id ? null : b.id))}
                  onToggleSelect={() => toggleSelect(b.id)}
                  onRemove={() => handleRemove(b.id)}
                />
              ))
            )}
          </div>
        </div>

        {/* Add manual background */}
        {isAddingId && (
          <div className="px-4 py-3 border-t border-gray-700 space-y-2">
            <input
              type="text"
              value={newIdInput}
              onChange={(e) => setNewIdInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAddId()}
              placeholder={t("bgsheet_panel_new_id_placeholder")}
              className="w-full bg-gray-900/60 border border-gray-600 rounded px-2 py-1.5 text-xs text-gray-300 placeholder-gray-600 focus:ring-1 focus:ring-[#619CD1] outline-none"
            />
            <button
              onClick={handleAddId}
              disabled={!newIdInput.trim()}
              className="w-full px-3 py-1 bg-gray-700 hover:bg-gray-600 disabled:opacity-40 text-gray-300 rounded text-xs font-bold transition-colors"
            >
              {t("bgsheet_panel_add")}
            </button>
          </div>
        )}

        {/* Generate action. Checked backgrounds scope the run; with none checked, all run. */}
        <div className="px-4 py-3 border-t border-gray-700">
          <button
            onClick={handleGenerate}
            disabled={isGenerating || backgrounds.length === 0}
            className="w-full px-3 py-2 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-700 disabled:opacity-50 text-white rounded text-xs font-bold transition-colors flex items-center justify-center gap-1.5"
          >
            {isGenerating ? (
              <>
                <svg className="animate-spin h-3 w-3" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                </svg>
                {t("bgsheet_generating")}
              </>
            ) : selected.length > 0 ? (
              `${isRegenerate ? t("bgsheet_regenerate_selected") : t("bgsheet_generate_selected")} (${selected.length})`
            ) : (
              `${isRegenerate ? t("bgsheet_regenerate_all") : t("bgsheet_generate_all")} (${backgrounds.length})`
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

// One checkbox row in the detected-background sidebar. The trailing x removes the
// background from the sheet.
function BgRow({
  name,
  generatedCount,
  totalCount,
  isSelected,
  context,
  isContextOpen,
  onToggleContext,
  onToggleSelect,
  onRemove,
}: {
  name: string;
  generatedCount: number;
  totalCount: number;
  isSelected: boolean;
  context?: string;
  isContextOpen: boolean;
  onToggleContext: () => void;
  onToggleSelect: () => void;
  onRemove: () => void;
}) {
  const { t } = useLanguage();
  return (
    <div>
    <div className="group flex items-center gap-2 rounded-full bg-[#DCE9F8] hover:bg-[#CFE0F5] pl-2 pr-1 py-1.5 transition-colors">
      <input
        type="checkbox"
        checked={isSelected}
        onChange={onToggleSelect}
        className="shrink-0 w-4 h-4 accent-[#619CD1] cursor-pointer"
      />
      <span
        onClick={onToggleContext}
        className="flex-1 min-w-0 truncate text-center text-xs font-bold text-gray-900 cursor-pointer"
        title={name}
      >
        {name}
        {context ? <span className="ml-1 text-[#619CD1]">{isContextOpen ? "▴" : "▾"}</span> : null}
      </span>
      <span className="shrink-0 text-[10px] font-mono text-gray-600">
        {generatedCount}/{totalCount}
      </span>
      <button
        onClick={onRemove}
        className="shrink-0 w-5 h-5 flex items-center justify-center rounded-full text-gray-500 hover:text-red-600 hover:bg-red-500/10 opacity-0 group-hover:opacity-100 transition-opacity"
        title={t("bgsheet_remove_background")}
      >
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="w-3 h-3">
          <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
        </svg>
      </button>
    </div>
    {isContextOpen && (
      <div className="mt-1 mx-2 rounded-lg bg-gray-900/60 border border-gray-700 px-3 py-2 max-h-40 overflow-y-auto">
        <p className="text-[11px] leading-relaxed text-gray-300 whitespace-pre-wrap">
          {context || "-"}
        </p>
      </div>
    )}
    </div>
  );
}
