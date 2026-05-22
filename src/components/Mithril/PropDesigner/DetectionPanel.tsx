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
}: DetectionPanelProps) {
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [newIdInput, setNewIdInput] = useState("");
  const [newIdCategory, setNewIdCategory] = useState<"character" | "object">("character");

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

  return (
    <div className="bg-gray-800/50 border border-gray-700 rounded-lg p-4 space-y-4">
      {/* Header */}
      <div className="flex justify-between items-center">
        <div>
          <h3 className="text-lg font-bold text-gray-200">Detected IDs</h3>
          <p className="text-xs text-gray-500 mt-0.5">
            Found {detectedIds.length} IDs across {totalClips} clips. Check to select, click name to toggle category, &times; to remove.
          </p>
        </div>
      </div>

      {/* Character IDs */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-black text-[#DB2777] uppercase tracking-widest">
            Characters ({characters.length})
          </span>
          <button
            onClick={handleDetectCharacters}
            disabled={isAnalyzingCharacters || isAnalyzingObjects || characters.length === 0}
            className="px-3 py-1.5 bg-[#DB2777] hover:bg-[#BE185D] disabled:bg-gray-700 disabled:opacity-50 text-white rounded text-xs font-bold transition-colors flex items-center gap-1.5"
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
              <>
                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3 h-3">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 6a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0ZM4.501 20.118a7.5 7.5 0 0 1 14.998 0A17.933 17.933 0 0 1 12 21.75c-2.676 0-5.216-.584-7.499-1.632Z" />
                </svg>
                {selectedCharacters.length > 0
                  ? `Detect Selected (${selectedCharacters.length})`
                  : `Detect All (${characters.length})`}
              </>
            )}
          </button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {characters.length === 0 ? (
            <span className="text-xs text-gray-600 italic">No character IDs detected</span>
          ) : (
            characters.map((d) => {
              const isSelected = selectedIds.has(d.id);
              return (
                <div
                  key={d.id}
                  className={`flex items-center rounded overflow-hidden border transition-colors ${
                    isSelected
                      ? "bg-pink-800/50 border-pink-500"
                      : "bg-pink-900/30 border-pink-800/50"
                  }`}
                >
                  <button
                    onClick={() => toggleSelect(d.id)}
                    className="pl-1.5 pr-1 py-0.5 flex items-center"
                    title={isSelected ? "Deselect" : "Select for detection"}
                  >
                    <span className={`w-3 h-3 rounded-sm border flex items-center justify-center transition-colors ${
                      isSelected ? "bg-pink-500 border-pink-400" : "border-pink-600 bg-transparent"
                    }`}>
                      {isSelected && (
                        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="w-2.5 h-2.5 text-white">
                          <path fillRule="evenodd" d="M19.916 4.626a.75.75 0 0 1 .208 1.04l-9 13.5a.75.75 0 0 1-1.154.114l-6-6a.75.75 0 0 1 1.06-1.06l5.353 5.353 8.493-12.74a.75.75 0 0 1 1.04-.207Z" clipRule="evenodd" />
                        </svg>
                      )}
                    </span>
                  </button>
                  <button
                    onClick={() => onToggleCategory(d.id)}
                    className="text-[10px] text-pink-300 font-mono italic px-1.5 py-0.5 hover:bg-pink-800/50 transition-colors"
                    title={`Appears in ${d.occurrences} clip(s). Click to move to Objects.`}
                  >
                    {d.id}
                    <span className="ml-1 text-[8px] text-pink-500">({d.occurrences})</span>
                  </button>
                  <button
                    onClick={() => handleRemove(d.id)}
                    className="px-1 border-l border-pink-800/50 hover:bg-red-900/50 text-pink-500 text-[10px] font-black transition-colors"
                    title="Remove from detection"
                  >
                    &times;
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Object IDs */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-black text-teal-500 uppercase tracking-widest">
            Objects ({objects.length})
          </span>
          <button
            onClick={handleDetectObjects}
            disabled={isAnalyzingCharacters || isAnalyzingObjects || objects.length === 0}
            className="px-3 py-1.5 bg-teal-700 hover:bg-teal-600 disabled:bg-gray-700 disabled:opacity-50 text-white rounded text-xs font-bold transition-colors flex items-center gap-1.5"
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
              <>
                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3 h-3">
                  <path strokeLinecap="round" strokeLinejoin="round" d="m21 7.5-9-5.25L3 7.5m18 0-9 5.25m9-5.25v9l-9 5.25M3 7.5l9 5.25M3 7.5v9l9 5.25m0-9v9" />
                </svg>
                {selectedObjects.length > 0
                  ? `Detect Selected (${selectedObjects.length})`
                  : `Detect All (${objects.length})`}
              </>
            )}
          </button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {objects.length === 0 ? (
            <span className="text-xs text-gray-600 italic">No object IDs detected</span>
          ) : (
            objects.map((d) => {
              const isSelected = selectedIds.has(d.id);
              return (
                <div
                  key={d.id}
                  className={`flex items-center rounded overflow-hidden border transition-colors ${
                    isSelected
                      ? "bg-teal-800/50 border-teal-500"
                      : "bg-teal-900/30 border-teal-800/50"
                  }`}
                >
                  <button
                    onClick={() => toggleSelect(d.id)}
                    className="pl-1.5 pr-1 py-0.5 flex items-center"
                    title={isSelected ? "Deselect" : "Select for detection"}
                  >
                    <span className={`w-3 h-3 rounded-sm border flex items-center justify-center transition-colors ${
                      isSelected ? "bg-teal-500 border-teal-400" : "border-teal-600 bg-transparent"
                    }`}>
                      {isSelected && (
                        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="w-2.5 h-2.5 text-white">
                          <path fillRule="evenodd" d="M19.916 4.626a.75.75 0 0 1 .208 1.04l-9 13.5a.75.75 0 0 1-1.154.114l-6-6a.75.75 0 0 1 1.06-1.06l5.353 5.353 8.493-12.74a.75.75 0 0 1 1.04-.207Z" clipRule="evenodd" />
                        </svg>
                      )}
                    </span>
                  </button>
                  <button
                    onClick={() => onToggleCategory(d.id)}
                    className="text-[10px] text-teal-300 font-mono italic px-1.5 py-0.5 hover:bg-teal-800/50 transition-colors"
                    title={`Appears in ${d.occurrences} clip(s). Click to move to Characters.`}
                  >
                    {d.id}
                    <span className="ml-1 text-[8px] text-teal-500">({d.occurrences})</span>
                  </button>
                  <button
                    onClick={() => handleRemove(d.id)}
                    className="px-1 border-l border-teal-800/50 hover:bg-red-900/50 text-teal-500 text-[10px] font-black transition-colors"
                    title="Remove from detection"
                  >
                    &times;
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Add manual ID */}
      <div className="flex items-center gap-2 pt-2 border-t border-gray-700">
        <input
          type="text"
          value={newIdInput}
          onChange={(e) => setNewIdInput(e.target.value.toUpperCase())}
          onKeyDown={(e) => e.key === "Enter" && handleAddId()}
          placeholder="ADD_NEW_ID"
          className="flex-1 bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs font-mono text-gray-300 placeholder-gray-600 focus:ring-1 focus:ring-teal-500 outline-none"
        />
        <button
          onClick={() => setNewIdCategory((c) => (c === "character" ? "object" : "character"))}
          className={`px-2 py-1 rounded text-[10px] font-bold border transition-colors ${
            newIdCategory === "character"
              ? "bg-pink-900/40 border-pink-700 text-pink-300"
              : "bg-teal-900/40 border-teal-700 text-teal-300"
          }`}
          title="Toggle category"
        >
          {newIdCategory === "character" ? "Character" : "Object"}
        </button>
        <button
          onClick={handleAddId}
          disabled={!newIdInput.trim()}
          className="px-2 py-1 bg-gray-700 hover:bg-gray-600 disabled:opacity-40 text-gray-300 rounded text-xs font-bold transition-colors"
        >
          + Add
        </button>
      </div>

      {/* Help text */}
      <div className="text-[9px] text-gray-600 bg-gray-900/50 rounded p-2">
        <strong>Tip:</strong> Check IDs to detect only those items. With none checked, all are detected. Click an ID name to switch between Character/Object. Use &ldquo;+ Add&rdquo; to manually add IDs missing from the IDConverter.
      </div>
    </div>
  );
}