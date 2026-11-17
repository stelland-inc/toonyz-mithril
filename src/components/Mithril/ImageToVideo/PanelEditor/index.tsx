"use client";

import { GEMINI_IMAGE_FLASH_MODEL, GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import React, { useCallback, useRef } from 'react';
import { v4 as uuidv4 } from 'uuid';
import JSZip from 'jszip';
import { ControlBar } from './ControlBar';
import { FileLibrary } from './FileLibrary';
import { PanelCard } from './PanelCard';
import { usePanelEditor } from './usePanelEditor';
import { useMithril } from '../../MithrilContext';
import { ProcessingStatus, PanelData } from './types';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/shadcnUI/Select';
import { Button } from '@/components/shadcnUI/Button';

// Helper to read file to base64 for saving JSON
const fileToBase64 = (file: File): Promise<string> => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.readAsDataURL(file);
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
  });
};

// Helper base64 to File for loading JSON
const base64ToFile = (
  base64: string,
  filename: string,
  mimeType: string
): File => {
  const arr = base64.split(',');
  const bstr = atob(arr[1]);
  let n = bstr.length;
  const u8arr = new Uint8Array(n);
  while (n--) {
    u8arr[n] = bstr.charCodeAt(n);
  }
  return new File([u8arr], filename, { type: mimeType });
};

// Re-export types for external consumers
export type {
  AspectRatio,
  ProcessingStatus,
  PanelData,
  PanelEditorConfig,
  PanelEditorState,
} from './types';

const addImageToZip = async (zip: JSZip, fileName: string, imageUrl: string): Promise<void> => {
  if (imageUrl.startsWith('data:')) {
    const base64Data = imageUrl.split(',')[1];
    zip.file(fileName, base64Data, { base64: true });
    return;
  }

  if (imageUrl.startsWith('blob:') || imageUrl.startsWith('http')) {
    const fetchUrl = imageUrl.startsWith('http')
      ? `/api/mithril/s3/proxy?url=${encodeURIComponent(imageUrl)}`
      : imageUrl;
    const response = await fetch(fetchUrl);
    const blob = await response.blob();
    zip.file(fileName, blob);
  }
};

