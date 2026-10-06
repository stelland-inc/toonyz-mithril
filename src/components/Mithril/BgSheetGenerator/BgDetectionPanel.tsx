"use client";

import React, { useState, useCallback } from "react";
import { ChevronDown, ChevronRight, ImageIcon, Pencil } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";

export interface BgDetectionEntry {
  id: string;
  name: string;
  /** Number of reference-view slots that already hold an image. */
  generatedCount: number;
  /** Total reference-view slots for this background. */
  totalCount: number;
  /**
   * Whether reference-view generation has something to anchor to — a master reference,
   * or any saved angle image on a reused sheet. False makes the row unselectable.
   */
  hasReference: boolean;
  /** Storyboard context for this location. Shown once here instead of on every angle card. */
  context?: string;
  /** Master reference image (URL or data URI) for the row thumbnail. */
  imageUrl?: string;
}

interface BgDetectionPanelProps {
  backgrounds: BgDetectionEntry[];
  /** Runs generation. Receives the checked ids, or undefined when nothing is checked. */
  onGenerateSelected: (selectedIds?: string[]) => void;
  onAddBackground: (name: string) => void;
  onRemoveBackground: (id: string) => void;
  isGenerating: boolean;
  /** Jump to the background's card in the sheet (thumbnail click). */
  onGoToBackground?: (id: string) => void;
  /** Rename a background from its sidebar row (the pencil beside the x). */
  onRenameBackground?: (id: string, name: string) => void;
}

/**
 * The 탐지된 배경 ID sidebar (#596). Mirrors PropDesigner's DetectionPanel (#595),
 * but lives in the app's left sidebar; its checkboxes scope generation
 * to a subset of backgrounds. With nothing checked, generation covers every
 * background, matching the pre-#596 behaviour.
 */
