"use client";

import React, { useState, useCallback } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { DetectedId } from "./types";

interface DetectionPanelProps {
  detectedIds: DetectedId[];
  onToggleCategory: (id: string) => void;
  onRemoveId: (id: string) => void;
  onDetectCharacters: (selectedIds?: string[]) => void;
  onDetectObjects: (selectedIds?: string[]) => void;
  onAddId: (id: string, category: "character" | "object") => void;
  isAnalyzingCharacters: boolean;
  isAnalyzingObjects: boolean;
  totalClips: number;
  /** Controlled by the parent so the sheet can reserve space for the collapsed rail. */
  isCollapsed: boolean;
  onToggleCollapse: (collapsed: boolean) => void;
}

export default function DetectionPanel({
  detectedIds,
  onToggleCategory,
  onRemoveId,
  onDetectCharacters,
  onDetectObjects,
  onAddId,
  isAnalyzingCharacters,
  isAnalyzingObjects,
  totalClips,
  isCollapsed,
  onToggleCollapse,
}: DetectionPanelProps) {
  const { t } = useLanguage();
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [newIdInput, setNewIdInput] = useState("");
  const [newIdCategory, setNewIdCategory] = useState<"character" | "object">("character");
  const [isAddingId, setIsAddingId] = useState(false);

  const toggleSelect = useCallback((id: string) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const characters = detectedIds.filter((d) => d.category === "character");
  const objects = detectedIds.filter((d) => d.category === "object");

  // "Select all" per section: selects every id in the section, or clears them if
  // they are already all selected.
  const toggleSelectAll = useCallback((ids: string[]) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      const allSelected = ids.length > 0 && ids.every(id => next.has(id));
      ids.forEach(id => (allSelected ? next.delete(id) : next.add(id)));
      return next;
    });
  }, []);

  const selectedCharacters = characters.filter(d => selectedIds.has(d.id));
  const selectedObjects = objects.filter(d => selectedIds.has(d.id));

  const handleDetectCharacters = () => {
    const ids = selectedCharacters.length > 0 ? selectedCharacters.map(d => d.id) : undefined;
    onDetectCharacters(ids);
  };

  const handleDetectObjects = () => {
    const ids = selectedObjects.length > 0 ? selectedObjects.map(d => d.id) : undefined;
    onDetectObjects(ids);
  };

  const handleRemove = (id: string) => {
    setSelectedIds(prev => { const next = new Set(prev); next.delete(id); return next; });
    onRemoveId(id);
  };

  const handleAddId = () => {
    const trimmed = newIdInput.trim().toUpperCase().replace(/\s+/g, "_");
    if (!trimmed) return;
    onAddId(trimmed, newIdCategory);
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
          className="w-7 h-7 flex items-center justify-center rounded-lg border border-white/[0.14] hover:border-white/[0.24] hover:bg-white/10 text-white/70 hover:text-white transition-colors"
          title={t("propdesigner_detected_ids_expand")}
        >
          <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="w-4 h-4">
            <path strokeLinecap="round" strokeLinejoin="round" d="m8.25 4.5 7.5 7.5-7.5 7.5" />
          </svg>
        </button>
        <span className="mt-3 text-[9px] font-black text-gray-400 uppercase tracking-widest [writing-mode:vertical-rl]">
          {t("propdesigner_detected_ids")}
        </span>
      </div>
      </div>
    );
  }

  // Expanded: overlays the page body rather than displacing it (#595). The track spans
  // the sheet so the panel can stick while scrolling; `h-fit` keeps the panel at content
  // height so it never stretches to the sheet's bottom. Overall height is bounded by the
  // capped ID list below.
  return (
    <div className="absolute left-0 top-0 bottom-0 z-40 w-96 pointer-events-none">
    <div className="sticky top-4 h-fit pointer-events-auto w-96 bg-gray-800 border border-gray-700 rounded-r-lg shadow-2xl flex flex-col">
      {/* Header */}
      <div className="px-4 pt-4 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-lg font-bold text-gray-100">{t("propdesigner_detected_character_ids")}</h3>
          <p className="text-[10px] text-gray-500 mt-0.5">
            {detectedIds.length}{t("propdesigner_detected_summary_mid")}{totalClips}{t("propdesigner_detected_summary_suffix")}
          </p>
        </div>
        <button
          onClick={() => onToggleCollapse(true)}
          className="shrink-0 w-7 h-7 flex items-center justify-center rounded-lg border border-white/[0.14] hover:border-white/[0.24] hover:bg-white/10 text-white/70 hover:text-white transition-colors"
          title={t("propdesigner_detected_ids_collapse")}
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
          className="px-3 py-1 rounded-full bg-[#619CD1] hover:bg-[#4A85BA] text-[11px] font-semibold text-white transition-colors"
        >
          {t("propdesigner_new_id")}
        </button>
      </div>

      {/* Capped rather than flex-1: the panel must stay short enough to be fully visible
          from wherever it starts, so the ID list scrolls internally instead of pushing
          the detect buttons below the fold. */}
      <div className="max-h-[40vh] overflow-y-auto px-4 py-3 space-y-5">
      {/* Character IDs */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-sm font-bold text-gray-100">
            {t("propdesigner_characters")} ({characters.length})
          </span>
          <button
            onClick={() => toggleSelectAll(characters.map((d) => d.id))}
            disabled={characters.length === 0}
            className="text-[10px] text-[#619CD1] hover:text-[#7FB3E0] disabled:opacity-40 disabled:text-gray-500 font-medium transition-colors"
          >
            {t("propdesigner_select_all")}
          </button>
        </div>
        <div className="space-y-2">
          {characters.length === 0 ? (
            <span className="text-xs text-gray-600 italic">{t("propdesigner_no_character_ids")}</span>
          ) : (
            characters.map((d) => (
              <IdRow
                key={d.id}
                id={d.id}
                occurrences={d.occurrences}
                isSelected={selectedIds.has(d.id)}
                onToggleSelect={() => toggleSelect(d.id)}
                onToggleCategory={() => onToggleCategory(d.id)}
                onRemove={() => handleRemove(d.id)}
                categoryHint={t("propdesigner_move_to_items")}
              />
            ))
          )}
        </div>
      </div>

      {/* Item IDs */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-sm font-bold text-gray-100">
            {t("propdesigner_items")} ({objects.length})
          </span>
          <button
            onClick={() => toggleSelectAll(objects.map((d) => d.id))}
            disabled={objects.length === 0}
            className="text-[10px] text-[#619CD1] hover:text-[#7FB3E0] disabled:opacity-40 disabled:text-gray-500 font-medium transition-colors"
          >
            {t("propdesigner_select_all")}
          </button>
        </div>
        <div className="space-y-2">
          {objects.length === 0 ? (
            <span className="text-xs text-gray-600 italic">{t("propdesigner_no_item_ids")}</span>
          ) : (
            objects.map((d) => (
              <IdRow
                key={d.id}
                id={d.id}
                occurrences={d.occurrences}
                isSelected={selectedIds.has(d.id)}
                onToggleSelect={() => toggleSelect(d.id)}
                onToggleCategory={() => onToggleCategory(d.id)}
                onRemove={() => handleRemove(d.id)}
                categoryHint={t("propdesigner_move_to_characters")}
              />
            ))
          )}
        </div>
      </div>
      </div>

      {/* Add manual ID */}
      {isAddingId && (
      <div className="px-4 py-3 border-t border-gray-700 space-y-2">
        <input
          type="text"
          value={newIdInput}
          onChange={(e) => setNewIdInput(e.target.value.toUpperCase())}
          onKeyDown={(e) => e.key === "Enter" && handleAddId()}
          placeholder="ADD_NEW_ID"
          className="w-full bg-gray-900/60 border border-gray-600 rounded px-2 py-1.5 text-xs font-mono text-gray-300 placeholder-gray-600 focus:ring-1 focus:ring-teal-500 outline-none"
        />
        <div className="flex items-center gap-2">
        <button
          onClick={() => setNewIdCategory((c) => (c === "character" ? "object" : "character"))}
          className={`px-2 py-1 rounded-lg text-[10px] font-semibold border transition-colors ${
            newIdCategory === "character"
              ? "bg-[#619CD1]/15 border-[#619CD1]/50 text-[#619CD1]"
              : "bg-amber-500/15 border-amber-500/50 text-amber-400"
          }`}
          title={t("propdesigner_toggle_category")}
        >
          {newIdCategory === "character" ? t("propdesigner_characters") : t("propdesigner_items")}
        </button>
        <button
          onClick={handleAddId}
          disabled={!newIdInput.trim()}
          className="ml-auto px-3 py-1 bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-40 text-white rounded-lg text-xs font-semibold transition-colors"
        >
          {t("propdesigner_add")}
        </button>
        </div>
      </div>
      )}

      {/* Detect actions. Checked IDs scope the run; with none checked, all run. */}
      <div className="px-4 py-3 border-t border-gray-700 space-y-2">
        <button
          onClick={handleDetectCharacters}
          disabled={isAnalyzingCharacters || isAnalyzingObjects || characters.length === 0}
          className="w-full px-3 py-2 bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-40 text-white rounded-lg text-xs font-semibold transition-colors flex items-center justify-center gap-1.5"
        >
          {isAnalyzingCharacters ? (
            <>
              <svg className="animate-spin h-3 w-3" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
              {t("propdesigner_analyzing")}
            </>
          ) : (
            selectedCharacters.length > 0
              ? `${t("propdesigner_detect_selected_characters")} (${selectedCharacters.length})`
              : `${t("propdesigner_detect_all_characters")} (${characters.length})`
          )}
        </button>
        <button
          onClick={handleDetectObjects}
          disabled={isAnalyzingCharacters || isAnalyzingObjects || objects.length === 0}
          className="w-full px-3 py-2 bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-white rounded-lg text-xs font-semibold transition-colors flex items-center justify-center gap-1.5"
        >
          {isAnalyzingObjects ? (
            <>
              <svg className="animate-spin h-3 w-3" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
              {t("propdesigner_analyzing")}
            </>
          ) : (
            selectedObjects.length > 0
              ? `${t("propdesigner_detect_selected_items")} (${selectedObjects.length})`
              : `${t("propdesigner_detect_all_items")} (${objects.length})`
          )}
        </button>
      </div>
    </div>
    </div>
  );
}

// One checkbox row in the detected-ID sidebar. Clicking the name toggles the ID
// between the Characters and Items sections; the trailing x removes it.
function IdRow({
  id,
  occurrences,
  isSelected,
  onToggleSelect,
  onToggleCategory,
  onRemove,
  categoryHint,
}: {
  id: string;
  occurrences: number;
  isSelected: boolean;
  onToggleSelect: () => void;
  onToggleCategory: () => void;
  onRemove: () => void;
  categoryHint: string;
}) {
  const { t } = useLanguage();
  return (
    <div className="group flex items-center gap-2 rounded-full bg-[#DCE9F8] hover:bg-[#CFE0F5] pl-2 pr-1 py-1.5 transition-colors">
      <button onClick={onToggleSelect} className="shrink-0 flex items-center" title={isSelected ? t("propdesigner_deselect") : t("propdesigner_select_for_detection")}>
        <span
          className={`w-4 h-4 rounded-sm border-2 flex items-center justify-center transition-colors ${
            isSelected ? "bg-[#619CD1] border-[#619CD1]" : "bg-white border-gray-400"
          }`}
        >
          {isSelected && (
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="w-3 h-3 text-white">
              <path fillRule="evenodd" d="M19.916 4.626a.75.75 0 0 1 .208 1.04l-9 13.5a.75.75 0 0 1-1.154.114l-6-6a.75.75 0 0 1 1.06-1.06l5.353 5.353 8.493-12.74a.75.75 0 0 1 1.04-.207Z" clipRule="evenodd" />
            </svg>
          )}
        </span>
      </button>
      <button
        onClick={onToggleCategory}
        className="flex-1 min-w-0 text-center text-[11px] font-bold text-gray-800 truncate"
        title={`${t("propdesigner_appears_in_prefix")}${occurrences}${t("propdesigner_appears_in_suffix")}${categoryHint}`}
      >
        {id}
      </button>
      <button
        onClick={onRemove}
        className="shrink-0 w-5 h-5 rounded-full opacity-0 group-hover:opacity-100 hover:bg-red-500/20 text-gray-600 hover:text-red-700 text-[11px] font-black transition-all"
        title={t("propdesigner_remove_from_detection")}
      >
        &times;
      </button>
    </div>
  );
}