export default function PanelEditor() {
  const { currentProjectId } = useMithril();

  const {
    state,
    provider,
    setProvider,
    isLoadingSplitterPanels,
    isLoadingPanels,
    addFilesToLibrary,
    removeFileFromLibrary,
    clearFileLibrary,
    importFileFromLibrary,
    importAllFromLibrary,
    addPanelsFromManifest,
    addPanels,
    loadPanels,
    removePanel,
    updateConfig,
    processAllPanels,
    cancelProcessing,
    cancelPanel,
    retryPanel,
    refinePanel,
    inpaintPanel,
    remixPanel,
    extractBackground,
    clearPanels,
    successCount,
  } = usePanelEditor({ projectId: currentProjectId || '' });

  const { fileLibrary, panels, config, isProcessing } = state;
  const workspaceRef = useRef<HTMLDivElement>(null);

  // Bulk Download ZIP
  const handleDownloadAll = useCallback(async () => {
    const exportablePanels = panels.filter(
      (p) => (p.status === ProcessingStatus.Success && p.resultUrl) || p.backgroundUrl
    );
    if (exportablePanels.length === 0) return;

    const zip = new JSZip();

    for (let i = 0; i < exportablePanels.length; i++) {
      const panel = exportablePanels[i];
      const globalIndex = panels.indexOf(panel);
      const fileName = `${String(globalIndex + 1).padStart(3, '0')}.png`;

      if (panel.status === ProcessingStatus.Success && panel.resultUrl) {
        try {
          await addImageToZip(zip, fileName, panel.resultUrl);
        } catch (err) {
          console.error(`Failed to fetch image for ${fileName}`, err);
        }
      }

      if (panel.backgroundUrl) {
        const bgFileName = `${String(globalIndex + 1).padStart(3, '0')}_bg.png`;
        try {
          await addImageToZip(zip, bgFileName, panel.backgroundUrl);
        } catch (err) {
          console.error(`Failed to fetch background image for ${bgFileName}`, err);
        }
      }
    }

    try {
      const content = await zip.generateAsync({ type: 'blob' });
      const url = URL.createObjectURL(content);
      const a = document.createElement('a');
      a.href = url;
      a.download = `panel-editor-batch-${new Date().toISOString().slice(0, 10)}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Failed to generate ZIP', err);
      alert('Failed to generate ZIP file.');
    }
  }, [panels]);

  // Save Project to JSON
  const handleSaveProject = async () => {
    if (panels.length === 0) return;

    try {
      const serializablePanels = await Promise.all(
        panels.map(async (p) => {
          let file = p.file;
          if (!file && p.originalImageRef) {
            const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(p.originalImageRef)}`);
            if (res.ok) {
              const blob = await res.blob();
              file = new File([blob], p.fileName, { type: blob.type || 'image/jpeg' });
            }
          }
          const base64Original = file ? await fileToBase64(file) : '';
          return {
            id: p.id,
            status: p.status,
            resultUrl: p.resultUrl,
            backgroundUrl: p.backgroundUrl,
            backgroundStatus: p.backgroundStatus,
            backgroundError: p.backgroundError,
            error: p.error,
            originalData: base64Original,
            originalName: p.fileName,
            originalType: file?.type ?? 'image/jpeg',
          };
        })
      );

      const data = {
        version: 1,
        createdAt: new Date().toISOString(),
        config,
        panels: serializablePanels,
      };

      const blob = new Blob([JSON.stringify(data)], {
        type: 'application/json',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `panel-editor-project-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Failed to save project', err);
      alert('Failed to save project.');
    }
  };

  // Load Project from JSON
  const handleLoadProject = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        const json = JSON.parse(ev.target?.result as string);
        if (json.panels && Array.isArray(json.panels)) {
          const loadedPanels: PanelData[] = json.panels.map((p: any) => {
            const panelFile = base64ToFile(
              p.originalData,
              p.originalName,
              p.originalType
            );
            return {
              id: p.id || uuidv4(),
              file: panelFile,
              previewUrl: URL.createObjectURL(panelFile),
              fileName: p.originalName,
              status: p.status || ProcessingStatus.Idle,
              resultUrl: p.resultUrl,
              backgroundUrl: p.backgroundUrl,
              backgroundStatus: p.backgroundStatus,
              backgroundError: p.backgroundError,
              error: p.error,
            };
          });
          // Clear existing panels and load with full metadata preserved
          loadPanels(loadedPanels, json.config);
        }
      } catch (err) {
        console.error('Failed to load project', err);
        alert('Invalid project file or format.');
      }
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-800 dark:text-gray-200">Panel Editor</h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm mt-1">
          Transform comic panels into text-free illustrations with AI
        </p>
      </div>

      {/* Settings: Provider */}
      <div className="p-4 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
        <div className="max-w-xs">
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
            AI Provider
          </label>
          <Select
            value={provider}
            onValueChange={(v) => setProvider(v as 'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev')}
            disabled={state.isProcessing}
          >
            <SelectTrigger className="w-full bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
              <SelectValue placeholder="Select provider" />
            </SelectTrigger>
            <SelectContent className="bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600">
              <SelectItem value="gemini" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Nano Banana Pro <span className="text-gray-500 dark:text-gray-400 font-normal">({GEMINI_IMAGE_PRO_MODEL})</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">Google — image editing with source image</span>
                </div>
              </SelectItem>
              <SelectItem value="gemini_flash" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Nano Banana 2 <span className="text-gray-500 dark:text-gray-400 font-normal">({GEMINI_IMAGE_FLASH_MODEL})</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">Google — fast image generation at low latency</span>
                </div>
              </SelectItem>
              <SelectItem value="grok" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Grok Aurora <span className="text-gray-500 dark:text-gray-400 font-normal">(grok-2-image-1212)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">xAI — vision analysis + image generation</span>
                </div>
              </SelectItem>
              <SelectItem value="z_image_turbo" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Z-Image Turbo <span className="text-gray-500 dark:text-gray-400 font-normal">(z-image-turbo)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">ModelsLab — fast image-to-image transformation</span>
                </div>
              </SelectItem>
              <SelectItem value="flux2_dev" className="cursor-pointer">
                <div className="flex flex-col">
                  <span className="font-medium">Flux2 Dev <span className="text-gray-500 dark:text-gray-400 font-normal">(flux-2-dev)</span></span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">ModelsLab — Flux2 image-to-image</span>
                </div>
              </SelectItem>
            </SelectContent>
          </Select>
          {(provider === 'grok' || provider === 'z_image_turbo' || provider === 'flux2_dev') && (
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-1.5">
              Enter your {provider === 'grok' ? 'xAI' : 'ModelsLab'} API key in the field above
            </p>
          )}
        </div>
      </div>

      {/* Control Bar */}
      <ControlBar
        config={config}
        onConfigChange={updateConfig}
        onProcessAll={processAllPanels}
        onCancel={cancelProcessing}
        onClearAll={clearPanels}
        onDownloadAll={handleDownloadAll}
        onSaveProject={handleSaveProject}
        onLoadProject={handleLoadProject}
        isProcessing={isProcessing}
        panelCount={panels.length}
        successCount={successCount}
      />

      {/* Data Storage Section */}
      <FileLibrary
        files={fileLibrary}
        isLoading={isLoadingSplitterPanels}
        onFilesAdded={addFilesToLibrary}
        onRemoveFile={removeFileFromLibrary}
        onImportFile={importFileFromLibrary}
        onClearStorage={clearFileLibrary}
        onImportAll={importAllFromLibrary}
        onManifestLoaded={addPanelsFromManifest}
      />

      {/* Workspace / Processing Section */}
      <div className="space-y-4">
        <div ref={workspaceRef} className="flex items-center gap-2 pb-2 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-200">Workspace</h3>
          <span className="text-xs bg-gray-200 dark:bg-gray-700 text-gray-600 dark:text-gray-400 px-2 py-0.5 rounded-full">
            {panels.length} items
          </span>
        </div>

        {isLoadingPanels ? (
          <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
            <p className="text-lg animate-pulse">Restoring workspace...</p>
          </div>
        ) : panels.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
            <p className="text-lg">
              Upload files or load via manifest to begin
            </p>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-6">
              {panels.map((panel, index) => (
                <PanelCard
                  key={panel.id}
                  panel={panel}
                  index={index}
                  onRemove={removePanel}
                  onCancel={cancelPanel}
                  onRetry={retryPanel}
                  onRefine={refinePanel}
                  onInpaint={inpaintPanel}
                  onRemix={remixPanel}
                  onExtractBackground={extractBackground}
                  targetRatio={config.targetAspectRatio}
                />
              ))}
            </div>
            <div className="sticky bottom-2 flex justify-end">
              <Button
                onClick={() => workspaceRef.current?.scrollIntoView({ behavior: 'smooth' })}
                className="h-auto gap-1.5 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-sm font-medium px-4 py-2.5 rounded-full shadow-lg transition-colors"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 11l7-7 7 7M5 19l7-7 7 7" />
                </svg>
                Top
              </Button>
            </div>
          </>
        )}
      </div>


    </div>
  );
}