export default function BgDetectionPanel({
  backgrounds,
  onGenerateSelected,
  onAddBackground,
  onRemoveBackground,
  isGenerating,
  onGoToBackground,
  onRenameBackground,
}: BgDetectionPanelProps) {
  const { t } = useLanguage();
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [newIdInput, setNewIdInput] = useState("");
  const [isAddingId, setIsAddingId] = useState(false);
  const [openContextId, setOpenContextId] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(true);
  // Checkboxes appear only after 선택 is pressed; leaving select mode clears the choice, so the run covers all again.
  const [selectMode, setSelectMode] = useState(false);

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

  // Reference-view generation consumes the master reference for style/geometry
  // consistency and never creates one. A background without a reference would
  // generate 9 unanchored images, so it is not selectable — generate its master
  // reference from the card first.
  const eligible = backgrounds.filter((b) => b.hasReference);
  const selected = eligible.filter((b) => selectedIds.has(b.id));

  // Only a checked run forces already-filled slots to re-run; the unchecked "all" run
  // fills gaps and skips complete backgrounds. So the wording flips on selection only.
  const isRegenerate =
    selected.length > 0 && selected.every((b) => b.generatedCount >= b.totalCount);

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

  // Rendered into the left app sidebar via StageSidebarPortal (see the stage's index.tsx),
  // so it flows in the sidebar column instead of floating over the sheet.
  return (
    <div className="flex w-full min-w-0 flex-col gap-3">
      {/* Same group as the character / item assets: a collapsible title with the count, then one card per row. */}
      <div className="flex flex-col gap-2">
        <button type="button" onClick={() => setListOpen((v) => !v)} className="flex w-full items-center gap-1.5 text-left">
          {listOpen ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-white/45" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-white/45" />
          )}
          <span className="flex items-center gap-1 text-xs font-medium text-white/55">
            <ImageIcon className="h-3 w-3" />
            {t("sheetgrid_backgrounds")}
          </span>
          <span className="ml-auto text-xs tabular-nums text-white/45">{backgrounds.length}</span>
        </button>
        {listOpen && (
          <div className="flex max-h-[45vh] flex-col gap-1.5 overflow-y-auto">
            {backgrounds.length === 0 ? (
              <span className="text-xs italic text-white/45">{t("bgsheet_none_detected")}</span>
            ) : (
              backgrounds.map((b) => (
                <BgRow
                  key={b.id}
                  name={b.name}
                  generatedCount={b.generatedCount}
                  totalCount={b.totalCount}
                  showCheckbox={selectMode}
                  isSelected={b.hasReference && selectedIds.has(b.id)}
                  isDisabled={!b.hasReference}
                  imageUrl={b.imageUrl}
                  context={b.context}
                  onGoTo={() => onGoToBackground?.(b.id)}
                  onRename={onRenameBackground ? (name) => onRenameBackground(b.id, name) : undefined}
                  isContextOpen={openContextId === b.id}
                  onToggleContext={() => setOpenContextId((cur) => (cur === b.id ? null : b.id))}
                  onToggleSelect={() => toggleSelect(b.id)}
                  onRemove={() => handleRemove(b.id)}
                />
              ))
            )}
          </div>
        )}
      </div>

      {/* 선택 turns the checkboxes on; 전체 선택 / 완료 only exist while it is on */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          {selectMode ? (
            <>
              <button
                onClick={() => toggleSelectAll(eligible.map((b) => b.id))}
                disabled={eligible.length === 0}
                className="text-[11px] text-white/55 transition-colors hover:text-white/90 disabled:opacity-40"
              >
                {t("bgsheet_select_all")}
              </button>
              <button
                onClick={() => {
                  setSelectMode(false);
                  setSelectedIds(new Set());
                }}
                className="text-[11px] text-[#8DB9E3] transition-colors hover:text-white"
              >
                {t("bgsheet_select_done")}
              </button>
            </>
          ) : (
            <button
              onClick={() => setSelectMode(true)}
              disabled={backgrounds.length === 0}
              className="rounded-full border border-white/[0.14] px-3 py-1 text-[11px] font-medium text-white/70 transition-colors hover:border-white/30 hover:text-white disabled:opacity-40"
            >
              {t("bgsheet_select_mode")}
            </button>
          )}
        </div>
        <button
          onClick={() => setIsAddingId((v) => !v)}
          className="rounded-full border border-[#619CD1]/40 bg-[#619CD1]/[0.12] px-3 py-1 text-[11px] font-black text-[#8DB9E3] transition-colors hover:bg-[#619CD1]/20"
        >
          {t("bgsheet_panel_new_id")}
        </button>
      </div>

        {/* Add manual background */}
        {isAddingId && (
          <div className="space-y-2">
            <input
              type="text"
              value={newIdInput}
              onChange={(e) => setNewIdInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAddId()}
              placeholder={t("bgsheet_panel_new_id_placeholder")}
              className="w-full bg-black/40 border border-white/[0.12] rounded px-2 py-1.5 text-xs text-white/90 placeholder-white/35 focus:ring-1 focus:ring-[#619CD1] outline-none"
            />
            <button
              onClick={handleAddId}
              disabled={!newIdInput.trim()}
              className="w-full px-3 py-1 bg-white/[0.07] hover:bg-white/[0.12] border border-white/[0.12] disabled:opacity-40 text-white/90 rounded text-xs font-bold transition-colors"
            >
              {t("bgsheet_panel_add")}
            </button>
          </div>
        )}

        {/* Generate action. Checked backgrounds scope the run; with none checked, all run. */}
        <div>
          <button
            onClick={handleGenerate}
            disabled={isGenerating || eligible.length === 0}
            className="w-full px-3 py-2 bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-40 disabled:hover:bg-[#619CD1] disabled:cursor-not-allowed text-white rounded text-xs font-bold transition-colors flex items-center justify-center gap-1.5"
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
              `${isRegenerate ? t("bgsheet_regenerate_all") : t("bgsheet_generate_all")} (${eligible.length})`
            )}
          </button>
          {eligible.length < backgrounds.length && (
            <p className="mt-2 text-[10px] leading-snug text-amber-400/80">
              {backgrounds.length - eligible.length}
              {t("bgsheet_skipped_suffix")} — {t("bgsheet_no_reference_note")}
            </p>
          )}
        </div>
    </div>
  );
}

