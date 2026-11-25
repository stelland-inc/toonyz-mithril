"use client";

import { GEMINI_IMAGE_FLASH_MODEL, GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import React, { useCallback, useRef, useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import JSZip from 'jszip';
import { usePanelColorizer } from './usePanelColorizer';
import { useToast } from '@/hooks/use-toast';
import { ColorReplaceModal } from './ColorReplaceModal';
import { useMithril } from '../../MithrilContext';
import { ProcessingStatus, PanelData, AspectRatio, CharacterPalette, CharacterColorEntry } from './types';
import { InpaintModal } from '../PanelEditor/InpaintModal';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/shadcnUI/Select';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';
import { Textarea } from '@/components/shadcnUI/Textarea';

// Helper to read file to base64 for saving JSON
const fileToBase64Full = (file: File): Promise<string> => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.readAsDataURL(file);
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
  });
};

type ViewMode = 'upload' | 'editor' | 'character-review';

// Review filter: 'all' | 'untagged' | 'failed' | a specific character id (prefixed)
type ReviewFilter = { kind: 'all' } | { kind: 'untagged' } | { kind: 'failed' } | { kind: 'character'; characterId: string };

// Single source of truth for which panels a filter shows. Used both by the
// `displayedPanels` memo and by `applyFilter` so the two can never diverge.
function filterPanels(panels: PanelData[], filter: ReviewFilter): PanelData[] {
  switch (filter.kind) {
    case 'untagged':
      return panels.filter((p) => (p.characterIds ?? []).length === 0);
    case 'failed':
      return panels.filter((p) => p.status === ProcessingStatus.Error);
    case 'character':
      return panels.filter((p) => (p.characterIds ?? []).includes(filter.characterId));
    case 'all':
    default:
      return panels;
  }
}

