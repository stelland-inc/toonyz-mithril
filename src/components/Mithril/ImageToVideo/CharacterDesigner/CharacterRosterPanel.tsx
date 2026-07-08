"use client";

import React, { useState, useRef } from 'react';
import { Trash2, Pencil, RefreshCw, Check, X, Sparkles, Plus } from 'lucide-react';
import type { CharacterRosterEntry } from '../../services/firestore/panelColorizer';
import type { MangaPage } from '../ImageSplitter/types';

interface CharacterRosterPanelProps {
  roster: CharacterRosterEntry[];
  orphanedIds?: Set<string>;
  isMutating: boolean;
  pages: MangaPage[];
  artDirection: string;
  onArtDirectionChange: (v: string) => void;
  isSuggestingPalette: boolean;
  onAddCharacter: (name: string, description?: string) => Promise<void>;
  onSuggestCast: () => void;
  onRerollCharacter: (characterId: string) => void;
  onUpdateColor: (characterId: string, role: string, hex: string) => void;
  onRename: (id: string, newName: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onMerge: (sourceId: string, targetId: string) => Promise<void>;
  onRePickReference: (characterId: string, panelId: string, pageId: string) => Promise<void>;
  onGenerateSheet: (characterId: string) => Promise<void>;
}

// SpinnerIcon inline to avoid dependency on lucide-react (matches ImageSplitter style)
const SpinnerIcon: React.FC<{ className?: string }> = ({ className }) => (
  <svg
    className={`animate-spin ${className}`}
    xmlns="http://www.w3.org/2000/svg"
    fill="none"
    viewBox="0 0 24 24"
  >
    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
    <path
      className="opacity-75"
      fill="currentColor"
      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
    />
  </svg>
);

interface EditingNameState {
  id: string;
  value: string;
}

interface RePickState {
  characterId: string;
}

export default function CharacterRosterPanel({
  roster,
  orphanedIds,
  isMutating,
  pages,
  artDirection,
  onArtDirectionChange,
  isSuggestingPalette,
  onAddCharacter,
  onSuggestCast,
  onRerollCharacter,
  onUpdateColor,
  onRename,
  onDelete,
  onMerge,
  onRePickReference,
  onGenerateSheet,
}: CharacterRosterPanelProps) {
  const [editingName, setEditingName] = useState<EditingNameState | null>(null);
  const [rePickFor, setRePickFor] = useState<RePickState | null>(null);
  const [enlargedSheetUrl, setEnlargedSheetUrl] = useState<string | null>(null);
  const [isAdding, setIsAdding] = useState(false);
  const [addName, setAddName] = useState('');
  const [addDesc, setAddDesc] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const addNameRef = useRef<HTMLInputElement>(null);

  const resetAddForm = () => {
    setIsAdding(false);
    setAddName('');
    setAddDesc('');
  };

  const handleAddCommit = async () => {
    const trimmed = addName.trim();
    if (!trimmed) return;
    await onAddCharacter(trimmed, addDesc.trim() || undefined);
    resetAddForm();
  };

  const handleAddKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') void handleAddCommit();
    if (e.key === 'Escape') resetAddForm();
  };

  const handleRenameStart = (entry: CharacterRosterEntry) => {
    setEditingName({ id: entry.id, value: entry.name });
    // Focus input on next frame
    setTimeout(() => inputRef.current?.focus(), 0);
  };

  const handleRenameCommit = async () => {
    if (!editingName) return;
    const trimmed = editingName.value.trim();
    if (trimmed) {
      await onRename(editingName.id, trimmed);
    }
    setEditingName(null);
  };