// One checkbox row in the detected-background sidebar. The trailing x removes the
// background from the sheet. Disabled rows have no master reference, so reference-view
// generation has nothing to anchor to — the row stays removable but not selectable.
function BgRow({
  name,
  imageUrl,
  generatedCount,
  totalCount,
  isSelected,
  showCheckbox = false,
  isDisabled = false,
  context,
  isContextOpen,
  onToggleContext,
  onToggleSelect,
  onRemove,
  onGoTo,
  onRename,
}: {
  name: string;
  imageUrl?: string;
  generatedCount: number;
  totalCount: number;
  isSelected: boolean;
  showCheckbox?: boolean;
  isDisabled?: boolean;
  context?: string;
  isContextOpen: boolean;
  onToggleContext: () => void;
  onToggleSelect: () => void;
  onRemove: () => void;
  onGoTo: () => void;
  onRename?: (name: string) => void;
}) {
  const { t } = useLanguage();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(name);
  const commitName = () => {
    const trimmed = draft.trim();
    if (trimmed && trimmed !== name) onRename?.(trimmed);
    else setDraft(name);
    setEditing(false);
  };
  // Same look as the sidebar asset cards (SidebarAssetSection): selection checkbox on the left,
  // then thumbnail + name, with the remove button on the right. The thumbnail jumps to the sheet card.
  return (
    <div>
      <div
        className="group flex items-center gap-3 rounded-lg bg-white/[0.04] border border-white/[0.08] hover:bg-white/[0.07] hover:border-white/[0.14] transition-colors p-2"
        title={isDisabled ? t("bgsheet_no_reference_note") : undefined}
      >
        {showCheckbox && (
          <input
          type="checkbox"
          checked={isSelected}
          onChange={onToggleSelect}
          disabled={isDisabled}
          className="shrink-0 w-4 h-4 accent-[#619CD1] cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
        />
        )}
        <button
          type="button"
          onClick={onGoTo}
          title={name}
          className="h-12 w-16 shrink-0 overflow-hidden rounded-md bg-white/[0.06] flex items-center justify-center"
        >
          {imageUrl ? (
            <img src={imageUrl} alt={name} className="h-full w-full object-cover" />
          ) : (
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={1.5} stroke="currentColor" className="h-5 w-5 text-white/35">
              <path strokeLinecap="round" strokeLinejoin="round" d="m2.25 15.75 5.159-5.159a2.25 2.25 0 0 1 3.182 0l5.159 5.159m-1.5-1.5 1.409-1.409a2.25 2.25 0 0 1 3.182 0l2.909 2.909M3.75 21h16.5A1.5 1.5 0 0 0 21.75 19.5v-15A1.5 1.5 0 0 0 20.25 3H3.75A1.5 1.5 0 0 0 2.25 4.5v15A1.5 1.5 0 0 0 3.75 21Z" />
            </svg>
          )}
        </button>
        {editing ? (
          <input
            autoFocus
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commitName}
            onKeyDown={(e) => {
              if (e.key === "Enter") commitName();
              if (e.key === "Escape") {
                setDraft(name);
                setEditing(false);
              }
            }}
            className="flex-1 min-w-0 rounded border border-white/[0.12] bg-black/40 px-1.5 py-0.5 text-xs font-medium text-white/90 outline-none focus:ring-1 focus:ring-[#619CD1]"
          />
        ) : (
          <button
            type="button"
            onClick={onToggleContext}
            disabled={!context}
            className="flex-1 min-w-0 text-left disabled:cursor-default"
            title={name}
          >
            <p className="truncate text-xs font-medium text-white/90">
              {name}
              {context ? <span className="ml-1 text-[#619CD1]">{isContextOpen ? "▴" : "▾"}</span> : null}
            </p>
            <p className="text-[10px] font-mono text-white/45">
              {generatedCount}/{totalCount}
            </p>
          </button>
        )}
        <div className="flex shrink-0 items-center gap-1">
          {onRename && !editing && (
            <button
              onClick={() => {
                setDraft(name);
                setEditing(true);
              }}
              className="text-white/55 transition-colors hover:text-white/90"
              title={t("mithril_asset_rename")}
            >
              <Pencil className="h-3 w-3" />
            </button>
          )}
          <button
            onClick={onRemove}
            className="text-white/55 hover:text-red-400 transition-colors"
            title={t("bgsheet_remove_background")}
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" strokeWidth={2} stroke="currentColor" className="h-3 w-3">
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
      </div>
      {isContextOpen && (
        <div className="mt-1 mx-2 rounded-lg bg-black/40 border border-white/[0.08] px-3 py-2 max-h-40 overflow-y-auto">
          <p className="text-[11px] leading-relaxed text-white/70 whitespace-pre-wrap">
            {context || "-"}
          </p>
        </div>
      )}
    </div>
  );
}
