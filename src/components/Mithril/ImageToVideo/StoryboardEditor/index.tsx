"use client";

import React, { useRef, useCallback, useState, useEffect } from 'react';
import {
  ArrowLeft,
  Upload,
  Save,
  Download,
  Split,
  ArrowRight,
  Loader2,
  FileJson,
  FileSpreadsheet,
  Database,
} from 'lucide-react';
import { useStoryboardEditor } from './useStoryboardEditor';
import { useStoryboardEditorOrchestrator, StoryboardEditorJobUpdate } from './useStoryboardEditorOrchestrator';
import { useMithril } from '../../MithrilContext';
import { StoryboardTable } from './StoryboardTable';
import { GeneratorView } from './GeneratorView';
import type { AspectRatio } from './types';

export default function StoryboardEditor() {
  const jsonFileInputRef = useRef<HTMLInputElement>(null);
  const csvFileInputRef = useRef<HTMLInputElement>(null);

  const { customApiKey, currentProjectId: projectId } = useMithril();

  const {
    state,
    totalClips,
    hasEndPrompts,
    hasData,
    isLoadingData,
    isSaving,
    setView,
    setAspectRatio,
    updateClip,
    addAssets,
    updateAssetTags,
    deleteAsset,
    importJSONProject,
    importCSV,
    saveProject,
    downloadCSV,
    loadFromPreviousStage,
  } = useStoryboardEditor();

  // Track which frames have active background jobs (frameKey -> status)
  const [generatingFrames, setGeneratingFrames] = useState<Record<string, string>>({});

  // Handle job updates from the background worker via Firestore subscription
  const handleFrameUpdate = useCallback((update: StoryboardEditorJobUpdate) => {
    const frameKey = `${update.sceneIndex}-${update.clipIndex}-${update.frameType}`;
    const isTerminal = update.status === 'completed' || update.status === 'failed' || update.status === 'cancelled';

    if (isTerminal) {
      // Remove from generating frames
      setGeneratingFrames(prev => {
        const next = { ...prev };
        delete next[frameKey];
        return next;
      });

      // On completion, update the clip with the generated image
      if (update.status === 'completed' && update.imageUrl) {
        const scene = state.storyboardData[update.sceneIndex];
        if (!scene) return;
        const clip = scene.clips[update.clipIndex];
        if (!clip) return;

        const updatedClip = { ...clip };
        if (update.frameType === 'end') {
          updatedClip.generatedImageEnd = update.imageUrl;
        } else {
          updatedClip.generatedImage = update.imageUrl;
        }
        updateClip(update.sceneIndex, update.clipIndex, updatedClip);
      }
    } else {
      // Non-terminal: track as actively generating
      setGeneratingFrames(prev => ({ ...prev, [frameKey]: update.status }));
    }
  }, [state.storyboardData, updateClip]);

  const { submitGenerateJob, submitRemixJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useStoryboardEditorOrchestrator({
    projectId: projectId || null,
    customApiKey,
    onFrameUpdate: handleFrameUpdate,
    enabled: !!projectId,
  });

  // Apply pending completed updates once storyboard data is loaded
  useEffect(() => {
    if (isLoadingData || pendingCompletedUpdates.length === 0 || !hasData) return;

    pendingCompletedUpdates.forEach((update) => {
      handleFrameUpdate(update);
    });
    clearPendingUpdates();
  }, [isLoadingData, hasData, pendingCompletedUpdates, handleFrameUpdate, clearPendingUpdates]);

  const { storyboardData, voicePrompts, assets, aspectRatio, ui } = state;

  // Handle JSON import
  const handleJSONImport = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      importJSONProject(file);
    } catch (error) {
      alert(
        error instanceof Error ? error.message : 'Failed to import project'
      );
    }
    if (e.target) e.target.value = '';
  };

  // Handle CSV import
  const handleCSVImport = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      importCSV(file);
    } catch (error) {
      alert(error instanceof Error ? error.message : 'Failed to import CSV');
    }
    if (e.target) e.target.value = '';
  };

  // Show loading indicator while data is being loaded
  if (isLoadingData) {
    return (
      <div className="flex flex-col items-center justify-center space-y-4 py-16">
        <Loader2 className="w-12 h-12 text-[#619CD1] animate-spin" />
        <p className="text-sm text-gray-500 dark:text-gray-400">Loading storyboard data...</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-800 dark:text-gray-200">
          Storyboard Editor
        </h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm mt-1">
          Edit and manage your storyboard with visual frame generation
        </p>
      </div>

      {/* Controls Bar */}
      <div className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          {/* Stats */}
          <div className="flex items-center gap-6">
            <div>
              <p className="text-sm text-gray-600 dark:text-gray-400">Total Clips</p>
              <p className="text-2xl font-bold text-[#619CD1]">{totalClips}</p>
            </div>
            {isSaving && (
              <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Saving...</span>
              </div>
            )}
          </div>

          {/* Action Buttons */}
          <div className="flex flex-wrap items-center gap-3">
            {/* View Toggle */}
            {ui.view === 'generator' ? (
              <button
                onClick={() => setView('table')}
                className="px-4 py-2 bg-gray-200 hover:bg-gray-300 dark:bg-gray-600 dark:hover:bg-gray-500 text-gray-800 dark:text-white font-medium rounded-lg flex items-center gap-2"
              >
                <ArrowLeft className="w-4 h-4" />
                Table View
              </button>
            ) : hasData ? (
              <button
                onClick={() => setView('generator')}
                className="px-4 py-2 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg flex items-center gap-2"
              >
                Generator View
                <ArrowRight className="w-4 h-4" />
              </button>
            ) : null}

            {/* Aspect Ratio */}
            <div className="flex items-center gap-2">
              <label className="text-sm text-gray-600 dark:text-gray-400">Aspect:</label>
              <select
                value={aspectRatio}
                onChange={(e) => setAspectRatio(e.target.value as AspectRatio)}
                className="px-2 py-1 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200 text-sm"
              >
                <option value="16:9">16:9</option>
                <option value="9:16">9:16</option>
                <option value="1:1">1:1</option>
              </select>
            </div>

            <button
              onClick={() => {
                if (window.confirm("This will overwrite your current storyboard with the latest script data. All generated visuals will be lost. Continue?")) {
                  loadFromPreviousStage();
                }
              }}
              className="px-4 py-2 bg-orange-600 hover:bg-orange-700 text-white font-medium rounded-lg flex items-center gap-2"
            >
              <Database className="w-4 h-4" />
              Reload Script
            </button>

            {/* Import/Export */}
            <button
              onClick={() => jsonFileInputRef.current?.click()}
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-medium rounded-lg flex items-center gap-2"
            >
              <FileJson className="w-4 h-4" />
              Load JSON
            </button>
            <input
              type="file"
              ref={jsonFileInputRef}
              onChange={handleJSONImport}
              accept=".json"
              className="hidden"
            />

            <button
              onClick={() => csvFileInputRef.current?.click()}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white font-medium rounded-lg flex items-center gap-2"
            >
              <FileSpreadsheet className="w-4 h-4" />
              Import CSV
            </button>
            <input
              type="file"
              ref={csvFileInputRef}
              onChange={handleCSVImport}
              accept=".csv"
              className="hidden"
            />

            <button
              onClick={saveProject}
              disabled={!hasData}
              className="px-4 py-2 bg-green-600 hover:bg-green-700 text-white font-medium rounded-lg disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
            >
              <Save className="w-4 h-4" />
              Save
            </button>

            {ui.view === 'table' && (
              <button
                onClick={downloadCSV}
                disabled={!hasData}
                className="px-4 py-2 bg-gray-600 hover:bg-gray-700 text-white font-medium rounded-lg disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
              >
                <Download className="w-4 h-4" />
                Export CSV
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Main Content */}
      {ui.view === 'table' ? (
        <StoryboardTable
          data={storyboardData}
          voicePrompts={voicePrompts}
          hasEndPrompt={hasEndPrompts}
        />
      ) : (
        <div className="min-h-[600px]">
          <GeneratorView
            scenes={storyboardData}
            assets={assets}
            aspectRatio={aspectRatio}
            projectId={projectId || ''}
            generatingFrames={generatingFrames}
            onUpdateClip={updateClip}
            onAddAssets={addAssets}
            onUpdateAssetTags={updateAssetTags}
            onDeleteAsset={deleteAsset}
            onSubmitGenerate={submitGenerateJob}
            onSubmitRemix={submitRemixJob}
          />
        </div>
      )}
    </div>
  );
}