  const handleRenameKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') void handleRenameCommit();
    if (e.key === 'Escape') setEditingName(null);
  };

  const handleDelete = (entry: CharacterRosterEntry) => {
    if (window.confirm(`Delete "${entry.name}" from the roster? This will remove them from all panel assignments.`)) {
      void onDelete(entry.id);
    }
  };

  const handleMergeChange = (sourceId: string, targetId: string) => {
    if (!targetId) return;
    const target = roster.find((e) => e.id === targetId);
    if (
      window.confirm(
        `Merge this character into "${target?.name ?? targetId}"? All their panel assignments will move to "${target?.name ?? targetId}".`
      )
    ) {
      void onMerge(sourceId, targetId);
    }
  };

  // Collect all panels across all completed pages for the re-pick picker
  const allPanelsWithPage = pages.flatMap((page) =>
    page.status === 'completed'
      ? page.panels.map((panel) => ({ panel, page }))
      : []
  );

  return (
    <div className="relative">
      {/* Loading overlay */}
      {isMutating && (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-gray-900/60 rounded">
          <SpinnerIcon className="w-6 h-6 text-blue-400" />
        </div>
      )}

      {/* Art direction + Suggest Colors row */}
      <div className="flex items-center gap-1 px-2 pt-2">
        <input
          type="text"
          value={artDirection}
          onChange={(e) => onArtDirectionChange(e.target.value)}
          placeholder="Art direction hint (e.g. 'shounen bright')"
          className="flex-1 min-w-0 text-[10px] bg-gray-800 border border-gray-600 rounded px-1.5 py-1 text-gray-200 placeholder-gray-500 outline-none focus:border-blue-500"
        />
        <button
          onClick={onSuggestCast}
          disabled={isSuggestingPalette || isMutating || roster.length === 0}
          className="inline-flex items-center gap-1 text-[10px] px-2 py-1 rounded bg-blue-700 hover:bg-blue-600 text-white disabled:opacity-50 disabled:cursor-not-allowed flex-shrink-0"
          title="Suggest palette colors for all characters"
        >
          {isSuggestingPalette ? (
            <SpinnerIcon className="w-3 h-3" />
          ) : null}
          Suggest Colors
        </button>
      </div>

      {/* Add custom character row — escape hatch for characters the AI missed */}
      <div className="px-2 pt-1">
        {isAdding ? (
          <div className="flex items-center gap-1">
            <input
              ref={addNameRef}
              type="text"
              autoFocus
              value={addName}
              onChange={(e) => setAddName(e.target.value)}
              onKeyDown={handleAddKeyDown}
              placeholder="Character name"
              className="flex-1 min-w-0 text-[10px] bg-gray-800 border border-blue-500 rounded px-1.5 py-1 text-white placeholder-gray-500 outline-none"
            />
            <input
              type="text"
              value={addDesc}
              onChange={(e) => setAddDesc(e.target.value)}
              onKeyDown={handleAddKeyDown}
              placeholder="Description (optional)"
              className="flex-1 min-w-0 text-[10px] bg-gray-800 border border-gray-600 rounded px-1.5 py-1 text-gray-200 placeholder-gray-500 outline-none focus:border-blue-500"
            />
            <button
              onClick={() => void handleAddCommit()}
              disabled={!addName.trim() || isMutating}
              className="inline-flex items-center gap-0.5 text-[10px] px-2 py-1 rounded bg-green-700 hover:bg-green-600 text-white disabled:opacity-50 disabled:cursor-not-allowed flex-shrink-0"
              title="Add character"
            >
              <Check className="w-3 h-3" />
              Add
            </button>
            <button
              onClick={resetAddForm}
              className="p-1 text-gray-500 hover:text-gray-300 flex-shrink-0"
              title="Cancel"
            >
              <X className="w-3 h-3" />
            </button>
          </div>
        ) : (
          <button
            onClick={() => setIsAdding(true)}
            disabled={isMutating}
            className="inline-flex items-center gap-1 text-[10px] px-2 py-1 rounded bg-gray-700 hover:bg-gray-600 text-gray-200 disabled:opacity-50 disabled:cursor-not-allowed"
            title="Manually add a character the AI detection missed"
          >
            <Plus className="w-3 h-3" />
            Add character
          </button>
        )}
      </div>

      {roster.length === 0 ? (
        <div className="px-4 py-3 text-xs text-gray-500 italic">
          No characters yet. Run Extract Characters, or add one manually above.
        </div>
      ) : (
      <div className="space-y-2 px-2 py-2">
        {roster.map((entry) => {
          const isRePickOpen = rePickFor?.characterId === entry.id;
          const otherCharacters = roster.filter((e) => e.id !== entry.id);
          const isEditingThis = editingName?.id === entry.id;

          return (
            <div
              key={entry.id}
              className="bg-gray-900 border border-gray-700 rounded-lg overflow-hidden"
            >
              <div className="flex items-start gap-2 p-2">
                {/* Thumbnail column: reference + generated sheet */}
                <div className="flex flex-col gap-1 flex-shrink-0">
                  <div className="w-12 h-14 bg-gray-800 rounded border border-gray-700 overflow-hidden">
                    {entry.referenceS3Url ? (
                      <img
                        src={`/api/mithril/s3/proxy?url=${encodeURIComponent(entry.referenceS3Url)}`}
                        alt={entry.name}
                        className="w-full h-full object-cover"
                      />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-gray-600 text-[10px] text-center leading-tight px-1">
                        No image
                      </div>
                    )}
                  </div>

                  {/* 16:9 generated character sheet thumbnail (only when a sheet exists) */}
                  {entry.sheetS3Url && (
                    <button
                      type="button"
                      onClick={() => setEnlargedSheetUrl(entry.sheetS3Url ?? null)}
                      className="w-12 aspect-video bg-gray-800 rounded border border-gray-700 overflow-hidden hover:border-blue-500 transition-colors"
                      title="Click to enlarge character sheet"
                    >
                      <img
                        src={`/api/mithril/s3/proxy?url=${encodeURIComponent(entry.sheetS3Url)}`}
                        alt={`${entry.name} sheet`}
                        className="w-full h-full object-cover"
                      />
                    </button>
                  )}
                </div>

                {/* Info */}
                <div className="flex-1 min-w-0">
                  {/* Name row */}
                  {isEditingThis ? (
                    <div className="flex items-center gap-1">
                      <input
                        ref={inputRef}
                        type="text"
                        value={editingName.value}
                        onChange={(e) => setEditingName((prev) => prev ? { ...prev, value: e.target.value } : prev)}
                        onBlur={handleRenameCommit}
                        onKeyDown={handleRenameKeyDown}
                        className="flex-1 min-w-0 text-xs bg-gray-800 border border-blue-500 rounded px-1.5 py-0.5 text-white outline-none"
                      />
                      <button
                        onClick={handleRenameCommit}
                        className="p-0.5 text-green-400 hover:text-green-300"
                        title="Save"
                      >
                        <Check className="w-3 h-3" />
                      </button>
                      <button
                        onClick={() => setEditingName(null)}
                        className="p-0.5 text-gray-500 hover:text-gray-300"
                        title="Cancel"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-1">
                      <span
                        className="text-xs font-semibold text-white truncate flex-1 min-w-0"
                        title={entry.name}
                      >
                        {entry.name}
                      </span>
                      {orphanedIds?.has(entry.id) && (
                        <span
                          className="flex-shrink-0 text-[9px] font-medium px-1 py-0.5 rounded bg-amber-500/20 text-amber-400 border border-amber-500/30"
                          title="Not tagged on any panel — this character won't be applied during colorization unless tagged."
                        >
                          Unused
                        </span>
                      )}
                      <button
                        onClick={() => handleRenameStart(entry)}
                        className="p-0.5 text-gray-500 hover:text-gray-300 flex-shrink-0"
                        title="Rename"
                        disabled={isMutating}
                      >
                        <Pencil className="w-3 h-3" />
                      </button>
                    </div>
                  )}

                  {/* Description */}
                  {entry.description && (
                    <p
                      className="text-[10px] text-gray-400 mt-0.5 truncate"
                      title={entry.description}
                    >
                      {entry.description}
                    </p>
                  )}

                  {/* Action row */}
                  <div className="flex items-center gap-1 mt-1 flex-wrap">
                    {/* Merge select */}
                    {otherCharacters.length > 0 && (
                      <select
                        defaultValue=""
                        onChange={(e) => {
                          handleMergeChange(entry.id, e.target.value);
                          e.target.value = '';
                        }}
                        disabled={isMutating}
                        className="text-[10px] bg-gray-800 border border-gray-600 text-gray-300 rounded px-1 py-0.5 cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
                        title="Merge into another character"
                      >
                        <option value="" disabled>Merge into...</option>
                        {otherCharacters.map((other) => (
                          <option key={other.id} value={other.id}>
                            {other.name}
                          </option>
                        ))}
                      </select>
                    )}

                    {/* Re-pick reference button */}
                    <button
                      onClick={() =>
                        setRePickFor(isRePickOpen ? null : { characterId: entry.id })
                      }
                      disabled={isMutating || allPanelsWithPage.length === 0}
                      className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-gray-700 hover:bg-gray-600 text-gray-300 disabled:opacity-50 disabled:cursor-not-allowed"
                      title="Re-pick reference panel"
                    >
                      <RefreshCw className="w-2.5 h-2.5" />
                      Re-pick
                    </button>

                    {/* Reroll palette button */}
                    <button
                      onClick={() => onRerollCharacter(entry.id)}
                      disabled={isSuggestingPalette || isMutating}
                      className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-gray-700 hover:bg-blue-700 text-gray-300 hover:text-white disabled:opacity-50 disabled:cursor-not-allowed"
                      title="Re-suggest colors for this character"
                    >
                      {isSuggestingPalette ? (
                        <SpinnerIcon className="w-2.5 h-2.5" />
                      ) : (
                        <RefreshCw className="w-2.5 h-2.5" />
                      )}
                      Reroll
                    </button>

                    {/* Generate / Regenerate character sheet button */}
                    <button
                      onClick={() => void onGenerateSheet(entry.id)}
                      disabled={!entry.referenceS3Url || entry.sheetStatus === 'generating' || isMutating}
                      className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-gray-700 hover:bg-purple-700 text-gray-300 hover:text-white disabled:opacity-50 disabled:cursor-not-allowed"
                      title={entry.referenceS3Url ? 'Generate a character reference sheet' : 'Needs a reference image first'}
                    >
                      {entry.sheetStatus === 'generating' ? (
                        <SpinnerIcon className="w-2.5 h-2.5" />
                      ) : (
                        <Sparkles className="w-2.5 h-2.5" />
                      )}
                      {entry.sheetStatus === 'ready' ? 'Regenerate' : 'Generate Sheet'}
                    </button>

                    {/* Delete button */}
                    <button
                      onClick={() => handleDelete(entry)}
                      disabled={isMutating}
                      className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-gray-700 hover:bg-red-700 text-gray-400 hover:text-white disabled:opacity-50 disabled:cursor-not-allowed ml-auto"
                      title="Delete character"
                    >
                      <Trash2 className="w-2.5 h-2.5" />
                    </button>
                  </div>

                  {/* Color swatches row */}
                  {entry.colors && entry.colors.length > 0 && (
                    <div className="flex items-center gap-1.5 mt-1.5 flex-wrap">
                      {entry.colors.map((color) => (
                        <label
                          key={color.role}
                          className="flex flex-col items-center gap-0.5 cursor-pointer group/swatch"
                          title={`${color.role}: ${color.hex}`}
                        >
                          <div
                            className="w-5 h-5 rounded-full border-2 border-gray-600 group-hover/swatch:border-blue-400 transition-colors"
                            style={{ backgroundColor: color.hex }}
                          />
                          <span className="text-[8px] text-gray-500 group-hover/swatch:text-gray-300 leading-none">
                            {color.role}
                          </span>
                          <input
                            type="color"
                            value={color.hex}
                            onChange={(e) => onUpdateColor(entry.id, color.role, e.target.value)}
                            className="sr-only"
                          />
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Re-pick panel grid (collapsed/expanded) */}
              {isRePickOpen && (
                <div className="border-t border-gray-700 p-2">
                  <p className="text-[10px] text-gray-400 mb-1.5">
                    Click a panel to use it as the new reference image:
                  </p>
                  <div className="grid grid-cols-4 gap-1 max-h-36 overflow-y-auto" style={{ scrollbarWidth: 'thin', scrollbarColor: '#4B5563 #1F2937' }}>
                    {allPanelsWithPage.map(({ panel, page }) => (
                      <button
                        key={`${page.id}:${panel.id}`}
                        onClick={() => {
                          setRePickFor(null);
                          void onRePickReference(entry.id, panel.id, page.id);
                        }}
                        disabled={isMutating}
                        className="w-full aspect-square bg-gray-800 border border-gray-700 rounded overflow-hidden hover:border-blue-500 transition-colors disabled:cursor-not-allowed"
                        title={`Page: ${page.fileName}`}
                      >
                        {panel.imageUrl ? (
                          <img
                            src={
                              panel.imageUrl.startsWith('http')
                                ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.imageUrl)}`
                                : panel.imageUrl
                            }
                            alt={`Panel ${panel.label}`}
                            className="w-full h-full object-cover"
                          />
                        ) : (
                          <div className="w-full h-full flex items-center justify-center text-gray-600 text-[9px]">
                            {panel.label}
                          </div>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
      )}

      {/* Character sheet lightbox */}
      {enlargedSheetUrl && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4"
          onClick={() => setEnlargedSheetUrl(null)}
        >
          <button
            type="button"
            onClick={() => setEnlargedSheetUrl(null)}
            className="absolute top-4 right-4 p-2 rounded-full bg-gray-800/80 text-gray-200 hover:bg-gray-700"
            title="Close"
          >
            <X className="w-5 h-5" />
          </button>
          <img
            src={`/api/mithril/s3/proxy?url=${encodeURIComponent(enlargedSheetUrl)}`}
            alt="Character sheet"
            className="max-w-full max-h-full object-contain rounded shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      )}
    </div>
  );
}
