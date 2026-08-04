"use client";

import React, { useState, useCallback } from "react";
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
          className="w-7 h-7 flex items-center justify-center rounded border border-gray-700 hover:bg-gray-800 text-gray-300"
          title="Expand detected IDs"
        >
          <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="w-4 h-4">
            <path strokeLinecap="round" strokeLinejoin="round" d="m8.25 4.5 7.5 7.5-7.5 7.5" />
          </svg>
        </button>
        <span className="mt-3 text-[9px] font-black text-gray-400 uppercase tracking-widest [writing-mode:vertical-rl]">
          Detected IDs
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
          <h3 className="text-lg font-bold text-gray-100">Detected Character IDs</h3>
          <p className="text-[10px] text-gray-500 mt-0.5">
            {detectedIds.length} IDs across {totalClips} clips
          </p>
        </div>
        <button
          onClick={() => onToggleCollapse(true)}
          className="shrink-0 w-7 h-7 flex items-center justify-center rounded border border-gray-700 hover:bg-gray-800 text-gray-300"
          title="Collapse"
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
          + NEW ID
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
            Characters ({characters.length})
          </span>
          <button
            onClick={() => toggleSelectAll(characters.map((d) => d.id))}
            disabled={characters.length === 0}
            className="text-[10px] text-gray-400 hover:text-gray-200 disabled:opacity-40 transition-colors"
          >
            Select All
          </button>
        </div>
        <div className="space-y-2">
          {characters.length === 0 ? (
            <span className="text-xs text-gray-600 italic">No character IDs detected</span>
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
                categoryHint="Click to move to Items."
              />
            ))
          )}
        </div>
      </div>

      {/* Item IDs */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-sm font-bold text-gray-100">
            Items ({objects.length})
          </span>
          <button
            onClick={() => toggleSelectAll(objects.map((d) => d.id))}
            disabled={objects.length === 0}
            className="text-[10px] text-gray-400 hover:text-gray-200 disabled:opacity-40 transition-colors"
          >
            Select All
          </button>
        </div>
        <div className="space-y-2">
          {objects.length === 0 ? (
            <span className="text-xs text-gray-600 italic">No item IDs detected</span>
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
                categoryHint="Click to move to Characters."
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
          className={`px-2 py-1 rounded text-[10px] font-bold border transition-colors ${
            newIdCategory === "character"
              ? "bg-blue-900/40 border-blue-600 text-blue-300"
              : "bg-teal-900/40 border-teal-700 text-teal-300"
          }`}
          title="Toggle category"
        >
          {newIdCategory === "character" ? "Character" : "Item"}
        </button>
        <button
          onClick={handleAddId}
          disabled={!newIdInput.trim()}
          className="ml-auto px-3 py-1 bg-gray-700 hover:bg-gray-600 disabled:opacity-40 text-gray-300 rounded text-xs font-bold transition-colors"
        >
          + Add
        </button>
        </div>
      </div>
      )}

      {/* Detect actions. Checked IDs scope the run; with none checked, all run. */}
      <div className="px-4 py-3 border-t border-gray-700 space-y-2">
        <button
          onClick={handleDetectCharacters}
          disabled={isAnalyzingCharacters || isAnalyzingObjects || characters.length === 0}
          className="w-full px-3 py-2 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-700 disabled:opacity-50 text-white rounded text-xs font-bold transition-colors flex items-center justify-center gap-1.5"
        >
          {isAnalyzingCharacters ? (
            <>
              <svg className="animate-spin h-3 w-3" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
              Analyzing...
            </>
          ) : (
            selectedCharacters.length > 0
              ? `Detect Selected Characters (${selectedCharacters.length})`
              : `Detect All Characters (${characters.length})`
          )}
        </button>
        <button
          onClick={handleDetectObjects}
          disabled={isAnalyzingCharacters || isAnalyzingObjects || objects.length === 0}
          className="w-full px-3 py-2 bg-teal-700 hover:bg-teal-600 disabled:bg-gray-700 disabled:opacity-50 text-white rounded text-xs font-bold transition-colors flex items-center justify-center gap-1.5"
        >
          {isAnalyzingObjects ? (
            <>
              <svg className="animate-spin h-3 w-3" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
              Analyzing...
            </>
          ) : (
            selectedObjects.length > 0
              ? `Detect Selected Items (${selectedObjects.length})`
              : `Detect All Items (${objects.length})`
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
  return (
    <div className="group flex items-center gap-2 rounded-full bg-[#DCE9F8] hover:bg-[#CFE0F5] pl-2 pr-1 py-1.5 transition-colors">
      <button onClick={onToggleSelect} className="shrink-0 flex items-center" title={isSelected ? "Deselect" : "Select for detection"}>
        <span
          className={`w-4 h-4 rounded-sm border-2 flex items-center justify-center transition-colors ${
            isSelected ? "bg-[#3B6FB5] border-[#3B6FB5]" : "bg-white border-gray-400"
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
        title={`Appears in ${occurrences} clip(s). ${categoryHint}`}
      >
        {id}
      </button>
      <button
        onClick={onRemove}
        className="shrink-0 w-5 h-5 rounded-full opacity-0 group-hover:opacity-100 hover:bg-red-500/20 text-gray-600 hover:text-red-700 text-[11px] font-black transition-all"
        title="Remove from detection"
      >
        &times;
      </button>
    </div>
  );
}