export default function PanelColorizer() {
  const { currentProjectId } = useMithril();
  const { toast } = useToast();
  const referenceInputRef = useRef<HTMLInputElement>(null);
  const [viewMode, setViewMode] = useState<ViewMode>('upload');

  // Ephemeral review state (not persisted, not in reducer)
  const [selected, setSelected] = useState<Set<string>>(new Set());
  // File-library selection for selective import (by file name)
  const [selectedLibraryFiles, setSelectedLibraryFiles] = useState<Set<string>>(new Set());
  const lastClickedIdRef = useRef<string | null>(null);
  const [filter, setFilter] = useState<ReviewFilter>({ kind: 'all' });
  const [applyToNextN, setApplyToNextN] = useState<number>(5);

  const {
    state,
    isLoadingSplitterPanels,
    isLoadingPanels,
    addFilesToLibrary,
    importAllFromLibrary,
    importFromLibrary,
    addPanels,
    addReferenceImages,
    removeReferenceImage,
    addCharacter,
    removeCharacter,
    updateCharacter,
    setCharacterReference,
    removeCharacterReference,
    addCharacterColor,
    updateCharacterColor,
    removeCharacterColor,
    setGlobalPrompt,
    removePanel,
    tagPanel,
    tagPanels,
    updateConfig,
    processSinglePanel,
    processAllPanels,
    cancelProcessing,
    retryPanel,
    remixPanel,
    inpaintPanel,
    cleanupPanel,
    cleanupAllPanels,
    convertTimeOfDay,
    colorReplacePanel,
    clearPanels,
    provider,
    setProvider,
    successCount,
  } = usePanelColorizer({ projectId: currentProjectId || '', toast });

  const { fileLibrary, panels, referenceImages, characters, globalPrompt, config, isProcessing } = state;

  // Handle file drop/select for panels
  const handlePanelDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      const files = Array.from(e.dataTransfer.files).filter((f) =>
        f.type.startsWith('image/')
      );
      if (files.length > 0) {
        addFilesToLibrary(files);
      }
    },
    [addFilesToLibrary]
  );

  // Handle reference file selection
  const handleReferenceSelect = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const files = Array.from(e.target.files || []).filter((f) =>
        f.type.startsWith('image/')
      );
      if (files.length > 0) {
        addReferenceImages(files);
      }
      e.target.value = '';
    },
    [addReferenceImages]
  );

  // Bulk Download ZIP
  const handleDownloadAll = useCallback(async () => {
    const successfulPanels = panels.filter(
      (p) => p.status === ProcessingStatus.Success && p.resultUrl
    );
    if (successfulPanels.length === 0) return;

    const zip = new JSZip();
    const usedNames = new Set<string>();

    for (const panel of successfulPanels) {
      let originalName = panel.fileName;
      const lastDotIndex = originalName.lastIndexOf('.');
      let baseName =
        lastDotIndex !== -1
          ? originalName.substring(0, lastDotIndex)
          : originalName;

      let fileName = `${baseName}-colorized.png`;
      let counter = 1;
      while (usedNames.has(fileName)) {
        fileName = `${baseName}-colorized-${counter}.png`;
        counter++;
      }
      usedNames.add(fileName);

      if (panel.resultUrl?.startsWith('data:')) {
        const base64Data = panel.resultUrl.split(',')[1];
        zip.file(fileName, base64Data, { base64: true });
      } else if (panel.resultUrl?.startsWith('blob:') || panel.resultUrl?.startsWith('http')) {
        try {
          const fetchUrl = panel.resultUrl.startsWith('http')
            ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.resultUrl)}`
            : panel.resultUrl;
          const response = await fetch(fetchUrl);
          const blob = await response.blob();
          zip.file(fileName, blob);
        } catch (err) {
          console.error(`Failed to fetch image for ${fileName}`, err);
        }
      }
    }

    try {
      const content = await zip.generateAsync({ type: 'blob' });
      const url = URL.createObjectURL(content);
      const a = document.createElement('a');
      a.href = url;
      a.download = `colorized-panels-${new Date().toISOString().slice(0, 10)}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Failed to generate ZIP', err);
    }
  }, [panels]);

  // ── Filtered panels (drives the grid + range/select-all order) ───────
  const displayedPanels = React.useMemo(() => filterPanels(panels, filter), [panels, filter]);

  // Change the filter and prune the selection to only panels visible under the
  // new filter, so batch actions never touch hidden panels and the toolbar
  // "{n} selected" count always matches the grid.
  const applyFilter = useCallback((next: ReviewFilter) => {
    setFilter(next);
    const nextVisibleIds = new Set(filterPanels(panels, next).map((p) => p.id));
    setSelected((prev) => {
      const pruned = new Set([...prev].filter((id) => nextVisibleIds.has(id)));
      return pruned.size === prev.size ? prev : pruned;
    });
    if (lastClickedIdRef.current && !nextVisibleIds.has(lastClickedIdRef.current)) {
      lastClickedIdRef.current = null;
    }
  }, [panels]);

  const clearSelection = useCallback(() => {
    setSelected(new Set());
    lastClickedIdRef.current = null;
  }, []);

  // Clear every panel from the workspace. Destructive: cancels in-flight jobs
  // and deletes the panels' images from S3 + Firestore, so confirm first.
  const handleClearAll = useCallback(async () => {
    if (panels.length === 0) return;
    const confirmed = window.confirm(
      `Remove all ${panels.length} panel${panels.length === 1 ? '' : 's'} from the workspace? ` +
      `This cancels any in-progress jobs and permanently deletes the panel images. ` +
      `Reference images and character palettes are kept.`
    );
    if (!confirmed) return;
    setSelected(new Set());
    lastClickedIdRef.current = null;
    await clearPanels();
  }, [panels.length, clearPanels]);

  // ── File-library selective import ────────────────────────────────────
  const toggleLibraryFile = useCallback((name: string) => {
    setSelectedLibraryFiles((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }, []);

  const handleImportSelected = useCallback(() => {
    if (selectedLibraryFiles.size === 0) return;
    importFromLibrary([...selectedLibraryFiles]);
    setSelectedLibraryFiles(new Set());
  }, [selectedLibraryFiles, importFromLibrary]);

  const handleImportAll = useCallback(() => {
    importAllFromLibrary();
    setSelectedLibraryFiles(new Set());
  }, [importAllFromLibrary]);

  // Checkbox toggle on a card, with shift-click range over the displayed order
  const handleToggleSelect = useCallback(
    (id: string, shiftKey: boolean) => {
      setSelected((prev) => {
        const next = new Set(prev);
        const anchor = lastClickedIdRef.current;
        if (shiftKey && anchor && anchor !== id) {
          const order = displayedPanels.map((p) => p.id);
          const a = order.indexOf(anchor);
          const b = order.indexOf(id);
          if (a !== -1 && b !== -1) {
            const [lo, hi] = a < b ? [a, b] : [b, a];
            for (let i = lo; i <= hi; i++) next.add(order[i]);
            return next;
          }
        }
        if (next.has(id)) next.delete(id);
        else next.add(id);
        return next;
      });
      lastClickedIdRef.current = id;
    },
    [displayedPanels]
  );

  const selectAllVisible = useCallback(() => {
    setSelected(new Set(displayedPanels.map((p) => p.id)));
  }, [displayedPanels]);

  const selectedIdsInOrder = useCallback(
    () => panels.filter((p) => selected.has(p.id)).map((p) => p.id),
    [panels, selected]
  );

  // ── Batch toolbar actions ────────────────────────────────────────────

  // Add a character to every selected panel's tags (union, per-panel).
  const batchAddCharacter = useCallback(
    (characterId: string) => {
      panels.forEach((p) => {
        if (!selected.has(p.id)) return;
        const current = p.characterIds ?? [];
        if (current.includes(characterId)) return;
        tagPanel(p.id, [...current, characterId]);
      });
    },
    [panels, selected, tagPanel]
  );

  // Remove a character from every selected panel's tags.
  const batchRemoveCharacter = useCallback(
    (characterId: string) => {
      panels.forEach((p) => {
        if (!selected.has(p.id)) return;
        const current = p.characterIds ?? [];
        if (!current.includes(characterId)) return;
        tagPanel(p.id, current.filter((cid) => cid !== characterId));
      });
    },
    [panels, selected, tagPanel]
  );

  // Copy tags from the immediately-preceding panel (full order) into each selected panel.
  const batchCopyFromPrevious = useCallback(() => {
    panels.forEach((p, idx) => {
      if (!selected.has(p.id)) return;
      if (idx === 0) return;
      const prevTags = panels[idx - 1].characterIds ?? [];
      tagPanel(p.id, [...prevTags]);
    });
  }, [panels, selected, tagPanel]);

  // From the anchor (last-clicked, or first selected) copy its tags to the next N panels in full order.
  const batchApplyToNext = useCallback(() => {
    const anchorId = lastClickedIdRef.current && selected.has(lastClickedIdRef.current)
      ? lastClickedIdRef.current
      : selectedIdsInOrder()[0];
    if (!anchorId) return;
    const anchorIdx = panels.findIndex((p) => p.id === anchorId);
    if (anchorIdx === -1) return;
    const sourceTags = panels[anchorIdx].characterIds ?? [];
    const targetIds = panels
      .slice(anchorIdx + 1, anchorIdx + 1 + Math.max(0, applyToNextN))
      .map((p) => p.id);
    if (targetIds.length > 0) tagPanels(targetIds, [...sourceTags]);
  }, [panels, selected, applyToNextN, selectedIdsInOrder, tagPanels]);

  const batchClearTags = useCallback(() => {
    tagPanels(selectedIdsInOrder(), []);
  }, [selectedIdsInOrder, tagPanels]);

  const batchRetry = useCallback(() => {
    panels.forEach((p) => {
      if (!selected.has(p.id)) return;
      if (p.status === ProcessingStatus.Error || p.status === ProcessingStatus.Success) {
        retryPanel(p.id);
      }
    });
  }, [panels, selected, retryPanel]);

  if (viewMode === 'editor') {
    return (
      <PanelEditor
        panels={panels}
        onBack={() => setViewMode('upload')}
        onDownloadAll={handleDownloadAll}
        onRegenerate={retryPanel}
        onRemix={remixPanel}
        onInpaint={inpaintPanel}
        onCleanup={cleanupPanel}
        onConvertTimeOfDay={convertTimeOfDay}
      />
    );
  }

  if (viewMode === 'character-review') {
    return (
      <CharacterReview
        panels={panels}
        characters={characters}
        onBack={() => setViewMode('upload')}
        onRetry={retryPanel}
        onRemix={remixPanel}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-800 dark:text-gray-200">Panel Colorizer</h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm mt-1">
          Colorize B&W manga panels into full-color anime-style images with AI
        </p>
      </div>

      {/* Settings */}
      <div className="p-4 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg space-y-4">
        {/* Aspect Ratio */}
        <div className="max-w-xs">
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
            Output Aspect Ratio
          </label>
          <Select
            value={config.targetAspectRatio}
            onValueChange={(v) => updateConfig({ targetAspectRatio: v as AspectRatio })}
            disabled={isProcessing}
          >
            <SelectTrigger className="w-full bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
              <SelectValue placeholder="Select ratio" />
            </SelectTrigger>
            <SelectContent className="bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
              <SelectItem value="original" className="cursor-pointer">Original</SelectItem>
            </SelectContent>
          </Select>
          <p className="mt-1.5 text-[11px] text-gray-400 dark:text-gray-500">
            Colorization preserves the panel&apos;s original framing. Reframing to a
            different ratio would force the model to outpaint and invent content.
          </p>
        </div>

        {/* Character reference images (opt-in) */}
        <div className="max-w-md">
          <label className="flex items-start gap-2 cursor-pointer">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={!!config.includeCharacterReferenceImages}
              onChange={(e) => updateConfig({ includeCharacterReferenceImages: e.target.checked })}
              disabled={isProcessing}
            />
            <span className="text-xs font-medium text-gray-600 dark:text-gray-400">
              Send character reference images (multi-character panels only)
            </span>
          </label>
          <p className="mt-1.5 text-[11px] text-gray-400 dark:text-gray-500">
            Off by default. Colors come from the hex palette + swatch, which stay
            correct at any angle and can&apos;t be redrawn into the panel. Reference
            sheets only help disambiguate crowded panels, but can leak into the output
            — solo-character panels always skip them.
          </p>
        </div>

        {/* AI Provider */}
        <div className="max-w-xs">
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
            AI Provider
          </label>
          <Select
            value={provider}
            onValueChange={(v) => setProvider(v as 'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev' | 'flux_klein')}
            disabled={isProcessing}
          >
            <SelectTrigger className="w-full bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
              <SelectValue placeholder="Select provider" />
            </SelectTrigger>
            <SelectContent className="bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
              <SelectItem value="gemini" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Nano Banana Pro <span className="text-gray-500 dark:text-gray-400 font-normal">({GEMINI_IMAGE_PRO_MODEL})</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">Google — supports reference images for color extraction</span>
                </div>
              </SelectItem>
              <SelectItem value="gemini_flash" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Nano Banana 2 <span className="text-gray-500 dark:text-gray-400 font-normal">({GEMINI_IMAGE_FLASH_MODEL})</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">Google — fast generation, supports reference images</span>
                </div>
              </SelectItem>
              <SelectItem value="grok" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Grok Aurora <span className="text-gray-500 dark:text-gray-400 font-normal">(grok-2-image-1212)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">xAI — prompt-only colorization (no reference images)</span>
                </div>
              </SelectItem>
              <SelectItem value="z_image_turbo" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Z-Image Turbo <span className="text-gray-500 dark:text-gray-400 font-normal">(z-image-turbo)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">ModelsLab — fast image-to-image (no reference images)</span>
                </div>
              </SelectItem>
              <SelectItem value="flux2_dev" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Flux2 Dev <span className="text-gray-500 dark:text-gray-400 font-normal">(flux-2-dev)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">ModelsLab — Flux2 image-to-image (no reference images)</span>
                </div>
              </SelectItem>
              <SelectItem value="flux_klein" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Flux Klein <span className="text-gray-500 dark:text-gray-400 font-normal">(flux-klein)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">ModelsLab — flat colorization, preserves line art, supports reference images</span>
                </div>
              </SelectItem>
            </SelectContent>
          </Select>
          {(provider === 'grok' || provider === 'z_image_turbo' || provider === 'flux2_dev') && (
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-1.5">
              Enter your {provider === 'grok' ? 'xAI' : 'ModelsLab'} API key in the field above. Reference images are not supported with this provider.
            </p>
          )}
        </div>

        {/* Color References */}
        <div>
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
            Color References (Character Sheets)
          </label>
          <p className="text-xs text-gray-400 dark:text-gray-500 mb-2">
            Upload character sheets to extract hair color, eye color, and skin tone for colorization
          </p>
          <div className="flex flex-wrap gap-2 mb-2">
            {referenceImages.map((ref) => (
              <div key={ref.id} className="relative group">
                <img
                  src={ref.previewUrl}
                  alt="Reference"
                  className="w-16 h-16 object-cover rounded border border-gray-300 dark:border-gray-600"
                />
                <Button
                  variant="ghost"
                  onClick={() => removeReferenceImage(ref.id)}
                  className="h-auto w-4 min-w-0 absolute -top-1 -right-1 bg-red-500 hover:bg-red-500 text-white rounded-full text-xs p-0 opacity-0 group-hover:opacity-100 transition-opacity"
                >
                  x
                </Button>
              </div>
            ))}
            <Button
              variant="ghost"
              onClick={() => referenceInputRef.current?.click()}
              className="h-16 w-16 border-2 border-dashed border-gray-300 dark:border-gray-600 rounded text-gray-400 hover:border-[#619CD1] hover:text-[#619CD1] hover:bg-transparent transition-colors"
              disabled={isProcessing}
            >
              <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
              </svg>
            </Button>
          </div>
          <input
            ref={referenceInputRef}
            type="file"
            accept="image/*"
            multiple
            onChange={handleReferenceSelect}
            className="hidden"
          />
        </div>

        {/* Character Palette Builder */}
        <CharacterPaletteBuilder
          characters={characters}
          isProcessing={isProcessing}
          onAddCharacter={addCharacter}
          onRemoveCharacter={removeCharacter}
          onUpdateCharacter={updateCharacter}
          onSetCharacterReference={setCharacterReference}
          onRemoveCharacterReference={removeCharacterReference}
          onAddCharacterColor={addCharacterColor}
          onUpdateCharacterColor={updateCharacterColor}
          onRemoveCharacterColor={removeCharacterColor}
        />

        {/* Global Prompt */}
        <div>
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
            Scene Description (Optional)
          </label>
          <Textarea
            value={globalPrompt}
            onChange={(e) => setGlobalPrompt(e.target.value)}
            placeholder="Describe lighting, atmosphere, time of day, color palette... (e.g., 'warm sunset lighting, golden hour, soft shadows')"
            className="w-full px-3 py-2 !text-sm bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus-visible:ring-2 focus-visible:ring-[#619CD1]"
            rows={2}
            disabled={isProcessing}
          />
        </div>
      </div>

      {/* Control Bar */}
      <div className="flex items-center justify-between p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
        <div className="flex items-center gap-2">
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {panels.length} panels
          </span>
          {successCount > 0 && (
            <span className="text-xs bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 px-2 py-0.5 rounded-full">
              {successCount} colorized
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {successCount > 0 && (
            <Button
              variant="outline"
              onClick={handleDownloadAll}
              className="h-auto px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 hover:bg-gray-50 dark:hover:bg-gray-600"
            >
              Download ZIP
            </Button>
          )}
          {characters.length > 0 && (
            <Button
              variant="outline"
              onClick={() => setViewMode('character-review')}
              className="h-auto px-3 py-1.5 text-xs font-medium text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 border-blue-200 dark:border-blue-700 hover:bg-blue-100 dark:hover:bg-blue-900/40"
              title="Review every panel for one character side by side to spot color drift"
            >
              Review by character →
            </Button>
          )}
          {successCount > 0 && (
            <Button
              variant="outline"
              onClick={() => setViewMode('editor')}
              className="h-auto px-3 py-1.5 text-xs font-medium text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 border-blue-200 dark:border-blue-700 hover:bg-blue-100 dark:hover:bg-blue-900/40"
            >
              Go to Editor →
            </Button>
          )}
          {successCount > 0 && !isProcessing && (
            <Button
              variant="outline"
              onClick={cleanupAllPanels}
              className="h-auto px-4 py-1.5 text-xs font-medium text-teal-700 dark:text-teal-300 bg-teal-50 dark:bg-teal-900/20 border-teal-200 dark:border-teal-800 hover:bg-teal-100 dark:hover:bg-teal-900/40"
            >
              ✂ Clean Up All
            </Button>
          )}
          {panels.length > 0 && !isProcessing && (
            <Button
              variant="outline"
              onClick={handleClearAll}
              className="h-auto px-4 py-1.5 text-xs font-medium text-red-700 dark:text-red-300 bg-red-50 dark:bg-red-900/20 border-red-200 dark:border-red-800 hover:bg-red-100 dark:hover:bg-red-900/40"
              title="Remove all panels from the workspace (keeps reference images and character palettes)"
            >
              🗑 Clear All
            </Button>
          )}
          {isProcessing ? (
            <Button
              onClick={cancelProcessing}
              className="h-auto px-4 py-1.5 text-xs font-medium text-white bg-red-500 hover:bg-red-600 rounded-md"
            >
              Cancel
            </Button>
          ) : (
            <Button
              onClick={processAllPanels}
              disabled={panels.length === 0}
              className="h-auto px-4 py-1.5 text-xs font-medium text-white bg-[#619CD1] hover:bg-[#4A84BA] rounded-md disabled:opacity-50 disabled:cursor-not-allowed"
            >
              Colorize All
            </Button>
          )}
        </div>
      </div>

      {/* Batch Toolbar — only when something is selected */}
      {selected.size > 0 && (
        <div className="sticky top-0 z-20 p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-700 rounded-lg space-y-2">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold text-[#619CD1] dark:text-blue-300">
                {selected.size} selected
              </span>
              <Button
                variant="ghost"
                onClick={clearSelection}
                className="h-auto p-0 text-xs text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 hover:bg-transparent underline"
              >
                Clear selection
              </Button>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <Button
                onClick={batchCopyFromPrevious}
                className="h-auto px-3 py-1.5 text-xs font-medium text-white bg-[#619CD1] hover:bg-[#4A84BA] rounded-md"
                title="For each selected panel, inherit the tags of the panel immediately before it"
              >
                Copy tags from previous
              </Button>
              <div className="flex items-center gap-1">
                <Button
                  variant="outline"
                  onClick={batchApplyToNext}
                  className="h-auto px-3 py-1.5 text-xs font-medium text-[#619CD1] dark:text-blue-300 bg-white dark:bg-gray-700 border-blue-200 dark:border-blue-700 hover:bg-blue-100 dark:hover:bg-blue-900/40"
                  title="Copy the anchor panel's tags to the next N panels"
                >
                  Apply to next
                </Button>
                <Input
                  type="number"
                  min={1}
                  value={applyToNextN}
                  onChange={(e) => setApplyToNextN(Math.max(1, parseInt(e.target.value, 10) || 1))}
                  className="w-14 h-auto px-2 py-1.5 !text-xs bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 focus-visible:ring-1 focus-visible:ring-[#619CD1]"
                />
              </div>
              <Button
                variant="outline"
                onClick={batchClearTags}
                className="h-auto px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 hover:bg-gray-50 dark:hover:bg-gray-600"
                title="Remove all tags from selected panels (revert to full cast)"
              >
                Clear tags
              </Button>
              <Button
                variant="outline"
                onClick={batchRetry}
                className="h-auto px-3 py-1.5 text-xs font-medium text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-900/20 border-amber-200 dark:border-amber-800 hover:bg-amber-100 dark:hover:bg-amber-900/40"
                title="Retry colorization for selected panels (only Error/Colorized panels)"
              >
                Retry selected
              </Button>
            </div>
          </div>

          {/* Character chips: click to add, x to remove across selected */}
          {characters.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-blue-200/60 dark:border-blue-700/60">
              <span className="text-[10px] uppercase tracking-wider font-semibold text-gray-400 dark:text-gray-500 mr-1">
                Tag selected
              </span>
              {characters.map((character) => (
                <span
                  key={character.id}
                  className="inline-flex items-center gap-1 px-2 py-0.5 text-xs rounded-full border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-700 dark:text-gray-300"
                >
                  <Button
                    variant="ghost"
                    onClick={() => batchAddCharacter(character.id)}
                    className="h-auto p-0 hover:text-[#619CD1] hover:bg-transparent"
                    title={`Add ${character.name} to all selected panels`}
                  >
                    {character.name}
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => batchRemoveCharacter(character.id)}
                    className="h-auto p-0 text-gray-400 hover:text-red-500 dark:hover:text-red-400 hover:bg-transparent"
                    title={`Remove ${character.name} from all selected panels`}
                  >
                    ×
                  </Button>
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* File Library */}
      <div className="space-y-3">
        <div className="flex items-center gap-2 pb-2 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-200">File Library</h3>
          <span className="text-xs bg-gray-200 dark:bg-gray-700 text-gray-600 dark:text-gray-400 px-2 py-0.5 rounded-full">
            {Object.keys(fileLibrary).length} files
          </span>
          {isLoadingSplitterPanels && (
            <span className="text-xs text-[#619CD1]">Loading from ImageSplitter...</span>
          )}
        </div>

        {/* Upload Zone */}
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={handlePanelDrop}
          className="border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg p-6 text-center cursor-pointer hover:border-[#619CD1] dark:hover:border-[#619CD1] transition-colors"
          onClick={() => {
            const input = document.createElement('input');
            input.type = 'file';
            input.accept = 'image/*';
            input.multiple = true;
            input.onchange = (e) => {
              const files = Array.from((e.target as HTMLInputElement).files || []);
              if (files.length > 0) addFilesToLibrary(files);
            };
            input.click();
          }}
        >
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Drop manga panels here or click to browse
          </p>
        </div>

        {/* Library file list + Import controls */}
        {Object.keys(fileLibrary).length > 0 && (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs text-gray-500 dark:text-gray-400">
                {selectedLibraryFiles.size > 0
                  ? `${selectedLibraryFiles.size} selected — click files to toggle`
                  : 'Click files to select which to import'}
              </span>
              <div className="flex items-center gap-2">
                {selectedLibraryFiles.size > 0 && (
                  <Button
                    variant="ghost"
                    onClick={() => setSelectedLibraryFiles(new Set())}
                    className="h-auto p-0 text-xs text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 hover:bg-transparent underline whitespace-nowrap"
                  >
                    Clear selection
                  </Button>
                )}
                <Button
                  variant="ghost"
                  onClick={() => setSelectedLibraryFiles(new Set(Object.keys(fileLibrary)))}
                  className="h-auto p-0 text-xs text-[#619CD1] dark:text-blue-400 hover:underline hover:bg-transparent whitespace-nowrap"
                >
                  Select all
                </Button>
              </div>
            </div>
            <div className="flex flex-wrap gap-1 max-h-20 overflow-y-auto">
              {Object.keys(fileLibrary).map((name) => {
                const isSelected = selectedLibraryFiles.has(name);
                return (
                  <Button
                    key={name}
                    variant="ghost"
                    onClick={() => toggleLibraryFile(name)}
                    title={isSelected ? 'Selected — click to deselect' : 'Click to select'}
                    className={`h-auto text-xs px-2 py-0.5 rounded border transition-colors ${
                      isSelected
                        ? 'bg-blue-100 dark:bg-blue-900/40 text-[#619CD1] dark:text-blue-300 border-blue-300 dark:border-blue-600 hover:bg-blue-100 dark:hover:bg-blue-900/40'
                        : 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400 border-transparent hover:border-gray-300 dark:hover:border-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700'
                    }`}
                  >
                    {isSelected && <span className="mr-1">✓</span>}
                    {name}
                  </Button>
                );
              })}
            </div>
            <div className="flex items-center justify-end gap-2">
              {selectedLibraryFiles.size > 0 && (
                <Button
                  onClick={handleImportSelected}
                  className="h-auto px-3 py-1.5 text-xs font-medium text-white bg-[#619CD1] hover:bg-[#4A84BA] rounded-md whitespace-nowrap"
                >
                  Import Selected ({selectedLibraryFiles.size})
                </Button>
              )}
              <Button
                variant="outline"
                onClick={handleImportAll}
                className="h-auto px-3 py-1.5 text-xs font-medium text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 border-blue-200 dark:border-blue-700 hover:bg-blue-100 dark:hover:bg-blue-900/40 whitespace-nowrap"
              >
                Import All
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Workspace / Panel Grid */}
      <div className="space-y-4">
        <div className="flex items-center gap-2 pb-2 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-200">Workspace</h3>
          <span className="text-xs bg-gray-200 dark:bg-gray-700 text-gray-600 dark:text-gray-400 px-2 py-0.5 rounded-full">
            {panels.length} items
          </span>
        </div>

        {/* Filter bar */}
        {panels.length > 0 && (
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-1">
              {([
                { kind: 'all', label: 'All' },
                { kind: 'untagged', label: 'Untagged' },
                { kind: 'failed', label: 'Failed' },
              ] as const).map((opt) => {
                const active = filter.kind === opt.kind;
                return (
                  <Button
                    key={opt.kind}
                    variant="ghost"
                    onClick={() => applyFilter({ kind: opt.kind })}
                    className={`h-auto px-3 py-1 text-xs rounded-md border transition-colors ${
                      active
                        ? 'bg-[#619CD1] border-[#619CD1] text-white hover:bg-[#619CD1]'
                        : 'bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:border-[#619CD1] hover:text-[#619CD1] hover:bg-white dark:hover:bg-gray-700'
                    }`}
                  >
                    {opt.label}
                  </Button>
                );
              })}
              {characters.length > 0 && (
                <Select
                  value={filter.kind === 'character' ? filter.characterId : ''}
                  onValueChange={(v) => applyFilter(v ? { kind: 'character', characterId: v } : { kind: 'all' })}
                >
                  <SelectTrigger
                    className={`h-[30px] w-[160px] text-xs border ${
                      filter.kind === 'character'
                        ? 'bg-[#619CD1] border-[#619CD1] text-white'
                        : 'bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600'
                    }`}
                  >
                    <SelectValue placeholder="Character…" />
                  </SelectTrigger>
                  <SelectContent className="bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
                    {characters.map((c) => (
                      <SelectItem key={c.id} value={c.id} className="cursor-pointer text-xs">
                        {c.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
            <div className="flex items-center gap-3">
              <span className="text-xs text-gray-500 dark:text-gray-400">
                {displayedPanels.length} shown
              </span>
              {displayedPanels.length > 0 && (
                <Button
                  variant="ghost"
                  onClick={selectAllVisible}
                  className="h-auto p-0 text-xs text-[#619CD1] dark:text-blue-400 hover:text-[#4A84BA] hover:bg-transparent underline"
                >
                  Select all visible
                </Button>
              )}
            </div>
          </div>
        )}

        {isLoadingPanels ? (
          <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
            <div className="w-8 h-8 border-2 border-blue-500 border-t-transparent rounded-full animate-spin mb-3" />
            <p className="text-sm">Loading panels…</p>
          </div>
        ) : panels.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
            <p className="text-lg">
              Upload manga panels and add to workspace to begin colorization
            </p>
          </div>
        ) : displayedPanels.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12 text-gray-500 dark:text-gray-400">
            <p className="text-sm">No panels match this filter.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6">
            {displayedPanels.map((panel) => (
              <PanelCard
                key={panel.id}
                panel={panel}
                characters={characters}
                selected={selected.has(panel.id)}
                onToggleSelect={handleToggleSelect}
                onRemove={removePanel}
                onRetry={retryPanel}
                onColorize={processSinglePanel}
                onCleanup={cleanupPanel}
                onColorReplace={colorReplacePanel}
                onTag={tagPanel}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Character Palette Builder ────────────────────────────────────────────────

function CharacterPaletteBuilder({
  characters,
  isProcessing,
  onAddCharacter,
  onRemoveCharacter,
  onUpdateCharacter,
  onSetCharacterReference,
  onRemoveCharacterReference,
  onAddCharacterColor,
  onUpdateCharacterColor,
  onRemoveCharacterColor,
}: {
  characters: CharacterPalette[];
  isProcessing: boolean;
  onAddCharacter: (name: string, description?: string) => void;
  onRemoveCharacter: (id: string) => void;
  onUpdateCharacter: (id: string, patch: Partial<Pick<CharacterPalette, 'name' | 'description'>>) => void;
  onSetCharacterReference: (id: string, file: File) => Promise<void>;
  onRemoveCharacterReference: (id: string) => Promise<void>;
  onAddCharacterColor: (characterId: string, role: string, hex: string) => void;
  onUpdateCharacterColor: (characterId: string, colorId: string, patch: Partial<Pick<CharacterColorEntry, 'role' | 'hex'>>) => void;
  onRemoveCharacterColor: (characterId: string, colorId: string) => void;
}) {
  const charRefInputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  return (
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <div>
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400">
            Character Palettes
          </label>
          <p className="text-xs text-gray-400 dark:text-gray-500 mt-0.5">
            Define character colors to guide the AI colorization for each character
          </p>
        </div>
        <Button
          variant="outline"
          onClick={() => onAddCharacter('Character')}
          disabled={isProcessing}
          className="h-auto px-2.5 py-1 text-xs font-medium text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 border-blue-200 dark:border-blue-700 hover:bg-blue-100 dark:hover:bg-blue-900/40 disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap"
        >
          + Add Character
        </Button>
      </div>

      {characters.length > 0 && (
        <div className="space-y-3 mt-2">
          {characters.map((character) => (
            <div
              key={character.id}
              className="border border-gray-200 dark:border-gray-600 rounded-lg p-3 bg-white dark:bg-gray-700/50"
            >
              {/* Character header */}
              <div className="flex items-start gap-3">
                {/* Reference thumbnail */}
                <div className="relative flex-shrink-0">
                  <div
                    className="w-12 h-12 rounded border border-gray-300 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 flex items-center justify-center overflow-hidden cursor-pointer group"
                    onClick={() => {
                      if (!isProcessing) charRefInputRefs.current[character.id]?.click();
                    }}
                    title="Click to upload reference image"
                  >
                    {character.referenceBase64 ? (
                      <>
                        <img
                          src={`data:${character.referenceMimeType || 'image/jpeg'};base64,${character.referenceBase64}`}
                          alt={character.name}
                          className="w-full h-full object-cover"
                        />
                        {!isProcessing && (
                          <Button
                            variant="ghost"
                            onClick={(e) => {
                              e.stopPropagation();
                              onRemoveCharacterReference(character.id);
                            }}
                            className="h-auto w-auto absolute inset-0 bg-black/60 hover:bg-black/60 opacity-0 group-hover:opacity-100 transition-opacity text-white text-xs rounded"
                            title="Remove reference image"
                          >
                            Remove
                          </Button>
                        )}
                      </>
                    ) : (
                      <svg className="w-6 h-6 text-gray-400 dark:text-gray-500 group-hover:text-[#619CD1] transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
                      </svg>
                    )}
                  </div>
                  <input
                    ref={(el) => { charRefInputRefs.current[character.id] = el; }}
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (file) onSetCharacterReference(character.id, file);
                      e.target.value = '';
                    }}
                    disabled={isProcessing}
                  />
                </div>

                {/* Name + description */}
                <div className="flex-1 min-w-0 space-y-1.5">
                  <Input
                    type="text"
                    value={character.name}
                    onChange={(e) => onUpdateCharacter(character.id, { name: e.target.value })}
                    disabled={isProcessing}
                    placeholder="Character name"
                    className="w-full h-auto px-2 py-1 !text-sm bg-gray-50 dark:bg-gray-800 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus-visible:ring-1 focus-visible:ring-[#619CD1] disabled:opacity-60"
                  />
                  <Input
                    type="text"
                    value={character.description ?? ''}
                    onChange={(e) => onUpdateCharacter(character.id, { description: e.target.value })}
                    disabled={isProcessing}
                    placeholder="Physical traits to help AI identify in panel"
                    className="w-full h-auto px-2 py-1 !text-xs bg-gray-50 dark:bg-gray-800 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 placeholder-gray-400 focus-visible:ring-1 focus-visible:ring-[#619CD1] disabled:opacity-60"
                  />
                </div>

                {/* Remove character */}
                <Button
                  variant="ghost"
                  onClick={() => onRemoveCharacter(character.id)}
                  disabled={isProcessing}
                  className="h-auto w-auto flex-shrink-0 p-0.5 text-gray-400 hover:text-red-500 dark:hover:text-red-400 hover:bg-transparent rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                  title="Remove character"
                >
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                  </svg>
                </Button>
              </div>

              {/* Color swatches */}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                {character.colors.map((colorEntry) => (
                  <div key={colorEntry.id} className="flex items-center gap-1 bg-gray-100 dark:bg-gray-800 rounded px-1.5 py-1">
                    <input
                      type="color"
                      value={colorEntry.hex}
                      onChange={(e) => onUpdateCharacterColor(character.id, colorEntry.id, { hex: e.target.value })}
                      disabled={isProcessing}
                      className="w-5 h-5 rounded cursor-pointer border-0 p-0 bg-transparent disabled:cursor-not-allowed"
                      title={colorEntry.hex}
                    />
                    <Input
                      type="text"
                      value={colorEntry.role}
                      onChange={(e) => onUpdateCharacterColor(character.id, colorEntry.id, { role: e.target.value })}
                      disabled={isProcessing}
                      className="w-16 h-auto !text-xs bg-transparent border-0 text-gray-700 dark:text-gray-300 focus-visible:ring-0 disabled:opacity-60"
                      placeholder="Role"
                    />
                    <Button
                      variant="ghost"
                      onClick={() => onRemoveCharacterColor(character.id, colorEntry.id)}
                      disabled={isProcessing}
                      className="h-auto w-auto p-0 text-gray-400 hover:text-red-500 dark:hover:text-red-400 hover:bg-transparent transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                      title="Remove color"
                    >
                      <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                      </svg>
                    </Button>
                  </div>
                ))}
                <Button
                  variant="ghost"
                  onClick={() => onAddCharacterColor(character.id, 'Hair', '#000000')}
                  disabled={isProcessing}
                  className="h-auto p-0 text-xs text-[#619CD1] dark:text-blue-400 hover:text-[#4A84BA] dark:hover:text-blue-300 hover:bg-transparent transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  + Add Color
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// Panel Card Component
function PanelCard({
  panel,
  characters,
  selected,
  onToggleSelect,
  onRemove,
  onRetry,
  onColorize,
  onCleanup,
  onColorReplace,
  onTag,
}: {
  panel: PanelData;
  characters: CharacterPalette[];
  selected: boolean;
  onToggleSelect: (id: string, shiftKey: boolean) => void;
  onRemove: (id: string) => void;
  onRetry: (id: string) => void;
  onColorize: (id: string) => void;
  onCleanup: (id: string) => void;
  onColorReplace: (id: string, dataUrl: string) => void;
  onTag: (id: string, characterIds: string[]) => void;
}) {
  const [tagsOpen, setTagsOpen] = useState(false);
  const [isColorReplaceOpen, setIsColorReplaceOpen] = useState(false);
  const tagged = panel.characterIds ?? [];
  const usesFullCast = tagged.length === 0;

  const toggleTag = (characterId: string) => {
    const next = tagged.includes(characterId)
      ? tagged.filter((id) => id !== characterId)
      : [...tagged, characterId];
    onTag(panel.id, next);
  };

  const statusLabel = (() => {
    switch (panel.status) {
      case ProcessingStatus.Idle:
        return null;
      case ProcessingStatus.Pending:
        return (
          <span className="text-xs bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400 px-2 py-0.5 rounded-full animate-pulse">
            Colorizing...
          </span>
        );
      case ProcessingStatus.Success:
        return (
          <span className="text-xs bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 px-2 py-0.5 rounded-full">
            Colorized
          </span>
        );
      case ProcessingStatus.Error:
        return (
          <span className="text-xs bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400 px-2 py-0.5 rounded-full">
            Error
          </span>
        );
    }
  })();

  const resultSrc = panel.resultUrl?.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.resultUrl)}`
    : panel.resultUrl;

  return (
    <div className={`bg-white dark:bg-gray-800 border rounded-lg overflow-hidden ${
      selected ? 'border-[#619CD1] ring-1 ring-[#619CD1]' : 'border-gray-200 dark:border-gray-700'
    }`}>
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2 bg-gray-50 dark:bg-gray-800/80 border-b border-gray-200 dark:border-gray-700">
        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={selected}
            onClick={(e) => onToggleSelect(panel.id, (e as React.MouseEvent).shiftKey)}
            onChange={() => { /* handled in onClick to capture shiftKey */ }}
            className="w-4 h-4 accent-[#619CD1] cursor-pointer"
            title="Select panel (shift-click to select a range)"
          />
          <span className="text-sm font-medium text-gray-700 dark:text-gray-300 truncate max-w-[200px]">
            {panel.fileName}
          </span>
          {statusLabel}
        </div>
        <div className="flex items-center gap-1">
          {characters.length > 0 && (
            <>
              {usesFullCast ? (
                <span
                  className="px-1.5 py-0.5 text-[10px] text-gray-400 dark:text-gray-500 italic"
                  title="No characters tagged — this panel sends every defined character palette to the colorizer"
                >
                  Uses full cast
                </span>
              ) : (
                <span
                  className="px-1.5 py-0.5 text-[10px] font-medium text-[#619CD1] dark:text-blue-400"
                  title={`Only these characters are sent for this panel: ${characters
                    .filter((c) => tagged.includes(c.id))
                    .map((c) => c.name)
                    .join(', ')}`}
                >
                  {tagged.length} tagged
                </span>
              )}
              <Button
                variant="ghost"
                onClick={() => setTagsOpen((v) => !v)}
                className={`h-auto px-2 py-1 text-xs rounded transition-colors ${
                  tagsOpen
                    ? 'text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 hover:bg-blue-50 dark:hover:bg-blue-900/20'
                    : 'text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700'
                }`}
                title="Tag the characters in this panel"
              >
                Characters
              </Button>
            </>
          )}
          {panel.status === ProcessingStatus.Idle && (
            <Button
              variant="ghost"
              onClick={() => onColorize(panel.id)}
              className="h-auto px-2 py-1 text-xs text-[#619CD1] dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-900/20 rounded"
              title="Colorize this panel"
            >
              Colorize
            </Button>
          )}
          {(panel.status === ProcessingStatus.Error || panel.status === ProcessingStatus.Success) && (
            <Button
              variant="ghost"
              onClick={() => onRetry(panel.id)}
              className="h-auto px-2 py-1 text-xs text-[#619CD1] dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-900/20 rounded"
              title="Retry colorization"
            >
              Retry
            </Button>
          )}
          {panel.status === ProcessingStatus.Success && panel.resultUrl && (
            <Button
              variant="ghost"
              onClick={() => onCleanup(panel.id)}
              className="h-auto px-2 py-1 text-xs text-teal-600 dark:text-teal-400 hover:bg-teal-50 dark:hover:bg-teal-900/20 rounded"
              title="Remove text, speech bubbles, and panel borders"
            >
              ✂ Clean Up
            </Button>
          )}
          {panel.status === ProcessingStatus.Success && panel.resultUrl && (
            <Button
              variant="ghost"
              onClick={() => setIsColorReplaceOpen(true)}
              className="h-auto px-2 py-1 text-xs text-violet-600 dark:text-violet-400 hover:bg-violet-50 dark:hover:bg-violet-900/20 rounded"
              title="Replace colors by clicking on a region"
            >
              Edit Colors
            </Button>
          )}
          <Button
            variant="ghost"
            onClick={() => onRemove(panel.id)}
            className="h-auto px-2 py-1 text-xs text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-900/20 rounded"
            title="Remove"
          >
            Remove
          </Button>
        </div>
      </div>

      {/* Quiet, on-demand character tagging chips */}
      {tagsOpen && characters.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 px-4 py-2 bg-gray-50/60 dark:bg-gray-800/40 border-b border-gray-200 dark:border-gray-700">
          {characters.map((character) => {
            const isTagged = tagged.includes(character.id);
            return (
              <Button
                key={character.id}
                variant="ghost"
                onClick={() => toggleTag(character.id)}
                className={`h-auto px-2 py-0.5 text-xs rounded-full border transition-colors ${
                  isTagged
                    ? 'bg-[#619CD1] border-[#619CD1] text-white hover:bg-[#4A84BA]'
                    : 'bg-transparent border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:border-[#619CD1] hover:text-[#619CD1] hover:bg-transparent'
                }`}
                title={isTagged ? `Remove ${character.name} from this panel` : `Tag ${character.name} in this panel`}
              >
                {character.name}
              </Button>
            );
          })}
          {!usesFullCast && (
            <Button
              variant="ghost"
              onClick={() => onTag(panel.id, [])}
              className="h-auto p-0 text-xs text-gray-400 dark:text-gray-500 hover:text-gray-600 dark:hover:text-gray-300 hover:bg-transparent"
              title="Clear tags — revert to sending the full cast"
            >
              Clear
            </Button>
          )}
        </div>
      )}

      {/* Content: Side by side comparison */}
      <div className="grid grid-cols-2 gap-0">
        {/* Original */}
        <div className="border-r border-gray-200 dark:border-gray-700">
          <div className="px-2 py-1 bg-gray-100 dark:bg-gray-900/50 text-center">
            <span className="text-xs text-gray-500 dark:text-gray-400">Original</span>
          </div>
          <div className="aspect-video bg-gray-100 dark:bg-gray-900 flex items-center justify-center">
            <img
              src={panel.previewUrl}
              alt="Original"
              loading="lazy"
              decoding="async"
              className="max-w-full max-h-full object-contain"
            />
          </div>
        </div>

        {/* Colorized */}
        <div>
          <div className="px-2 py-1 bg-gray-100 dark:bg-gray-900/50 text-center">
            <span className="text-xs text-gray-500 dark:text-gray-400">Colorized</span>
          </div>
          <div className="aspect-video bg-gray-100 dark:bg-gray-900 flex items-center justify-center">
            {panel.status === ProcessingStatus.Pending ? (
              <div className="flex flex-col items-center gap-2">
                <div className="w-8 h-8 border-2 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
                <span className="text-xs text-gray-400">Processing...</span>
              </div>
            ) : panel.status === ProcessingStatus.Success && resultSrc ? (
              <div
                className="relative group/img w-full h-full flex items-center justify-center cursor-pointer"
                onDoubleClick={() => setIsColorReplaceOpen(true)}
                title="Double-click to edit colors"
              >
                <img
                  src={resultSrc}
                  alt="Colorized"
                  loading="lazy"
                  decoding="async"
                  className="max-w-full max-h-full object-contain"
                />
                <div className="absolute bottom-2 right-2 opacity-0 group-hover/img:opacity-100 transition-opacity flex gap-2">
                  <Button
                    variant="ghost"
                    onClick={async () => {
                      try {
                        const response = await fetch(resultSrc);
                        const blob = await response.blob();
                        const url = URL.createObjectURL(blob);
                        const link = document.createElement('a');
                        link.href = url;
                        const lastDot = panel.fileName.lastIndexOf('.');
                        const baseName = lastDot !== -1 ? panel.fileName.substring(0, lastDot) : panel.fileName;
                        link.download = `${baseName}-colorized.png`;
                        link.click();
                        URL.revokeObjectURL(url);
                      } catch (err) {
                        console.error('Failed to download image', err);
                      }
                    }}
                    className="h-auto w-auto bg-black/70 hover:bg-black/90 text-white p-2 rounded"
                    title="Download Image"
                  >
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
                    </svg>
                  </Button>
                </div>
              </div>
            ) : panel.status === ProcessingStatus.Error ? (
              <div className="text-center p-4">
                <span className="text-xs text-red-400">{panel.error || 'Processing failed'}</span>
              </div>
            ) : (
              <span className="text-xs text-gray-400">Not processed</span>
            )}
          </div>
        </div>
      </div>

      {/* Color Replace Modal */}
      {isColorReplaceOpen && panel.resultUrl && (
        <ColorReplaceModal
          imageUrl={panel.resultUrl}
          onSubmit={(dataUrl) => {
            onColorReplace(panel.id, dataUrl);
            setIsColorReplaceOpen(false);
          }}
          onClose={() => setIsColorReplaceOpen(false)}
        />
      )}
    </div>
  );
}

// ─── Character Review View ────────────────────────────────────────────────────
//
// "Is this character's color consistent across the chapter?" answered at a glance:
// pick a character, see every panel tagged with them (colorized result) side by
// side, with their reference swatches pinned so drift is obvious. Fix inline via
// Retry / Remix without leaving the view.

function CharacterReview({
  panels,
  characters,
  onBack,
  onRetry,
  onRemix,
}: {
  panels: PanelData[];
  characters: CharacterPalette[];
  onBack: () => void;
  onRetry: (id: string) => void;
  onRemix: (id: string, prompt: string) => void;
}) {
  // Count of tagged panels per character (drives the selector labels).
  const countByCharacter = React.useMemo(() => {
    const counts: Record<string, number> = {};
    for (const c of characters) counts[c.id] = 0;
    for (const p of panels) {
      for (const cid of p.characterIds ?? []) {
        if (cid in counts) counts[cid] += 1;
      }
    }
    return counts;
  }, [panels, characters]);

  // Default to the first character that actually has tagged panels, else the first.
  const [selectedId, setSelectedId] = useState<string>(() => {
    const withPanels = characters.find((c) => (countByCharacter[c.id] ?? 0) > 0);
    return withPanels?.id ?? characters[0]?.id ?? '';
  });

  const selectedCharacter = characters.find((c) => c.id === selectedId) ?? null;

  // Self-heal the selection: if the selected character was deleted while the
  // view is open, `selectedId` would point at nothing and the grid would be
  // stuck empty with no active selector button. Re-sync to the first character
  // that has tagged panels (else the first), mirroring the initializer above.
  React.useEffect(() => {
    if (selectedId && characters.some((c) => c.id === selectedId)) return;
    const withPanels = characters.find((c) => (countByCharacter[c.id] ?? 0) > 0);
    const next = withPanels?.id ?? characters[0]?.id ?? '';
    if (next !== selectedId) setSelectedId(next);
  }, [characters, selectedId, countByCharacter]);

  const characterPanels = React.useMemo(
    () =>
      selectedId
        ? panels.filter((p) => (p.characterIds ?? []).includes(selectedId))
        : [],
    [panels, selectedId]
  );

  // No characters at all — nothing to review.
  if (characters.length === 0) {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
          <div>
            <h3 className="text-lg font-bold text-gray-800 dark:text-gray-200">Review by Character</h3>
          </div>
          <Button
            variant="ghost"
            onClick={onBack}
            className="h-auto px-3 py-1.5 text-xs font-medium text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200"
          >
            ← Back to Upload
          </Button>
        </div>
        <div className="py-16 text-center text-gray-500 dark:text-gray-400">
          <p>Define characters in the palette builder, then tag panels to review them here.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg sticky top-0 z-10">
        <div>
          <h3 className="text-lg font-bold text-gray-800 dark:text-gray-200">Review by Character</h3>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Compare a character&apos;s colors across every tagged panel to catch drift
          </p>
        </div>
        <Button
          variant="ghost"
          onClick={onBack}
          className="h-auto px-3 py-1.5 text-xs font-medium text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200"
        >
          ← Back to Upload
        </Button>
      </div>

      {/* Character selector */}
      <div className="flex flex-wrap items-center gap-1.5">
        {characters.map((character) => {
          const count = countByCharacter[character.id] ?? 0;
          const active = character.id === selectedId;
          return (
            <Button
              key={character.id}
              variant="ghost"
              onClick={() => setSelectedId(character.id)}
              className={`h-auto gap-1.5 px-3 py-1.5 text-xs rounded-md border transition-colors ${
                active
                  ? 'bg-[#619CD1] border-[#619CD1] text-white hover:bg-[#619CD1]'
                  : 'bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:border-[#619CD1] hover:text-[#619CD1] hover:bg-white dark:hover:bg-gray-700'
              }`}
              title={`${count} panel${count === 1 ? '' : 's'} tagged with ${character.name}`}
            >
              <span className="font-medium">{character.name}</span>
              <span
                className={`px-1.5 py-0.5 text-[10px] rounded-full ${
                  active
                    ? 'bg-white/25 text-white'
                    : 'bg-gray-200 dark:bg-gray-600 text-gray-600 dark:text-gray-300'
                }`}
              >
                {count}
              </span>
            </Button>
          );
        })}
      </div>

      {/* Reference swatches for the selected character */}
      {selectedCharacter && (
        <div className="flex flex-wrap items-center gap-2 p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
          <span className="text-[10px] uppercase tracking-wider font-semibold text-gray-400 dark:text-gray-500 mr-1">
            Reference colors
          </span>
          {selectedCharacter.colors.length > 0 ? (
            selectedCharacter.colors.map((c) => (
              <div
                key={c.id}
                className="flex items-center gap-1.5 bg-white dark:bg-gray-700 border border-gray-200 dark:border-gray-600 rounded px-2 py-1"
                title={`${c.role}: ${c.hex}`}
              >
                <span
                  className="w-4 h-4 rounded border border-gray-300 dark:border-gray-500"
                  style={{ backgroundColor: c.hex }}
                />
                <span className="text-xs text-gray-600 dark:text-gray-300">{c.role}</span>
              </div>
            ))
          ) : (
            <span className="text-xs text-gray-400 dark:text-gray-500 italic">
              No reference colors defined for this character
            </span>
          )}
        </div>
      )}

      {/* Grid of this character's panels */}
      {characterPanels.length === 0 ? (
        <div className="py-16 text-center text-gray-500 dark:text-gray-400">
          <p className="text-sm">No panels tagged with this character yet.</p>
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
          {characterPanels.map((panel) => (
            <CharacterReviewCard
              key={panel.id}
              panel={panel}
              onRetry={onRetry}
              onRemix={onRemix}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function CharacterReviewCard({
  panel,
  onRetry,
  onRemix,
}: {
  panel: PanelData;
  onRetry: (id: string) => void;
  onRemix: (id: string, prompt: string) => void;
}) {
  const [remixOpen, setRemixOpen] = useState(false);
  const [remixPrompt, setRemixPrompt] = useState('');

  const resultSrc = panel.resultUrl?.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.resultUrl)}`
    : panel.resultUrl;

  const isProcessing = panel.status === ProcessingStatus.Pending;
  const hasResult = panel.status === ProcessingStatus.Success && !!resultSrc;

  const handleRemixSubmit = () => {
    if (!remixPrompt.trim()) return;
    onRemix(panel.id, remixPrompt);
    setRemixOpen(false);
    setRemixPrompt('');
  };

  return (
    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden flex flex-col">
      {/* Result thumbnail — uniform size for at-a-glance comparison */}
      <div className="relative aspect-square bg-gray-100 dark:bg-gray-900 flex items-center justify-center flex-shrink-0">
        {hasResult ? (
          <img src={resultSrc!} alt={panel.fileName} loading="lazy" decoding="async" className="w-full h-full object-contain" />
        ) : (
          <span className="text-xs text-gray-400 dark:text-gray-500">
            {isProcessing ? 'Processing...' : 'No result'}
          </span>
        )}
        {isProcessing && (
          <div className="absolute inset-0 bg-black/50 flex items-center justify-center">
            <div className="w-7 h-7 border-2 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
          </div>
        )}
        {panel.status === ProcessingStatus.Error && (
          <div className="absolute top-1 right-1 text-[10px] bg-red-500/90 text-white px-1.5 py-0.5 rounded">
            Error
          </div>
        )}
      </div>

      {/* Inline fix actions */}
      <div className="p-2 flex flex-col gap-1.5 flex-1">
        <span className="text-[10px] font-mono text-gray-500 dark:text-gray-400 truncate" title={panel.fileName}>
          {panel.fileName}
        </span>
        {remixOpen ? (
          <div className="space-y-1.5">
            <Textarea
              className="w-full px-2 py-1.5 !text-xs bg-gray-50 dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 placeholder-gray-400 resize-none focus-visible:ring-1 focus-visible:ring-[#619CD1]"
              placeholder="e.g. match hair color to reference..."
              rows={2}
              value={remixPrompt}
              onChange={(e) => setRemixPrompt(e.target.value)}
            />
            <div className="flex gap-1.5">
              <Button
                onClick={handleRemixSubmit}
                disabled={!remixPrompt.trim()}
                className="h-auto flex-1 px-2 py-1 text-[11px] font-medium text-white bg-[#619CD1] hover:bg-[#4A84BA] rounded disabled:opacity-50"
              >
                Remix
              </Button>
              <Button
                variant="ghost"
                onClick={() => setRemixOpen(false)}
                className="h-auto px-2 py-1 text-[11px] font-medium text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"
              >
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex gap-1.5">
            <Button
              variant="ghost"
              onClick={() => onRetry(panel.id)}
              disabled={isProcessing}
              className="h-auto flex-1 px-2 py-1 text-[11px] font-medium text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-700 rounded hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50"
              title="Re-run colorization for this panel"
            >
              🔄 Retry
            </Button>
            <Button
              variant="ghost"
              onClick={() => { setRemixOpen(true); setRemixPrompt(''); }}
              disabled={isProcessing || !hasResult}
              className="h-auto flex-1 px-2 py-1 text-[11px] font-medium text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-700 rounded hover:bg-blue-100 dark:hover:bg-blue-900/40 disabled:opacity-50"
              title="Remix this panel with a correction prompt"
            >
              🎨 Remix
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Panel Editor View ────────────────────────────────────────────────────────

const TIME_OF_DAY_OPTIONS = ['Morning', 'Daylight', 'Evening', 'Night'] as const;

function PanelEditor({
  panels,
  onBack,
  onDownloadAll,
  onRegenerate,
  onRemix,
  onInpaint,
  onCleanup,
  onConvertTimeOfDay,
}: {
  panels: PanelData[];
  onBack: () => void;
  onDownloadAll: () => void;
  onRegenerate: (id: string) => void;
  onRemix: (id: string, prompt: string) => void;
  onInpaint: (id: string, maskDataUrl: string, prompt: string, strength: number, width: number, height: number) => void;
  onCleanup: (id: string) => void;
  onConvertTimeOfDay: (id: string, time: string) => void;
}) {
  const completedPanels = panels.filter((p) => p.status === ProcessingStatus.Success && p.resultUrl);

  return (
    <div className="space-y-4">
      {/* Editor Header */}
      <div className="flex items-center justify-between p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg sticky top-0 z-10">
        <div>
          <h3 className="text-lg font-bold text-gray-800 dark:text-gray-200">Panel Editor</h3>
          <p className="text-xs text-gray-500 dark:text-gray-400">Review, refine, and remix your results</p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            onClick={onBack}
            className="h-auto px-3 py-1.5 text-xs font-medium text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200"
          >
            ← Back to Upload
          </Button>
          {completedPanels.length > 0 && (
            <Button
              variant="outline"
              onClick={onDownloadAll}
              className="h-auto px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 hover:bg-gray-50 dark:hover:bg-gray-600"
            >
              Download All (ZIP)
            </Button>
          )}
        </div>
      </div>

      {/* Panel Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {panels.map((panel, index) => (
          <EditorPanelCard
            key={panel.id}
            panel={panel}
            index={index}
            onRegenerate={onRegenerate}
            onRemix={onRemix}
            onInpaint={onInpaint}
            onCleanup={onCleanup}
            onConvertTimeOfDay={onConvertTimeOfDay}
          />
        ))}
      </div>

      {panels.length === 0 && (
        <div className="py-16 text-center text-gray-500 dark:text-gray-400">
          <p>No panels in workspace. Go back to upload panels first.</p>
        </div>
      )}
    </div>
  );
}

function EditorPanelCard({
  panel,
  index,
  onRegenerate,
  onRemix,
  onInpaint,
  onCleanup,
  onConvertTimeOfDay,
}: {
  panel: PanelData;
  index: number;
  onRegenerate: (id: string) => void;
  onRemix: (id: string, prompt: string) => void;
  onInpaint: (id: string, maskDataUrl: string, prompt: string, strength: number, width: number, height: number) => void;
  onCleanup: (id: string) => void;
  onConvertTimeOfDay: (id: string, time: string) => void;
}) {
  const [remixOpen, setRemixOpen] = useState(false);
  const [remixPrompt, setRemixPrompt] = useState('');
  const [isInpaintOpen, setIsInpaintOpen] = useState(false);

  const resultSrc = panel.resultUrl?.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.resultUrl)}`
    : panel.resultUrl;

  const isProcessing = panel.status === ProcessingStatus.Pending;
  const hasResult = panel.status === ProcessingStatus.Success && resultSrc;

  const handleRemixSubmit = () => {
    if (!remixPrompt.trim()) return;
    onRemix(panel.id, remixPrompt);
    setRemixOpen(false);
    setRemixPrompt('');
  };

  return (
    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden flex flex-col">
      {/* Image Preview */}
      <div className="relative aspect-video bg-gray-100 dark:bg-gray-900 flex items-center justify-center flex-shrink-0">
        {hasResult ? (
          <img src={resultSrc!} alt={`Panel ${index + 1}`} loading="lazy" decoding="async" className="w-full h-full object-contain" />
        ) : (
          <span className="text-sm text-gray-400 dark:text-gray-500">
            {isProcessing ? 'Processing...' : 'No result yet'}
          </span>
        )}
        {isProcessing && (
          <div className="absolute inset-0 bg-black/50 flex items-center justify-center">
            <div className="w-8 h-8 border-2 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
          </div>
        )}
      </div>

      {/* Action Bar */}
      <div className="p-3 flex flex-col gap-2 flex-1">
        {/* Panel label + status */}
        <div className="flex items-center justify-between">
          <span className="text-xs font-mono text-gray-500 dark:text-gray-400">Panel {index + 1}</span>
          {panel.status === ProcessingStatus.Success && (
            <span className="text-xs text-green-500">Colorized</span>
          )}
          {panel.status === ProcessingStatus.Error && (
            <span className="text-xs text-red-400 truncate max-w-[140px]" title={panel.error}>Error</span>
          )}
          {isProcessing && (
            <span className="text-xs text-yellow-500 animate-pulse">Processing...</span>
          )}
        </div>

        {/* Regenerate / Remix / Inpaint buttons */}
        {hasResult && !remixOpen && (
          <div className="flex gap-2 flex-wrap">
            <Button
              variant="ghost"
              onClick={() => onRegenerate(panel.id)}
              disabled={isProcessing}
              className="h-auto flex-1 px-2 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-700 rounded hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50"
            >
              🔄 Regenerate
            </Button>
            <Button
              variant="ghost"
              onClick={() => { setRemixOpen(true); setRemixPrompt(''); }}
              disabled={isProcessing}
              className="h-auto flex-1 px-2 py-1.5 text-xs font-medium text-[#619CD1] dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-700 rounded hover:bg-blue-100 dark:hover:bg-blue-900/40 disabled:opacity-50"
            >
              🎨 Remix
            </Button>
            <Button
              variant="ghost"
              onClick={() => setIsInpaintOpen(true)}
              disabled={isProcessing}
              className="h-auto flex-1 px-2 py-1.5 text-xs font-medium text-orange-600 dark:text-orange-400 bg-orange-50 dark:bg-orange-900/20 border border-orange-200 dark:border-orange-800 rounded hover:bg-orange-100 dark:hover:bg-orange-900/40 disabled:opacity-50"
            >
              🖌️ Inpaint
            </Button>
            <Button
              variant="ghost"
              onClick={() => onCleanup(panel.id)}
              disabled={isProcessing}
              className="h-auto flex-1 px-2 py-1.5 text-xs font-medium text-teal-600 dark:text-teal-400 bg-teal-50 dark:bg-teal-900/20 border border-teal-200 dark:border-teal-800 rounded hover:bg-teal-100 dark:hover:bg-teal-900/40 disabled:opacity-50"
              title="Remove text, speech bubbles, SFX, and panel borders"
            >
              ✂ Clean Up
            </Button>
          </div>
        )}

        {/* Inpaint Modal */}
        {isInpaintOpen && resultSrc && (
          <InpaintModal
            imageUrl={resultSrc}
            onSubmit={(maskDataUrl, prompt, strength, width, height) => {
              setIsInpaintOpen(false);
              onInpaint(panel.id, maskDataUrl, prompt, strength, width, height);
            }}
            onClose={() => setIsInpaintOpen(false)}
          />
        )}

        {/* Remix prompt input */}
        {remixOpen && (
          <div className="space-y-2">
            <Textarea
              className="w-full px-2 py-1.5 !text-xs bg-gray-50 dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 placeholder-gray-400 resize-none focus-visible:ring-1 focus-visible:ring-[#619CD1]"
              placeholder="e.g. make it rainy, add dramatic lighting..."
              rows={2}
              value={remixPrompt}
              onChange={(e) => setRemixPrompt(e.target.value)}
            />
            <div className="flex gap-2">
              <Button
                onClick={handleRemixSubmit}
                disabled={!remixPrompt.trim()}
                className="h-auto flex-1 px-2 py-1.5 text-xs font-medium text-white bg-[#619CD1] hover:bg-[#4A84BA] rounded disabled:opacity-50"
              >
                Generate Remix
              </Button>
              <Button
                variant="ghost"
                onClick={() => setRemixOpen(false)}
                className="h-auto px-2 py-1.5 text-xs font-medium text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"
              >
                Cancel
              </Button>
            </div>
          </div>
        )}

        {/* Time of Day */}
        {hasResult && !remixOpen && (
          <div>
            <p className="text-[10px] font-semibold text-gray-400 dark:text-gray-500 uppercase tracking-wider mb-1">
              Time of Day
            </p>
            <div className="grid grid-cols-4 gap-1">
              {TIME_OF_DAY_OPTIONS.map((time) => (
                <Button
                  key={time}
                  variant="ghost"
                  onClick={() => onConvertTimeOfDay(panel.id, time)}
                  disabled={isProcessing}
                  className={`h-auto py-1 text-[10px] rounded border transition-colors disabled:opacity-50 ${
                    panel.timeOfDay === time
                      ? 'bg-indigo-900/50 border-indigo-500 text-indigo-200 dark:bg-indigo-900/60 hover:bg-indigo-900/50'
                      : 'bg-gray-100 dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-600'
                  }`}
                >
                  {time}
                </Button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
