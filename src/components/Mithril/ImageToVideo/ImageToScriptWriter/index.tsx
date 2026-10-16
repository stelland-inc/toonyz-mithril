"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Loader2,
  Sparkles,
  Download,
  ChevronDown,
  ChevronUp,
  Split,
  Upload,
  Trash2,
  ImageIcon,
  FileArchive,
  XCircle,
  RotateCcw,
} from "lucide-react";
import { useScriptWriter } from "./useScriptWriter";
import { StoryboardTable } from "./StoryboardTable";
import { GENRE_PRESETS, GENRE_PRESET_LABEL_KEYS } from "./constants";
import type { GenrePreset } from "./types";
import { getStyleEntry, ALL_STYLE_IDS } from "@/lib/ai/directing-style";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { updateProject } from "../../services/firestore/projects";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";

// Re-export types for external consumers
export type { Continuity, VoicePrompt, Scene, GenerationResult } from "./types";

export default function ImageToScriptWriter() {
  const PRESET_STORAGE_KEY = "mithril_i2v_genre_presets_v1";
  const mangaInputRef = useRef<HTMLInputElement>(null);
  const jsonImportRef = useRef<HTMLInputElement>(null);
  const [sourceTextFilename, setSourceTextFilename] = useState<string | null>(null);
  const [showPresetEditor, setShowPresetEditor] = useState(false);
  const [presetOptions, setPresetOptions] = useState<GenrePreset[]>(GENRE_PRESETS);

  // Directing style
  const { language, dictionary, t } = useLanguage();

  /** Built-in presets carry a translated label; a `custom-*` name is user data, so it renders raw. */
  const presetLabel = useCallback(
    (preset: GenrePreset) => {
      const keys = GENRE_PRESET_LABEL_KEYS[preset.id];
      return keys
        ? `${t(keys.name)} - ${t(keys.description)}`
        : `${preset.name} - ${preset.description}`;
    },
    [t]
  );
  const { currentProjectId, currentProject } = useProject();
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(currentProject?.styleId ?? undefined);
  useEffect(() => { setSelectedStyleId(currentProject?.styleId ?? undefined); }, [currentProject?.styleId]);

  const handlePresetSelect = useCallback((styleId: string) => {
    setSelectedStyleId(styleId);
    if (currentProjectId) void updateProject(currentProjectId, { styleId });
  }, [currentProjectId]);

  const handleClearPreset = useCallback(() => {
    setSelectedStyleId(undefined);
    if (currentProjectId) void updateProject(currentProjectId, { styleId: null });
  }, [currentProjectId]);

  const {
    state,
    stage1Pages,
    totalPanels,
    hasEndPrompts,
    hasResults,
    setGenre,
    setSourceText,
    setConditions,
    setGuides,
    setInstructions,
    toggleConditions,
    toggleGuides,
    uploadMangaFiles,
    clearMangaImages,
    generate,
    cancel,
    clear,
    splitStartEnd,
    updateClip,
    replaceReferenceImage,
    exportCSV,
    exportXLSX,
    exportJSON,
    importJSON,
  } = useScriptWriter();

  const { config, ui, processing, mangaImages, result } = state;

  useEffect(() => {
    try {
      const stored = localStorage.getItem(PRESET_STORAGE_KEY);
      if (!stored) return;
      const parsed = JSON.parse(stored) as GenrePreset[];
      if (!Array.isArray(parsed)) return;

      const byId = new Map(parsed.map((preset) => [preset.id, preset]));
      setPresetOptions(
        GENRE_PRESETS.map((preset) => ({
          ...preset,
          ...(byId.get(preset.id) || {}),
        }))
      );
    } catch {
      setPresetOptions(GENRE_PRESETS);
    }
  }, []);

  const persistPresets = (next: GenrePreset[]) => {
    setPresetOptions(next);
    localStorage.setItem(PRESET_STORAGE_KEY, JSON.stringify(next));
  };

  const handlePresetFieldChange = (
    presetId: string,
    field: keyof Pick<GenrePreset, "name" | "description" | "story" | "image" | "video" | "sound">,
    value: string
  ) => {
    const next = presetOptions.map((preset) =>
      preset.id === presetId ? { ...preset, [field]: value } : preset
    );
    persistPresets(next);
  };

  const handleGenreSelect = (genreId: string) => {
    setGenre(genreId);
    const selected = presetOptions.find((preset) => preset.id === genreId);
    if (!selected) return;

    setConditions({
      story: selected.story,
      image: selected.image,
      video: selected.video,
      sound: selected.sound,
    });
  };

  // Handle manga panel upload
  const handleMangaUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files) return;

    try {
      await uploadMangaFiles(files);
    } catch (error) {
      alert(error instanceof Error ? error.message : "Failed to upload files");
    }

    if (e.target) e.target.value = "";
  };

  // Read a .txt file into a string and call setter
  const handleFileInstruction = (
    e: React.ChangeEvent<HTMLInputElement>,
    setter: (value: string) => void
  ) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (event) => setter(event.target?.result as string ?? "");
    reader.readAsText(file);
    if (e.target) e.target.value = "";
  };

  // Handle generate
  const handleGenerate = async () => {
    try {
      await generate();
    } catch (error) {
      alert(error instanceof Error ? error.message : "Failed to generate storyboard");
    }
  };

  // Handle split
  const handleSplitStartEnd = async () => {
    try {
      await splitStartEnd();
    } catch (error) {
      alert(error instanceof Error ? error.message : "Failed to split frames");
    }
  };

  const handleJsonImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      await importJSON(file);
    } catch (error) {
      alert(error instanceof Error ? error.message : "Failed to import JSON");
    }
    e.target.value = "";
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-800 dark:text-gray-200">
          Image to Script Writer
        </h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm mt-1">
          Generate animation storyboard from manga panels
        </p>
      </div>

      {/* Panels Summary */}
      <div className="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm text-gray-600 dark:text-gray-400">
              {mangaImages.length > 0 ? "Imported Panels" : "Panels from Stage 1"}
            </p>
            <p className="text-2xl font-bold text-[#619CD1]">{totalPanels} panels</p>
          </div>
          <div>
            <p className="text-sm text-gray-600 dark:text-gray-400">
              {mangaImages.length > 0 ? "Source" : "Pages"}
            </p>
            <p className="text-2xl font-bold text-gray-700 dark:text-gray-300">
              {mangaImages.length > 0 ? "Direct Import" : stage1Pages.length}
            </p>
          </div>
        </div>
        {totalPanels === 0 && !config.sourceText && (
          <p className="text-sm text-amber-600 dark:text-amber-400 mt-2">
            Upload panels below or the source text first
          </p>
        )}
      </div>

      {/* Manga Panel Import */}
      <div className="border border-gray-200 dark:border-gray-700 rounded-lg p-4 bg-gray-50 dark:bg-gray-800/50">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <FileArchive className="w-5 h-5 text-blue-500" />
            <span className="font-medium text-gray-700 dark:text-gray-300">
              Import Manga Panels (Images, ZIP, JSON)
            </span>
          </div>
          {mangaImages.length > 0 && (
            <Button
              variant="ghost"
              onClick={clearMangaImages}
              className="h-auto p-0 text-xs text-red-500 hover:text-red-400 hover:bg-transparent gap-1"
            >
              <Trash2 className="w-3 h-3" />
              Clear All
            </Button>
          )}
        </div>

        <div className="flex items-center gap-4">
          <label className="flex-1 cursor-pointer">
            <div className="flex items-center justify-center gap-2 p-3 border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg hover:border-blue-500 dark:hover:border-blue-400 transition-colors">
              <Upload className="w-5 h-5 text-gray-400" />
              <span className="text-sm text-gray-500 dark:text-gray-400">
                Click to upload or drag & drop
              </span>
            </div>
            <input
              ref={mangaInputRef}
              type="file"
              multiple
              accept="image/*,.zip,.json"
              onChange={handleMangaUpload}
              className="hidden"
            />
          </label>
        </div>

        {mangaImages.length > 0 && (
          <div className="mt-3 flex items-center gap-2 text-sm">
            <ImageIcon className="w-4 h-4 text-green-500" />
            <span className="text-green-600 dark:text-green-400">
              {mangaImages.length} panels loaded
            </span>
            <span className="text-gray-400 text-xs">(overrides Stage 1 panels)</span>
          </div>
        )}

        {/* Preview of imported images */}
        {mangaImages.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2 max-h-32 overflow-auto">
            {mangaImages.slice(0, 10).map((base64, idx) => (
              <div key={idx} className="relative group">
                <img
                  src={`data:image/jpeg;base64,${base64}`}
                  alt={`Panel ${idx + 1}`}
                  className="h-16 w-auto rounded border border-gray-300 dark:border-gray-600 object-cover"
                />
                <span className="absolute bottom-0 left-0 right-0 bg-black/60 text-white text-[10px] text-center py-0.5">
                  {idx + 1}
                </span>
              </div>
            ))}
            {mangaImages.length > 10 && (
              <div className="h-16 w-16 flex items-center justify-center bg-gray-200 dark:bg-gray-700 rounded border border-gray-300 dark:border-gray-600">
                <span className="text-xs text-gray-500">+{mangaImages.length - 10}</span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Configuration */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Genre Selection */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            Genre Preset
          </label>
          <select
            value={config.genre}
            onChange={(e) => handleGenreSelect(e.target.value)}
            className="w-full p-2 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
          >
            {presetOptions.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {presetLabel(preset)}
              </option>
            ))}
          </select>
          <Button
            type="button"
            variant="ghost"
            onClick={() => setShowPresetEditor((prev) => !prev)}
            className="h-auto p-0 mt-2 text-xs text-cyan-500 hover:text-cyan-400 hover:bg-transparent"
          >
            {showPresetEditor ? "Hide Preset Editor" : "Edit Custom Presets"}
          </Button>
        </div>
      </div>

      {/* Directing Style */}
      <div className="border-t border-dashed border-gray-200 dark:border-gray-700 pt-3 space-y-2">
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
          Directing Style <span className="text-xs font-normal text-gray-400 dark:text-gray-500">(storyboard hint)</span>
        </label>
        <div className="flex flex-wrap gap-2">
          {ALL_STYLE_IDS.map((id) => {
            const entry = getStyleEntry(id);
            if (!entry) return null;
            const label = `${entry.preset.displayName} / ${phrase(dictionary, entry.card.titleKey, language) || entry.card.filmTitle}`;
            const isActive = selectedStyleId === id;
            return (
              <Button
                key={id}
                type="button"
                variant="ghost"
                onClick={() => handlePresetSelect(id)}
                className={`h-auto px-3 py-1.5 rounded-lg text-xs font-medium border transition-all ${
                  isActive
                    ? "bg-purple-100 dark:bg-purple-900/30 border-purple-400 text-purple-700 dark:text-purple-300 hover:bg-purple-100 dark:hover:bg-purple-900/30"
                    : "bg-gray-50 dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-400 hover:border-gray-400 hover:bg-gray-50 dark:hover:bg-gray-700"
                }`}
              >
                {label}{isActive && " ✓"}
              </Button>
            );
          })}
          {selectedStyleId && (
            <Button
              type="button"
              variant="ghost"
              onClick={handleClearPreset}
              className="h-auto px-3 py-1.5 rounded-lg text-xs text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 border border-dashed border-gray-300 dark:border-gray-600"
            >
              Clear
            </Button>
          )}
        </div>
      </div>

      {showPresetEditor && (
        <div className="border border-gray-200 dark:border-gray-700 rounded-lg p-4 bg-gray-50 dark:bg-gray-800/50 space-y-4">
          {presetOptions
            .filter((preset) => preset.id === "custom-1" || preset.id === "custom-2")
            .map((preset) => (
              <div key={preset.id} className="border border-gray-300 dark:border-gray-600 rounded-md p-3 space-y-2">
                <Input
                  value={preset.name}
                  onChange={(e) => handlePresetFieldChange(preset.id, "name", e.target.value)}
                  className="w-full h-auto p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
                  placeholder="Preset name"
                />
                <Textarea
                  value={preset.story}
                  onChange={(e) => handlePresetFieldChange(preset.id, "story", e.target.value)}
                  rows={2}
                  className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
                  placeholder="Story condition"
                />
                <Textarea
                  value={preset.image}
                  onChange={(e) => handlePresetFieldChange(preset.id, "image", e.target.value)}
                  rows={2}
                  className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
                  placeholder="Image condition"
                />
                <Textarea
                  value={preset.video}
                  onChange={(e) => handlePresetFieldChange(preset.id, "video", e.target.value)}
                  rows={2}
                  className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
                  placeholder="Video condition"
                />
                <Textarea
                  value={preset.sound}
                  onChange={(e) => handlePresetFieldChange(preset.id, "sound", e.target.value)}
                  rows={2}
                  className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
                  placeholder="Sound condition"
                />
              </div>
            ))}
        </div>
      )}

      {/* Source Text (Optional) */}
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
          Source Text (Optional)
        </label>
        <div className="flex items-center gap-3">
          <Button
            type="button"
            variant="outline"
            onClick={() => document.getElementById('source-text-file-input')?.click()}
            className="h-auto px-3 py-1.5 text-sm bg-white dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-600"
          >
            {t("i2v_source_text_upload")}
          </Button>
          <input
            id="source-text-file-input"
            type="file"
            accept=".txt"
            className="hidden"
            onChange={(e) => {
              const filename = e.target.files?.[0]?.name ?? null;
              handleFileInstruction(e, (v) => { setSourceText(v); setSourceTextFilename(filename); });
            }}
          />
          {sourceTextFilename && (
            <span className="text-xs text-green-500">✓ {sourceTextFilename}</span>
          )}
        </div>
      </div>

      {/* Instructions */}
      <div className="space-y-3">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            Custom Instructions (Story Flow)
          </label>
          <Textarea
            value={config.instructions.custom}
            onChange={(e) => setInstructions({ custom: e.target.value })}
            placeholder={t("i2v_custom_instructions_placeholder")}
            rows={3}
            className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              Background ID Spec (.txt)
            </label>
            <Input
              type="file"
              accept=".txt"
              onChange={(e) => handleFileInstruction(e, (v) => setInstructions({ background: v }))}
              className="h-auto block w-full !text-sm text-gray-500 dark:text-gray-400 file:mr-2 file:py-1 file:px-3 file:rounded file:border-0 file:text-xs file:bg-gray-100 dark:file:bg-gray-700 file:text-gray-700 dark:file:text-gray-300 hover:file:bg-gray-200 dark:hover:file:bg-gray-600"
            />
            {config.instructions.background && (
              <p className="text-xs text-cyan-500 mt-1">✓ Spec loaded ({config.instructions.background.length} chars)</p>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              Negative Prompt (.txt)
            </label>
            <Input
              type="file"
              accept=".txt"
              onChange={(e) => handleFileInstruction(e, (v) => setInstructions({ negative: v }))}
              className="h-auto block w-full !text-sm text-gray-500 dark:text-gray-400 file:mr-2 file:py-1 file:px-3 file:rounded file:border-0 file:text-xs file:bg-gray-100 dark:file:bg-gray-700 file:text-gray-700 dark:file:text-gray-300 hover:file:bg-gray-200 dark:hover:file:bg-gray-600"
            />
            {config.instructions.negative && (
              <p className="text-xs text-red-500 mt-1">✓ Spec loaded ({config.instructions.negative.length} chars)</p>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              Video Prompt Spec (.txt)
            </label>
            <Input
              type="file"
              accept=".txt"
              onChange={(e) => handleFileInstruction(e, (v) => setInstructions({ video: v }))}
              className="h-auto block w-full !text-sm text-gray-500 dark:text-gray-400 file:mr-2 file:py-1 file:px-3 file:rounded file:border-0 file:text-xs file:bg-gray-100 dark:file:bg-gray-700 file:text-gray-700 dark:file:text-gray-300 hover:file:bg-gray-200 dark:hover:file:bg-gray-600"
            />
            {config.instructions.video && (
              <p className="text-xs text-blue-500 mt-1">✓ Spec loaded ({config.instructions.video.length} chars)</p>
            )}
          </div>
        </div>
      </div>

      {/* Conditions (Collapsible) */}
      <div className="border border-gray-200 dark:border-gray-700 rounded-lg">
        <Button
          variant="ghost"
          onClick={toggleConditions}
          className="h-auto w-full p-4 justify-between text-left hover:bg-transparent"
        >
          <span className="font-medium text-gray-700 dark:text-gray-300">
            Generation Conditions (Advanced)
          </span>
          {ui.showConditions ? (
            <ChevronUp className="w-5 h-5 text-gray-500" />
          ) : (
            <ChevronDown className="w-5 h-5 text-gray-500" />
          )}
        </Button>

        {ui.showConditions && (
          <div className="p-4 pt-0 space-y-4">
            <ConditionTextarea
              label="Story Condition"
              value={config.conditions.story}
              onChange={(v) => setConditions({ story: v })}
            />
            <ConditionTextarea
              label="Image Condition"
              value={config.conditions.image}
              onChange={(v) => setConditions({ image: v })}
            />
            <ConditionTextarea
              label="Video Condition"
              value={config.conditions.video}
              onChange={(v) => setConditions({ video: v })}
            />
            <ConditionTextarea
              label="Sound Condition"
              value={config.conditions.sound}
              onChange={(v) => setConditions({ sound: v })}
            />
          </div>
        )}
      </div>

      {/* Guide Prompts (Collapsible) */}
      <div className="border border-gray-200 dark:border-gray-700 rounded-lg">
        <Button
          variant="ghost"
          onClick={toggleGuides}
          className="h-auto w-full p-4 justify-between text-left hover:bg-transparent"
        >
          <span className="font-medium text-gray-700 dark:text-gray-300">
            Style Guide Prompts (Optional)
          </span>
          {ui.showGuides ? (
            <ChevronUp className="w-5 h-5 text-gray-500" />
          ) : (
            <ChevronDown className="w-5 h-5 text-gray-500" />
          )}
        </Button>

        {ui.showGuides && (
          <div className="p-4 pt-0 space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-600 dark:text-gray-400 mb-1">
                Image Guide
              </label>
              <p className="text-xs text-gray-500 dark:text-gray-500 mb-2">
                Style guide to append to all image prompts (e.g., art style, color palette)
              </p>
              <Textarea
                value={config.guides.image}
                onChange={(e) => setGuides({ image: e.target.value })}
                placeholder="e.g., anime style, soft lighting, pastel colors..."
                rows={2}
                className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-600 dark:text-gray-400 mb-1">
                Video Guide
              </label>
              <p className="text-xs text-gray-500 dark:text-gray-500 mb-2">
                Style guide to append to all video prompts (e.g., camera movement style)
              </p>
              <Textarea
                value={config.guides.video}
                onChange={(e) => setGuides({ video: e.target.value })}
                placeholder="e.g., smooth camera movements, cinematic style..."
                rows={2}
                className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
              />
            </div>
          </div>
        )}
      </div>

      {/* Generate Button */}
      <div className="flex justify-end gap-4 flex-wrap">
        <Button
          onClick={handleGenerate}
          disabled={processing.isGenerating || (totalPanels === 0 && !config.sourceText)}
          className="h-auto px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg disabled:opacity-50 disabled:cursor-not-allowed gap-2"
        >
          {processing.isGenerating ? (
            <>
              <Loader2 className="w-5 h-5 animate-spin" />
              Generating Storyboard...
            </>
          ) : (
            <>
              <Sparkles className="w-5 h-5" />
              Generate Storyboard
            </>
          )}
        </Button>

        {processing.isGenerating && (
          <Button
            onClick={cancel}
            className="h-auto px-6 py-3 bg-red-600 hover:bg-red-700 text-white font-medium rounded-lg gap-2"
          >
            <XCircle className="w-5 h-5" />
            Cancel
          </Button>
        )}

        {hasResults && (
          <>
            <Button
              onClick={handleSplitStartEnd}
              disabled={processing.isSplitting || hasEndPrompts}
              className="h-auto px-6 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg disabled:opacity-50 disabled:cursor-not-allowed gap-2"
              title={hasEndPrompts ? "Already split" : "Split image prompts into start/end frames"}
            >
              {processing.isSplitting ? (
                <>
                  <Loader2 className="w-5 h-5 animate-spin" />
                  Splitting...
                </>
              ) : (
                <>
                  <Split className="w-5 h-5" />
                  Split Start/End
                </>
              )}
            </Button>

            <Button
              onClick={() => exportCSV(false)}
              className="h-auto px-6 py-3 bg-green-600 hover:bg-green-700 text-white font-medium rounded-lg gap-2"
            >
              <Download className="w-5 h-5" />
              Export CSV
            </Button>

            <Button
              onClick={() => exportXLSX(false)}
              className="h-auto px-6 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg gap-2"
            >
              <Download className="w-5 h-5" />
              Export XLSX
            </Button>

            <Button
              onClick={exportJSON}
              className="h-auto px-4 py-3 bg-emerald-600 hover:bg-emerald-700 text-white font-medium rounded-lg gap-2 text-sm"
            >
              <Download className="w-4 h-4" />
              Export JSON
            </Button>

            <Button
              onClick={() => jsonImportRef.current?.click()}
              className="h-auto px-4 py-3 bg-slate-600 hover:bg-slate-700 text-white font-medium rounded-lg gap-2 text-sm"
            >
              <Upload className="w-4 h-4" />
              Import JSON
            </Button>
            <input
              ref={jsonImportRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={handleJsonImport}
            />

            <Button
              onClick={() => exportCSV(true)}
              className="h-auto px-4 py-3 bg-gray-600 hover:bg-gray-700 text-white font-medium rounded-lg gap-2 text-sm"
            >
              <Download className="w-4 h-4" />
              CSV (Text Only)
            </Button>


            <Button
              onClick={clear}
              disabled={processing.isGenerating || processing.isSplitting}
              className="h-auto px-6 py-3 bg-red-600/80 hover:bg-red-700 text-white font-medium rounded-lg disabled:opacity-50 disabled:cursor-not-allowed gap-2"
            >
              <RotateCcw className="w-5 h-5" />
              Clear Script
            </Button>
          </>
        )}
      </div>

      {/* Results */}
      <StoryboardTable
        data={result?.scenes || []}
        voicePrompts={result?.voicePrompts || []}
        hasEndPrompt={hasEndPrompts}
        onUpdateClip={updateClip}
        onReplaceReferenceImage={replaceReferenceImage}
      />
    </div>
  );
}

// Helper component for condition textareas
function ConditionTextarea({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div>
      <label className="block text-sm font-medium text-gray-600 dark:text-gray-400 mb-1">
        {label}
      </label>
      <Textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={3}
        className="w-full p-2 !text-sm border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-800 dark:text-gray-200"
      />
    </div>
  );
}
