"use client";

import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import * as XLSX from "xlsx";
import { useMithril } from "../../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { Dictionary, Language } from "@/components/Types";
import { useToast } from "@/hooks/use-toast";
import {
  Download,
  Settings,
  ChevronDown,
  ChevronUp,
  Sparkles,
  Trash2,
  FileJson,
  FileSpreadsheet,
  SplitSquareHorizontal,
  Upload,
  Hash,
  Ban,
  Video,
  BookOpen,
  CheckCircle,
  Image,
  Search,
  Link2,
} from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/shadcnUI/DropdownMenu";
import StoryboardTable from "../../StoryboardGenerator/components/StoryboardTable";
import DriveSettings from "../../StoryboardGenerator/components/DriveSettings";
import { useEvalScores } from "../../shared/useEvalScores";
import { EvalBadge } from "../../shared/EvalBadge";
import {
  getChapter,
  getEpisodeOverrides,
  getIdConverter,
  getMasterCharacters,
  resolveForModel,
} from "../../services/firestore";
import { getCharacters } from "../../services/firestore/characterSheet";
import { resolveStyle, ALL_STYLE_IDS } from "@/lib/ai/directing-style";
import { useProject } from "@/contexts/ProjectContext";
import { getClipCountLimits, getClipCountOptions, resolveClipCount } from "../../config/clipCount";
import { STORYBOARD_CONDITIONS, STORYBOARD_INSTRUCTIONS, STORYBOARD_IMAGE_GUIDE } from "../../config/storyboardDefaults";
import { useDirectingStyle } from "../../hooks/useDirectingStyle";
import type { Scene, Continuity } from "../../StoryboardGenerator/types";
import type { AdaptedScene } from "../../services/firestore/types";
import { joinActionScript } from "../../services/firestore/types";

/** Convert natural-language duration (e.g. "5 min", "약 3분", "90 sec") to "MM:SS". Returns undefined if unparseable. */
function parseDurationToMMSS(duration: string): string | undefined {
  if (!duration) return undefined;
  const lower = duration.toLowerCase().replace(/[,\s]+/g, " ").trim();

  // Already MM:SS
  if (/^\d{1,2}:\d{2}$/.test(lower)) return lower.padStart(5, "0");

  let totalSeconds = 0;
  const minMatch = lower.match(/(\d+(?:\.\d+)?)\s*(?:min|분|m(?:inute)?s?)/);
  const secMatch = lower.match(/(\d+(?:\.\d+)?)\s*(?:sec|초|s(?:econd)?s?)/);

  if (minMatch) totalSeconds += Math.round(parseFloat(minMatch[1]) * 60);
  if (secMatch) totalSeconds += Math.round(parseFloat(secMatch[1]));

  if (totalSeconds === 0) return undefined;

  const mm = String(Math.floor(totalSeconds / 60)).padStart(2, "0");
  const ss = String(totalSeconds % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

// Clip count dropdown limits moved to config/clipCount.ts (#594) — the Story
// Adaptation stage renders the same control over the same persisted value.

/**
 * Parse CSV text into a 2D array, handling quoted fields properly
 */
function parseCSV(text: string): string[][] {
  const result: string[][] = [];
  let row: string[] = [];
  let current = "";
  let inQuotes = false;

  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    const nextChar = text[i + 1];

    if (char === '"') {
      if (inQuotes && nextChar === '"') {
        current += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (char === "," && !inQuotes) {
      row.push(current);
      current = "";
    } else if ((char === "\r" || char === "\n") && !inQuotes) {
      if (current !== "" || row.length > 0) {
        row.push(current);
        result.push(row);
        row = [];
        current = "";
      }
      if (char === "\r" && nextChar === "\n") i++;
    } else {
      current += char;
    }
  }
  if (current !== "" || row.length > 0) {
    row.push(current);
    result.push(row);
  }
  return result;
}

interface LoaderProps {
  dictionary: Dictionary;
  language: Language;
}

const Loader: React.FC<LoaderProps> = ({ dictionary, language }) => (
  <div className="flex flex-col items-center justify-center space-y-4 py-8">
    <div className="animate-spin rounded-full h-12 w-12 border-t-4 border-b-4 border-[#619CD1]"></div>
    <p className="text-sm text-gray-500 dark:text-gray-400">
      {phrase(dictionary, "storyboard_ai_generating", language)}
    </p>
  </div>
);

export default function WebnovelStoryboardGenerator() {
  const {
    getStageResult,
    storyboardGenerator,
    startStoryboardGeneration,
    cancelStoryboardGeneration,
    splitStartEndFrames,
    importStoryboard,
    clearStoryboardGeneration,
    setActiveStoryboardPartIndex,
    getGeneratedPartIndices,
    isStageSkipped,
    storyAdaptation,
    saveStoryAdaptationResult,
    setCurrentStage,
    pendingDataset,
    pendingDatasets,
    approveDataset,
    rejectDataset,
    lastStoryboardJobId,
    projectType,
    pipelineSettings,
    setPipelineSettings,
  } = useMithril();
  const { isGenerating, error, scenes, voicePrompts, characterIdSummary, genre, activePartIndex } = storyboardGenerator;
  const { schemaScore } = useEvalScores(lastStoryboardJobId);
  const { toast } = useToast();
  const { language, dictionary } = useLanguage();
  const { currentProjectId, currentProject } = useProject();

  // Directing style lives at the project root and is also settable from Story
  // Adaptation (#594) — read it straight from the shared hook so the two stages
  // can never drift apart.
  const { styleId: selectedStyleId, setStyleId, styleLabel } = useDirectingStyle();

  const [datasetPreviewOpen, setDatasetPreviewOpen] = useState(false);
  const [datasetPreviewTab, setDatasetPreviewTab] = useState<"d1" | "d2">("d1");
  const [datasetApproving, setDatasetApproving] = useState(false);
  const [selectedPendingDatasetPartIndex, setSelectedPendingDatasetPartIndex] = useState<number | null>(null);

  const selectedPendingDatasetPartIndexRef = useRef(selectedPendingDatasetPartIndex);
  selectedPendingDatasetPartIndexRef.current = selectedPendingDatasetPartIndex;

  useEffect(() => {
    if (pendingDatasets.length === 0) {
      setSelectedPendingDatasetPartIndex(null);
      return;
    }

    const current = selectedPendingDatasetPartIndexRef.current;
    const hasDatasetForActivePart = pendingDatasets.some(dataset => dataset.partIndex === activePartIndex);
    const currentSelectionStillValid = pendingDatasets.some(dataset => dataset.partIndex === current);

    if (hasDatasetForActivePart) {
      setSelectedPendingDatasetPartIndex(activePartIndex ?? null);
    } else if (!currentSelectionStillValid) {
      setSelectedPendingDatasetPartIndex(pendingDatasets[0].partIndex);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingDatasets, activePartIndex]);

  const activePendingDataset = pendingDatasets.find(
    dataset => dataset.partIndex === selectedPendingDatasetPartIndex
  ) ?? pendingDataset;

  // File input refs for imports
  const fileInputRef = useRef<HTMLInputElement>(null);
  const csvFileInputRef = useRef<HTMLInputElement>(null);
  const adaptationFileInputRef = useRef<HTMLInputElement>(null);

  // Image Prompt QA Package
  const [imagePromptQA, setImagePromptQA] = useState(STORYBOARD_INSTRUCTIONS.imagePromptQA);

  // Find & Replace
  const [findText, setFindText] = useState("");
  const [replaceText, setReplaceText] = useState("");

  // State from Stage 2 (StorySplitter)
  const [splitParts, setSplitParts] = useState<string[]>([]);
  const [selectedSourcePartIndex, setSelectedSourcePartIndex] = useState<number>(0);
  const selectedStoryAdaptation = storyAdaptation.parts[selectedSourcePartIndex] ?? null;

  // Conditions state — frozen defaults (#728), no longer user-editable
  const [storyCondition, setStoryCondition] = useState(STORYBOARD_CONDITIONS.story);
  const [imageCondition, setImageCondition] = useState(STORYBOARD_CONDITIONS.image);
  const [videoCondition, setVideoCondition] = useState(STORYBOARD_CONDITIONS.video);
  const [soundCondition, setSoundCondition] = useState(STORYBOARD_CONDITIONS.sound);
  const [imageGuide, setImageGuide] = useState(STORYBOARD_IMAGE_GUIDE);

  // NSFW-specific configuration state
  const clipCountLimits = useMemo(() => getClipCountLimits(projectType), [projectType]);
  const clipCountOptions = useMemo(
    () => getClipCountOptions(clipCountLimits.max),
    [clipCountLimits.max]
  );
  // Shared with Story Adaptation's 총 컷 갯수 via PipelineSettings (#594).
  const clipCountValue = resolveClipCount(pipelineSettings?.totalCutCount, projectType);
  const clipCount = String(clipCountValue);
  const handleClipCountChange = useCallback(
    (next: string) => {
      const parsed = parseInt(next, 10);
      if (Number.isNaN(parsed)) return;
      void setPipelineSettings({ totalCutCount: parsed });
    },
    [setPipelineSettings]
  );
  const [customInstruction, setCustomInstruction] = useState("");
  const backgroundInstruction = STORYBOARD_INSTRUCTIONS.background;
  const negativeInstruction = STORYBOARD_INSTRUCTIONS.negative;
  const videoInstruction = STORYBOARD_INSTRUCTIONS.video;
  const imageInstruction = STORYBOARD_INSTRUCTIONS.image;
  const [skipRag, setSkipRag] = useState(false);

  // UI state
  const [showDriveSettings, setShowDriveSettings] = useState(false);
  const [advancedSettingsOpen, setAdvancedSettingsOpen] = useState(false);

  // Load split parts from context on mount
  useEffect(() => {
    const loadParts = async () => {
      if (isStageSkipped(2)) {
        if (!currentProjectId) return;
        try {
          const chapter = await getChapter(currentProjectId);
          if (chapter?.content) {
            setSplitParts([chapter.content]);
          }
        } catch (err) {
          console.error("Failed to load chapter from Firestore:", err);
        }
      } else {
        const contextResult = getStageResult(2) as { parts: Array<{ text: string } | string> } | undefined;
        if (contextResult?.parts && Array.isArray(contextResult.parts)) {
          const texts = contextResult.parts.map((part) =>
            typeof part === "string" ? part : part.text
          );
          setSplitParts(texts);
        }
      }
    };
    loadParts();
  }, [getStageResult, isStageSkipped, currentProjectId]);

  const handleImportAdaptation = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async (ev) => {
      try {
        const raw = JSON.parse(ev.target?.result as string);
        const adaptedScenes: AdaptedScene[] = Array.isArray(raw.adaptedScenes) ? raw.adaptedScenes : [];
        if (adaptedScenes.length === 0) {
          toast({ variant: "destructive", title: "Invalid file", description: "No adaptedScenes found in the imported JSON." });
          return;
        }
        await saveStoryAdaptationResult({
          partIndex: selectedSourcePartIndex,
          adaptedScenes,
          genre: raw.genre ?? "",
          adaptationNotes: raw.adaptationNotes ?? "",
          estimatedTotalDuration: raw.estimatedTotalDuration ?? "",
          characterSummary: Array.isArray(raw.characterSummary) ? raw.characterSummary : [],
        });
        toast({ variant: "success", title: "Story Adaptation imported", description: `${adaptedScenes.length} scenes loaded for Part ${selectedSourcePartIndex + 1}.` });
      } catch {
        toast({ variant: "destructive", title: "Import failed", description: "Could not parse the JSON file." });
      }
    };
    reader.readAsText(file);
    e.target.value = "";
  }, [selectedSourcePartIndex, saveStoryAdaptationResult, toast]);

  const handleGenerate = useCallback(async () => {
    if (splitParts.length === 0) {
      toast({
        variant: "destructive",
        title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
        description: phrase(dictionary, "storyboard_toast_no_parts", language),
      });
      return;
    }

    const sourceText = splitParts[selectedSourcePartIndex];
    if (!sourceText) {
      toast({
        variant: "destructive",
        title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
        description: phrase(dictionary, "storyboard_toast_empty_part", language),
      });
      return;
    }

    // Reuse canonical location entities from ID Converter so the backend can
    // keep the same physical place under a stable background ID.
    let detectedLocations: Array<{ id: string; name: string; description: string }> | undefined;
    if (currentProjectId) {
      try {
        const idConverterDoc = await getIdConverter(currentProjectId);
        if (idConverterDoc?.glossary) {
          detectedLocations = idConverterDoc.glossary
            .filter((entity) => entity.type === "LOCATION")
            .flatMap((entity) =>
              entity.variants.map((variant) => ({
                id: variant.id,
                name: entity.name,
                description: variant.description,
              }))
            );
        }
      } catch {
        // Non-fatal: continue without location data if ID Converter data is unavailable.
      }
    }

    // Detect V2: any scene has a non-empty clips array
    const isV2 = selectedStoryAdaptation?.adaptedScenes?.some((scene) => scene.clips && scene.clips.length > 0) ?? false;

    let characterAppearances: Record<string, string> | undefined;
    if (currentProjectId) {
      try {
        const characters = await getCharacters(currentProjectId);
        if (characters.length > 0) {
          characterAppearances = Object.fromEntries(
            characters
              .filter((c) => c.id && c.appearance)
              .map((c) => [c.id, c.appearance])
          );
        }
      } catch {
        // non-fatal: continue without character appearance data
      }
    }

    if (currentProjectId && currentProject?.seriesId) {
      try {
        const [masters, overrides] = await Promise.all([
          getMasterCharacters(currentProject.seriesId),
          getEpisodeOverrides(currentProject.seriesId, currentProjectId),
        ]);
        const overridesByCharacterId = new Map(overrides.map((override) => [override.characterId, override]));
        const masterAppearances = Object.fromEntries(
          masters.map((master) => [
            master.id,
            resolveForModel(master, overridesByCharacterId.get(master.id), [], 'image').prompt,
          ])
        );
        characterAppearances = {
          ...characterAppearances,
          ...masterAppearances,
        };
      } catch (error) {
        console.warn("Failed to load character master prompts for storyboard generation:", error);
      }
    }

    // Resolve directing-style hint from project-root styleId (non-fatal, additive only)
    let styleHint: string | undefined;
    if (selectedStyleId) {
      const resolved = resolveStyle(selectedStyleId, { projectFormat: "landscape" });
      if (resolved.storyboardHint) styleHint = resolved.storyboardHint;
    }

    await startStoryboardGeneration({
      sourceText,
      storyCondition,
      imageCondition,
      videoCondition,
      soundCondition,
      imageGuide,
      customInstruction,
      backgroundInstruction,
      negativeInstruction,
      videoInstruction,
      imageInstruction,
      clipCount,
      imagePromptQA,
      selectedTrailerScript: "",
      isTrailerMode: false,
      detectedLocations,
      adaptedScenes: selectedStoryAdaptation?.adaptedScenes ?? undefined,
      // Genre from Stage 4a adaptation — selects the production template on the backend
      genre: selectedStoryAdaptation?.genre ?? undefined,
      targetTime: selectedStoryAdaptation?.estimatedTotalDuration
        ? parseDurationToMMSS(selectedStoryAdaptation.estimatedTotalDuration)
        : undefined,
      skipRag,
      // Signal V2 clip-level processing when clip specs are present
      adaptationVersion: isV2 ? 'v2' : undefined,
      characterAppearances,
      styleHint,
    }, selectedSourcePartIndex);

    if (!storyboardGenerator.error && storyboardGenerator.scenes.length > 0) {
      toast({
        variant: "success",
        title: phrase(dictionary, "storyboard_toast_generated", language),
        description: `${storyboardGenerator.scenes.length} ${phrase(dictionary, "storyboard_toast_created_scenes", language)}`,
      });
    }
  }, [
    splitParts,
    selectedSourcePartIndex,
    storyCondition,
    imageCondition,
    videoCondition,
    soundCondition,
    imageGuide,
    customInstruction,
    backgroundInstruction,
    negativeInstruction,
    videoInstruction,
    imageInstruction,
    clipCount,
    imagePromptQA,
    selectedStoryAdaptation,
    currentProjectId,
    selectedStyleId,
    startStoryboardGeneration,
    storyboardGenerator,
    toast,
    dictionary,
    language,
    skipRag,
  ]);

  const handleDownloadCSV = useCallback(() => {
    if (scenes.length === 0) return;

    const headers = [
      "Scene",
      "Clip",
      "Length",
      "Accumulated Time",
      "Background ID",
      "Background",
      "Bg ID (A)",
      "Bg ID (B)",
      "Bg ID (C)",
      "Bg ID (D)",
      "Story",
      "Attention Device",
      "Attention Action",
      "Attention Expression",
      "Attention Mood",
      "Image Prompt A",
      "Image Prompt B",
      "Image Prompt C",
      "Image Prompt D",
      "Video Prompt A",
      "Video Prompt B",
      "Video Prompt C",
      "Video Prompt D",
      "Video Prompt",
      "Sora Video Prompt",
      "Veo Video Prompt",
      "Dialogue (Ko)",
      "Dialogue (En)",
      "Narration (Ko)",
      "Narration (En)",
      "SFX (Ko)",
      "SFX (En)",
      "BGM (Ko)",
      "BGM (En)",
    ];

    const q = (s: string) => `"${(s || "").replace(/"/g, '""')}"`;

    const clipRows = scenes.flatMap((scene, sceneIndex) =>
      scene.clips.map((clip, clipIndex) => {
        const row = [
          q(`Scene ${sceneIndex + 1}: ${scene.sceneTitle}`),
          `${sceneIndex + 1}-${clipIndex + 1}`,
          clip.length,
          clip.accumulatedTime,
          clip.backgroundId,
          q(clip.backgroundPrompt),
          q(clip.backgroundIdA || ""),
          q(clip.backgroundIdB || ""),
          q(clip.backgroundIdC || ""),
          q(clip.backgroundIdD || ""),
          q(clip.story),
          q(clip.attentionDevice || ""),
          q(clip.attentionAction || ""),
          q(clip.attentionExpression || ""),
          q(clip.attentionMood || ""),
          q(clip.imagePromptA || ""),
          q(clip.imagePromptB || ""),
          q(clip.imagePromptC || ""),
          q(clip.imagePromptD || ""),
          q(clip.videoPromptA || ""),
          q(clip.videoPromptB || ""),
          q(clip.videoPromptC || ""),
          q(clip.videoPromptD || ""),
          q(clip.videoPrompt),
          q(clip.soraVideoPrompt),
          q(clip.veoVideoPrompt),
          q(clip.dialogue),
          q(clip.dialogueEn),
          q(clip.narration || ""),
          q(clip.narrationEn || ""),
          q(clip.sfx),
          q(clip.sfxEn),
          q(clip.bgm),
          q(clip.bgmEn),
        ];
        return row.join(",");
      })
    );

    const extraRows: string[] = [];
    if ((characterIdSummary && characterIdSummary.length > 0) || genre) {
      extraRows.push("");
      if (characterIdSummary && characterIdSummary.length > 0) {
        extraRows.push("Character ID,Description");
        for (const char of characterIdSummary) {
          extraRows.push(`${q(char.characterId)},${q(char.description)}`);
        }
      }
      if (genre) {
        extraRows.push("");
        extraRows.push(`Genre,${q(genre)}`);
      }
    }

    const csvContent = [headers.join(","), ...clipRows, ...extraRows].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `storyboard_nsfw_part${activePartIndex + 1}.csv`;
    link.click();
  }, [scenes, activePartIndex, characterIdSummary, genre]);

  const handleDownloadXLSX = useCallback(() => {
    if (scenes.length === 0) return;

    const headers = [
      "Scene",
      "Clip",
      "Length",
      "Accumulated Time",
      "Background ID",
      "Background",
      "Bg ID (A)",
      "Bg ID (B)",
      "Bg ID (C)",
      "Bg ID (D)",
      "Story",
      "Attention Device",
      "Attention Action",
      "Attention Expression",
      "Attention Mood",
      "Image Prompt A",
      "Image Prompt B",
      "Image Prompt C",
      "Image Prompt D",
      "Video Prompt A",
      "Video Prompt B",
      "Video Prompt C",
      "Video Prompt D",
      "Video Prompt",
      "Sora Video Prompt",
      "Veo Video Prompt",
      "Dialogue (Ko)",
      "Dialogue (En)",
      "Narration (Ko)",
      "Narration (En)",
      "SFX (Ko)",
      "SFX (En)",
      "BGM (Ko)",
      "BGM (En)",
    ];

    const clipRows = scenes.flatMap((scene, sceneIndex) =>
      scene.clips.map((clip, clipIndex) => [
        `Scene ${sceneIndex + 1}: ${scene.sceneTitle}`,
        `${sceneIndex + 1}-${clipIndex + 1}`,
        clip.length,
        clip.accumulatedTime,
        clip.backgroundId,
        clip.backgroundPrompt,
        clip.backgroundIdA || "",
        clip.backgroundIdB || "",
        clip.backgroundIdC || "",
        clip.backgroundIdD || "",
        clip.story,
        clip.attentionDevice || "",
        clip.attentionAction || "",
        clip.attentionExpression || "",
        clip.attentionMood || "",
        clip.imagePromptA || "",
        clip.imagePromptB || "",
        clip.imagePromptC || "",
        clip.imagePromptD || "",
        clip.videoPromptA || "",
        clip.videoPromptB || "",
        clip.videoPromptC || "",
        clip.videoPromptD || "",
        clip.videoPrompt,
        clip.soraVideoPrompt,
        clip.veoVideoPrompt,
        clip.dialogue,
        clip.dialogueEn,
        clip.narration || "",
        clip.narrationEn || "",
        clip.sfx,
        clip.sfxEn,
        clip.bgm,
        clip.bgmEn,
      ])
    );

    const wsData: (string | number)[][] = [headers, ...clipRows];

    if ((characterIdSummary && characterIdSummary.length > 0) || genre) {
      wsData.push([]);
      if (characterIdSummary && characterIdSummary.length > 0) {
        wsData.push(["Character ID", "Description"]);
        for (const char of characterIdSummary) {
          wsData.push([char.characterId, char.description]);
        }
      }
      if (genre) {
        wsData.push([]);
        wsData.push(["Genre", genre]);
      }
    }

    const ws = XLSX.utils.aoa_to_sheet(wsData);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "Storyboard");
    XLSX.writeFile(wb, `storyboard_nsfw_part${activePartIndex + 1}.xlsx`);
  }, [scenes, activePartIndex, characterIdSummary, genre]);

  const handleDownloadJSON = useCallback(() => {
    if (scenes.length === 0) return;

    const exportData = {
      scenes,
      voicePrompts,
      characterIdSummary,
      genre,
      metadata: {
        exportedAt: new Date().toISOString(),
        partIndex: activePartIndex + 1,
        totalScenes: scenes.length,
        totalClips: scenes.reduce((acc, s) => acc + s.clips.length, 0),
      },
      conditions: {
        storyCondition,
        imageCondition,
        videoCondition,
        soundCondition,
        imageGuide,
      },
      trailerData: {
        imagePromptQA: imagePromptQA || "",
      },
    };

    const jsonContent = JSON.stringify(exportData, null, 2);
    const blob = new Blob([jsonContent], { type: "application/json;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `storyboard_nsfw_part${activePartIndex + 1}.json`;
    link.click();

    toast({
      variant: "success",
      title: phrase(dictionary, "storyboard_toast_json_downloaded", language),
      description: `${scenes.length} ${phrase(dictionary, "storyboard_scenes", language)}, ${scenes.reduce((acc, s) => acc + s.clips.length, 0)} ${phrase(dictionary, "storyboard_clips", language)}`,
    });
  }, [
    scenes,
    voicePrompts,
    activePartIndex,
    storyCondition,
    imageCondition,
    videoCondition,
    soundCondition,
    imageGuide,
    imagePromptQA,
    characterIdSummary,
    genre,
    toast,
    dictionary,
    language,
  ]);

  const handleImportJSON = useCallback((event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = async (e) => {
      try {
        const content = e.target?.result as string;
        const data = JSON.parse(content);

        if (!data.scenes || !Array.isArray(data.scenes) || data.scenes.length === 0) {
          toast({
            variant: "destructive",
            title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
            description: phrase(dictionary, "storyboard_import_invalid", language),
          });
          return;
        }

        await importStoryboard(data.scenes, data.voicePrompts || [], data.characterIdSummary || [], data.genre, activePartIndex);

        if (data.conditions) {
          if (data.conditions.storyCondition) setStoryCondition(data.conditions.storyCondition);
          if (data.conditions.imageCondition) setImageCondition(data.conditions.imageCondition);
          if (data.conditions.videoCondition) setVideoCondition(data.conditions.videoCondition);
          if (data.conditions.soundCondition) setSoundCondition(data.conditions.soundCondition);
          if (data.conditions.imageGuide) setImageGuide(data.conditions.imageGuide);
        }

        if (data.trailerData) {
          if (data.trailerData.imagePromptQA) setImagePromptQA(data.trailerData.imagePromptQA);
        }

        toast({
          variant: "success",
          title: phrase(dictionary, "storyboard_import_success", language),
          description: `${data.scenes.length} ${phrase(dictionary, "storyboard_scenes", language)}, ${data.scenes.reduce((acc: number, s: { clips: unknown[] }) => acc + s.clips.length, 0)} ${phrase(dictionary, "storyboard_clips", language)}`,
        });
      } catch {
        toast({
          variant: "destructive",
          title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
          description: phrase(dictionary, "storyboard_import_failed", language),
        });
      }
    };

    reader.readAsText(file);
    event.target.value = "";
  }, [importStoryboard, toast, dictionary, language, activePartIndex]);

  const handleCSVImport = useCallback((event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = async (e) => {
      try {
        const text = e.target?.result as string;
        if (!text) return;

        const rows = parseCSV(text);
        if (rows.length < 2) {
          toast({
            variant: "destructive",
            title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
            description: phrase(dictionary, "storyboard_csv_import_invalid", language),
          });
          return;
        }

        const header = rows[0].map((h) => h.trim());
        const findIdx = (names: string[]) => {
          let found = header.findIndex((h) => names.some((n) => h === n));
          if (found !== -1) return found;
          return header.findIndex((h) =>
            names.some((n) => h.toLowerCase().includes(n.toLowerCase()))
          );
        };

        const idx = {
          scene: findIdx(["Scene", "씬", "시나리오"]),
          clip: findIdx(["Clip", "클립", "번호"]),
          length: findIdx(["Length", "길이", "시간"]),
          accTime: findIdx(["Accumulated", "누적"]),
          bgId: findIdx(["Background ID", "배경 ID", "BG ID"]),
          bgIdA: findIdx(["Bg ID (A)", "Background ID A", "BG ID A"]),
          bgIdB: findIdx(["Bg ID (B)", "Background ID B", "BG ID B"]),
          bgIdC: findIdx(["Bg ID (C)", "Background ID C", "BG ID C"]),
          bgIdD: findIdx(["Bg ID (D)", "Background ID D", "BG ID D"]),
          bgPrompt: findIdx(["Background Prompt", "Background", "배경 프롬프트", "BG Prompt"]),
          story: findIdx(["Story", "스토리", "내용"]),
          imgStart: findIdx(["Image Prompt (Start)", "이미지 프롬프트 (Start)", "Image Prompt", "이미지 프롬프트"]),
          imgEnd: findIdx(["Image Prompt (End)", "이미지 프롬프트 (End)"]),
          attentionDevice: findIdx(["attention_device(A)", "attention_device (A)", "attention_device", "Attention Device"]),
          imgA1: findIdx(["Image Prompt A1", "Image Prompt A"]),
          attentionAction: findIdx(["attention_action(B)", "attention_action (B)", "attention_action", "Attention Action"]),
          imgB1: findIdx(["Image Prompt B1", "Image Prompt B"]),
          attentionExpression: findIdx(["attention_expression(C)", "attention_expression (C)", "attention_expression", "Attention Expression"]),
          imgC1: findIdx(["Image Prompt C1", "Image Prompt C"]),
          attentionMood: findIdx(["attention_mood(D)", "attention_mood (D)", "attention_mood", "Attention Mood"]),
          imgD1: findIdx(["Image Prompt D1", "Image Prompt D"]),
          video: findIdx(["Video Prompt", "비디오 프롬프트"]),
          sora: findIdx(["Sora", "소라", "Sora Video Prompt"]),
          veo: findIdx(["Veo", "Veo Video Prompt"]),
          pixai: findIdx(["PixAI Prompt"]),
          dialogue: findIdx(["Dialogue (Ko)", "대사 (Ko)", "대사"]),
          dialogueEn: findIdx(["Dialogue (En)", "대사 (En)"]),
          narration: findIdx(["Narration (Ko)", "나레이션 (Ko)", "나레이션"]),
          narrationEn: findIdx(["Narration (En)", "나레이션 (En)"]),
          sfx: findIdx(["SFX (Ko)", "효과음 (Ko)", "효과음", "SFX"]),
          sfxEn: findIdx(["SFX (En)", "효과음 (En)"]),
          bgm: findIdx(["BGM (Ko)", "배경음악 (Ko)", "배경음악", "BGM"]),
          bgmEn: findIdx(["BGM (En)", "배경음악 (En)"]),
          trailerScriptKo: findIdx(["Trailer Script (Ko)", "트레일러 스크립트 (Ko)"]),
          trailerScriptEn: findIdx(["Trailer Script (En)", "트레일러 스크립트 (En)"]),
        };

        // Detect if this is the new A/B/C/D format
        const hasAbcdFormat = idx.imgA1 !== -1;

        const parsedScenes: Scene[] = [];
        let currentScene: Scene | null = null;
        let lastSceneLabel = "";
        const extractBackgroundId = (text: string): string => {
          const match = text.match(/Background\s*ID\s*:\s*([^\r\n]+)/i);
          return match?.[1]?.trim() || "";
        };

        for (let i = 1; i < rows.length; i++) {
          const cols = rows[i];
          if (cols.length < 2) continue;

          const getVal = (index: number) => {
            if (index < 0 || index >= cols.length) return "";
            return cols[index];
          };

          const sceneLabel = getVal(idx.scene);
          const imagePromptA = getVal(idx.imgA1);
          const imagePromptB = getVal(idx.imgB1);
          const imagePromptC = getVal(idx.imgC1);
          const imagePromptD = getVal(idx.imgD1);

          const clip: Continuity = {
            length: getVal(idx.length),
            accumulatedTime: getVal(idx.accTime),
            backgroundId: getVal(idx.bgId),
            backgroundIdA: getVal(idx.bgIdA) || extractBackgroundId(imagePromptA) || undefined,
            backgroundIdB: getVal(idx.bgIdB) || extractBackgroundId(imagePromptB) || undefined,
            backgroundIdC: getVal(idx.bgIdC) || extractBackgroundId(imagePromptC) || undefined,
            backgroundIdD: getVal(idx.bgIdD) || extractBackgroundId(imagePromptD) || undefined,
            backgroundPrompt: getVal(idx.bgPrompt),
            story: getVal(idx.story),
            imagePrompt: hasAbcdFormat ? imagePromptA : getVal(idx.imgStart),
            imagePromptEnd: getVal(idx.imgEnd) || undefined,
            attentionDevice: getVal(idx.attentionDevice) || undefined,
            imagePromptA: imagePromptA || undefined,
            attentionAction: getVal(idx.attentionAction) || undefined,
            imagePromptB: imagePromptB || undefined,
            attentionExpression: getVal(idx.attentionExpression) || undefined,
            imagePromptC: imagePromptC || undefined,
            attentionMood: getVal(idx.attentionMood) || undefined,
            imagePromptD: imagePromptD || undefined,
            videoPrompt: getVal(idx.video),
            soraVideoPrompt: getVal(idx.sora),
            veoVideoPrompt: getVal(idx.veo),
            pixAiPrompt: getVal(idx.pixai),
            dialogue: getVal(idx.dialogue),
            dialogueEn: getVal(idx.dialogueEn),
            narration: getVal(idx.narration),
            narrationEn: getVal(idx.narrationEn),
            sfx: getVal(idx.sfx),
            sfxEn: getVal(idx.sfxEn),
            bgm: getVal(idx.bgm),
            bgmEn: getVal(idx.bgmEn),
            trailerScriptKo: getVal(idx.trailerScriptKo) || undefined,
            trailerScriptEn: getVal(idx.trailerScriptEn) || undefined,
          };

          if (!currentScene || (sceneLabel && sceneLabel !== lastSceneLabel)) {
            lastSceneLabel = sceneLabel;
            const label = sceneLabel || `Scene ${parsedScenes.length + 1}`;
            const sceneTitle = label.includes(": ") ? label.split(": ").slice(1).join(": ") : label;
            currentScene = { sceneTitle, clips: [clip] };
            parsedScenes.push(currentScene);
          } else {
            currentScene.clips.push(clip);
          }
        }

        if (parsedScenes.length > 0) {
          await importStoryboard(parsedScenes, [], undefined, undefined, activePartIndex);
          const totalClips = parsedScenes.reduce((acc, s) => acc + s.clips.length, 0);
          toast({
            variant: "success",
            title: phrase(dictionary, "storyboard_import_success", language),
            description: `${parsedScenes.length} ${phrase(dictionary, "storyboard_scenes", language)}, ${totalClips} ${phrase(dictionary, "storyboard_clips", language)}`,
          });
        } else {
          toast({
            variant: "destructive",
            title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
            description: phrase(dictionary, "storyboard_csv_import_invalid", language),
          });
        }
      } catch {
        toast({
          variant: "destructive",
          title: phrase(dictionary, "storysplitter_error", language).replace(":", ""),
          description: phrase(dictionary, "storyboard_import_failed", language),
        });
      }
    };

    reader.readAsText(file);
    event.target.value = "";
  }, [importStoryboard, toast, dictionary, language, activePartIndex]);

  const handleFindAndReplace = useCallback(() => {
    if (!findText || scenes.length === 0) return;
    const replace = (s: string) => s.replaceAll(findText, replaceText);
    const modifiedScenes = scenes.map((scene) => ({
      ...scene,
      sceneTitle: replace(scene.sceneTitle),
      clips: scene.clips.map((clip) => {
        const updated: Continuity = { ...clip };
        const stringKeys = Object.keys(updated) as (keyof Continuity)[];
        for (const key of stringKeys) {
          const val = updated[key];
          if (typeof val === "string") {
            (updated as unknown as Record<string, unknown>)[key] = replace(val);
          }
        }
        return updated;
      }),
    }));
    importStoryboard(modifiedScenes, voicePrompts, characterIdSummary, genre, activePartIndex);
    toast({
      variant: "success",
      title: "Find & Replace 완료",
      description: `"${findText}" → "${replaceText}"`,
    });
  }, [findText, replaceText, scenes, voicePrompts, characterIdSummary, genre, importStoryboard, toast, activePartIndex]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold mb-2">
          {phrase(dictionary, "storyboard_title", language)}
        </h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm">
          {phrase(dictionary, "storyboard_subtitle", language)}
        </p>
      </div>

      {/* Part Selection */}
      {splitParts.length > 0 ? (
        <div className="space-y-3">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            {phrase(dictionary, "storyboard_select_part", language)}
          </label>
          <div className="flex flex-wrap gap-2">
            {splitParts.map((_, index) => (
              <button
                key={index}
                onClick={() => {
                  setSelectedSourcePartIndex(index);
                  setActiveStoryboardPartIndex(index);
                }}
                className={`px-4 py-2 rounded-lg text-sm font-medium transition-all ${
                  selectedSourcePartIndex === index
                    ? "bg-[#619CD1] text-white"
                    : "bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600"
                }`}
              >
                {phrase(dictionary, "storysplitter_part", language)} {index + 1}
              </button>
            ))}
          </div>

          <div className="p-4 bg-gray-100 dark:bg-gray-700 rounded-lg">
            <div className="flex justify-between items-center mb-2">
              <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
                {`${phrase(dictionary, "storysplitter_part", language)} ${selectedSourcePartIndex + 1} ${phrase(dictionary, "storyboard_part_preview", language)}`}
              </span>
              <span className="text-xs text-gray-500 dark:text-gray-400">
                {(splitParts[selectedSourcePartIndex]?.length ?? 0).toLocaleString()}{" "}
                {phrase(dictionary, "chars", language)}
              </span>
            </div>
            <div className="max-h-24 overflow-y-auto scrollbar-hide">
              <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
                {splitParts[selectedSourcePartIndex]?.slice(0, 300)}
                {splitParts[selectedSourcePartIndex]?.length > 300 && "..."}
              </pre>
            </div>
          </div>
        </div>
      ) : getGeneratedPartIndices().length > 1 ? (
        // No StorySplitter result in context, but multiple parts exist in Firestore — show tabs for navigation
        <div className="space-y-3">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            {phrase(dictionary, "storyboard_select_part", language)}
          </label>
          <div className="flex flex-wrap gap-2">
            {getGeneratedPartIndices().map((partIdx) => (
              <button
                key={partIdx}
                onClick={() => {
                  setSelectedSourcePartIndex(partIdx);
                  setActiveStoryboardPartIndex(partIdx);
                }}
                className={`px-4 py-2 rounded-lg text-sm font-medium transition-all ${
                  selectedSourcePartIndex === partIdx
                    ? "bg-[#619CD1] text-white"
                    : "bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600"
                }`}
              >
                {phrase(dictionary, "storysplitter_part", language)} {partIdx + 1}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="p-4 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
          <p className="text-sm text-yellow-700 dark:text-yellow-400">
            {isStageSkipped(2)
              ? phrase(dictionary, "storyboard_no_upload", language)
              : phrase(dictionary, "storyboard_no_parts", language)}
          </p>
        </div>
      )}

      {/* Configuration Section */}
      <div className="border border-gray-200 dark:border-gray-700 rounded-lg p-4 bg-white dark:bg-gray-800 space-y-4">
        <h3 className="font-semibold text-gray-800 dark:text-gray-200 flex items-center gap-2">
          <Settings className="w-5 h-5 text-[#619CD1]" />
          {phrase(dictionary, "storyboard_config_title", language) || "Generation Configuration"}
        </h3>

        {/* Clip Count */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="flex items-center gap-2 mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
              <Hash className="w-4 h-4 text-[#619CD1]" />
              총 컷 갯수
            </label>
            <select
              value={clipCount}
              onChange={(e) => handleClipCountChange(e.target.value)}
              className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
            >
              {clipCountOptions.map((v) => (
                <option key={v} value={v}>{v}</option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              누적 시간에 관계없이 정확히 이 수만큼 클립을 생성합니다
            </p>
          </div>
        </div>

        {/* Directing Style */}
        <div className="border-t border-dashed border-gray-200 dark:border-gray-700 pt-3 space-y-2">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Directing Style <span className="text-xs font-normal text-gray-400 dark:text-gray-500">(storyboard hint)</span>
          </label>
          <select
            value={selectedStyleId ?? ""}
            onChange={(e) => setStyleId(e.target.value || undefined)}
            className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
          >
            <option value="">No style</option>
            {ALL_STYLE_IDS.map((id) => (
              <option key={id} value={id}>
                {styleLabel(id)}
              </option>
            ))}
          </select>
        </div>

        {/* Advanced Settings */}
        <div className="border-t border-dashed border-gray-200 dark:border-gray-700 pt-3">
          <button
            type="button"
            onClick={() => setAdvancedSettingsOpen((v) => !v)}
            className="flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-gray-300"
          >
            {advancedSettingsOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
            Advanced Settings
          </button>

          {advancedSettingsOpen && (
            <div className="mt-3 space-y-4">
              {/* Story Guide */}
              <div>
                <label className="flex items-center gap-2 mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                  <BookOpen className="w-4 h-4 text-[#619CD1]" />
                  {phrase(dictionary, "storyboard_story_guide", language) || "Story Guide"}
                </label>
                <textarea
                  rows={3}
                  value={customInstruction}
                  onChange={(e) => setCustomInstruction(e.target.value)}
                  placeholder={phrase(dictionary, "storyboard_story_guide_placeholder", language) || "What to emphasize, what to omit, what narrative to extend..."}
                  className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none resize-none"
                />
              </div>

              {/* Evaluation */}
              <div>
                <label className="flex items-center gap-2.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={skipRag}
                    onChange={(e) => setSkipRag(e.target.checked)}
                    className="h-4 w-4 rounded border-gray-300 text-[#619CD1] focus:ring-[#619CD1]"
                  />
                  <span className="text-sm text-gray-600 dark:text-gray-400">
                    No dataset context <span className="text-xs text-gray-400 dark:text-gray-500">(A/B evaluation — disables example injection)</span>
                  </span>
                </label>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Story Adaptation status (hidden) */}
      <div className="hidden">
      {selectedStoryAdaptation?.adaptedScenes ? (
        (() => {
          const adaptedScenesArr = selectedStoryAdaptation.adaptedScenes;
          const isV2Active = adaptedScenesArr.some((scene) => scene.clips && scene.clips.length > 0);
          const allClipsEmpty = !isV2Active;
          const totalClipCount = adaptedScenesArr.reduce((acc, scene) => acc + (scene.clips?.length ?? 0), 0);
          return (
            <>
              <div className="rounded-lg border border-green-200 bg-green-50 px-3 py-2.5 dark:border-green-800 dark:bg-green-950/40">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <CheckCircle className="h-4 w-4 shrink-0 text-green-600 dark:text-green-400" />
                  {isV2Active ? (
                    <span className="font-medium text-green-800 dark:text-green-300">Translation mode</span>
                  ) : (
                    <span className="font-medium text-green-800 dark:text-green-300">Story Adaptation active</span>
                  )}
                  {selectedStoryAdaptation.genre && (
                    <>
                      <span className="text-green-400 dark:text-green-600">·</span>
                      <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700 dark:bg-green-900/60 dark:text-green-300">{selectedStoryAdaptation.genre}</span>
                    </>
                  )}
                  <span className="text-green-400 dark:text-green-600">·</span>
                  {isV2Active ? (
                    <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700 dark:bg-green-900/60 dark:text-green-300">{adaptedScenesArr.length} scenes · {totalClipCount} clips</span>
                  ) : (
                    <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700 dark:bg-green-900/60 dark:text-green-300">{adaptedScenesArr.length} scenes</span>
                  )}
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {adaptedScenesArr.slice(0, 4).map((scene, i) => (
                    <span key={i} className="rounded border border-green-200 bg-white px-2 py-0.5 text-xs text-green-700 dark:border-green-800 dark:bg-green-950 dark:text-green-300">{scene.sceneTitle}</span>
                  ))}
                  {adaptedScenesArr.length > 4 && (
                    <span className="text-xs text-green-600 dark:text-green-400">+{adaptedScenesArr.length - 4} more</span>
                  )}
                </div>
                {/* Action Script — read-only continuous action-line prose (Pass A).
                    Rendered per scene, hidden on legacy scenes lacking the field. */}
                {adaptedScenesArr.some((scene) => joinActionScript(scene.actionScript).trim()) && (
                  <div className="mt-2 space-y-1.5 border-t border-green-200 pt-2 dark:border-green-800">
                    {adaptedScenesArr.map((scene, i) => {
                      const actionScript = joinActionScript(scene.actionScript);
                      return actionScript.trim() ? (
                        <details key={i} className="rounded border border-green-200 bg-white px-2.5 py-1.5 dark:border-green-800 dark:bg-green-950/40">
                          <summary className="cursor-pointer text-xs font-semibold text-green-700 dark:text-green-300">
                            {i + 1}. {scene.sceneTitle} — Action Script
                          </summary>
                          <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-green-800 dark:text-green-200">
                            {actionScript}
                          </p>
                        </details>
                      ) : null;
                    })}
                  </div>
                )}
              </div>
              {allClipsEmpty && (
                <div className="rounded-lg border border-yellow-200 bg-yellow-50 px-3 py-2 dark:border-yellow-800 dark:bg-yellow-950/40">
                  <p className="text-xs text-yellow-700 dark:text-yellow-400">
                    Clip specs missing — storyboard AI will generate clip content freely.
                  </p>
                </div>
              )}
            </>
          );
        })()
      ) : (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 dark:border-red-800 dark:bg-red-950/40">
          <p className="mb-2.5 text-sm font-medium text-red-800 dark:text-red-300">
            Story Adaptation is required before generating the storyboard.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => setCurrentStage(35)}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#619CD1] px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-[#4A84BA]"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Go to Story Adaptation
            </button>
            <button
              onClick={() => adaptationFileInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-md border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-700 transition-colors hover:bg-red-50 dark:border-red-700 dark:bg-red-950 dark:text-red-300 dark:hover:bg-red-900/60"
            >
              <Upload className="h-3.5 w-3.5" />
              Import JSON
            </button>
          </div>
          <input
            ref={adaptationFileInputRef}
            type="file"
            accept=".json,application/json"
            className="hidden"
            onChange={handleImportAdaptation}
          />
        </div>
      )}
      </div>

      {/* Action Buttons */}
      <div className="flex flex-wrap items-center gap-3">
        <button
          onClick={handleGenerate}
          disabled={isGenerating || splitParts.length === 0 || !selectedStoryAdaptation?.adaptedScenes?.length}
          className="flex items-center gap-2 px-6 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <Sparkles className="w-5 h-5" />
          {isGenerating ? phrase(dictionary, "storyboard_generating", language) : phrase(dictionary, "storyboard_generate", language)}
        </button>
        <button
          onClick={async () => {
            try {
              await cancelStoryboardGeneration();
              toast({
                variant: "success",
                title: "Storyboard generation cancelled",
              });
            } catch (err: unknown) {
              toast({
                variant: "destructive",
                title: "Failed to cancel storyboard generation",
                description: err instanceof Error ? err.message : "An unknown error occurred.",
              });
            }
          }}
          disabled={!isGenerating}
          className="flex items-center gap-2 px-4 py-3 bg-red-600 hover:bg-red-700 text-white font-medium rounded-lg transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <Ban className="w-5 h-5" />
          Cancel Generation
        </button>

        <input
          type="file"
          ref={fileInputRef}
          accept=".json"
          onChange={handleImportJSON}
          className="hidden"
        />
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={isGenerating}
          className="hidden items-center gap-2 px-4 py-3 bg-green-600 hover:bg-green-700 text-white font-medium rounded-lg transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <FileJson className="w-5 h-5" />
          {phrase(dictionary, "storyboard_json_import", language)}
        </button>

        <input
          type="file"
          ref={csvFileInputRef}
          accept=".csv"
          onChange={handleCSVImport}
          className="hidden"
        />
        <button
          onClick={() => csvFileInputRef.current?.click()}
          disabled={isGenerating}
          className="hidden items-center gap-2 px-4 py-3 bg-orange-600 hover:bg-orange-700 text-white font-medium rounded-lg transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <FileSpreadsheet className="w-5 h-5" />
          {phrase(dictionary, "storyboard_csv_import", language)}
        </button>
      </div>

      {/* Drive Settings Panel */}
      {showDriveSettings && (
        <DriveSettings onClose={() => setShowDriveSettings(false)} />
      )}

      {/* Error Display */}
      {error && (
        <div
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg"
          role="alert"
        >
          <strong className="font-bold">{phrase(dictionary, "storysplitter_error", language)} </strong>
          <span>{error}</span>
        </div>
      )}

      {/* Loader */}
      {isGenerating && <Loader dictionary={dictionary} language={language} />}

      {/* Results */}
      {scenes.length > 0 && !isGenerating && (
        <div className="space-y-4">
          <div className="flex flex-wrap justify-between items-center gap-3">
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100">
                  {phrase(dictionary, "storyboard_generated", language)} ({scenes.length} {phrase(dictionary, "storyboard_scenes", language)},{" "}
                  {scenes.reduce((acc, s) => acc + s.clips.length, 0)} {phrase(dictionary, "storyboard_clips", language)})
                </h3>
                <EvalBadge schemaScore={schemaScore} />
              </div>
            </div>
            <div className="flex gap-2">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button className="flex items-center gap-2 px-3 py-2 text-sm bg-gray-200 dark:bg-gray-700 hover:bg-gray-300 dark:hover:bg-gray-600 text-gray-700 dark:text-gray-200 rounded-lg transition-colors">
                    <Download className="w-4 h-4" />
                    Export
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  <DropdownMenuItem onClick={handleDownloadCSV}>
                    <Download className="w-4 h-4 mr-2" />
                    {phrase(dictionary, "storyboard_csv_download", language) || "CSV"}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={handleDownloadXLSX}>
                    <FileSpreadsheet className="w-4 h-4 mr-2" />
                    {phrase(dictionary, "storyboard_xlsx_download", language) || "XLSX"}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={handleDownloadJSON}>
                    <FileJson className="w-4 h-4 mr-2" />
                    {phrase(dictionary, "storyboard_json_download", language) || "JSON"}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <button
                onClick={() => clearStoryboardGeneration(activePartIndex)}
                className="hidden items-center gap-2 px-3 py-2 text-sm bg-purple-600 hover:bg-purple-700 text-white rounded-lg transition-colors"
              >
                <Trash2 className="w-4 h-4" />
                Clear This Part
              </button>
              {scenes.length > 0 && (
                <button
                  onClick={() => clearStoryboardGeneration()}
                  disabled={isGenerating}
                  className="flex items-center gap-2 px-3 py-2 bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors disabled:opacity-50 text-sm"
                >
                  <Trash2 className="w-5 h-5" />
                  {phrase(dictionary, "storysplitter_clear", language)}
                </button>
              )}
            </div>
          </div>

          {/* Find & Replace Bar (hidden) */}
          <div className="hidden items-center gap-2 p-3 bg-[#211F21] border border-[#272727] rounded-lg">
            <Search className="w-4 h-4 text-gray-400 shrink-0" />
            <input
              type="text"
              value={findText}
              onChange={(e) => setFindText(e.target.value)}
              placeholder="찾기..."
              className="flex-1 px-3 py-1.5 text-sm bg-[#0F0F0F] border border-[#272727] rounded-lg text-[#E8E8E8] focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
            />
            <span className="text-gray-500 text-sm shrink-0">→</span>
            <input
              type="text"
              value={replaceText}
              onChange={(e) => setReplaceText(e.target.value)}
              placeholder="바꾸기..."
              className="flex-1 px-3 py-1.5 text-sm bg-[#0F0F0F] border border-[#272727] rounded-lg text-[#E8E8E8] focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
            />
            <button
              onClick={handleFindAndReplace}
              disabled={!findText}
              className="px-3 py-1.5 text-sm bg-[#619CD1] hover:bg-[#4A84BA] text-white rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed shrink-0"
            >
              모두 바꾸기
            </button>
          </div>

          <StoryboardTable
            data={scenes}
            voicePrompts={voicePrompts}
            characterIdSummary={characterIdSummary}
            genre={genre}
            showTrailerColumns={false}
          />

        </div>
      )}

      {/* Dataset Review Panel */}
      {activePendingDataset && (
        <div className="mt-6 border border-indigo-300 dark:border-indigo-700 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-base font-semibold text-indigo-900 dark:text-indigo-200">
                {pendingDatasets.length > 1 ? `Datasets Ready for Review (${pendingDatasets.length})` : "Dataset Ready for Review"}
              </h3>
              <p className="text-sm text-indigo-700 dark:text-indigo-400 mt-0.5">
                {activePendingDataset.d1.shots.length} shots &middot;{" "}
                {activePendingDataset.d1.adaptation_log.length} adaptation entries &middot;{" "}
                {activePendingDataset.d1.characters.length} characters &middot;{" "}
                Part {activePendingDataset.partIndex + 1}
              </p>
            </div>
            <div className="flex gap-2">
              <button
                onClick={async () => {
                  const reviewPartIndex = activePendingDataset.partIndex;
                  setDatasetApproving(true);
                  try {
                    await approveDataset(reviewPartIndex);
                    toast({ title: "Dataset saved to S3", description: `D1 + D2 for Part ${reviewPartIndex + 1}` });
                  } catch {
                    toast({ title: "Save failed", description: "Could not upload dataset to S3", variant: "destructive" });
                  } finally {
                    setDatasetApproving(false);
                  }
                }}
                disabled={datasetApproving}
                className="px-4 py-2 text-sm font-medium bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg transition-colors disabled:opacity-50"
              >
                {datasetApproving ? "Saving…" : "Save Dataset"}
              </button>
              <button
                onClick={() => rejectDataset(activePendingDataset.partIndex)}
                disabled={datasetApproving}
                className="px-4 py-2 text-sm font-medium bg-gray-200 dark:bg-gray-700 hover:bg-gray-300 dark:hover:bg-gray-600 text-gray-700 dark:text-gray-200 rounded-lg transition-colors disabled:opacity-50"
              >
                Discard
              </button>
            </div>
          </div>

          {pendingDatasets.length > 1 && (
            <div className="flex flex-wrap gap-2">
              {pendingDatasets.map(dataset => (
                <button
                  key={dataset.partIndex}
                  onClick={() => setSelectedPendingDatasetPartIndex(dataset.partIndex)}
                  className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${dataset.partIndex === activePendingDataset.partIndex ? "bg-indigo-600 text-white" : "bg-white dark:bg-gray-800 text-indigo-600 dark:text-indigo-400 border border-indigo-300 dark:border-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/30"}`}
                >
                  Part {dataset.partIndex + 1}
                </button>
              ))}
            </div>
          )}

          <button
            onClick={() => setDatasetPreviewOpen(v => !v)}
            className="flex items-center gap-1 text-xs text-indigo-600 dark:text-indigo-400 hover:underline"
          >
            {datasetPreviewOpen ? "▲" : "▼"} {datasetPreviewOpen ? "Hide" : "Preview"} JSON
          </button>

          {datasetPreviewOpen && (
            <div className="space-y-2">
              <div className="flex gap-1">
                {(["d1", "d2"] as const).map(tab => (
                  <button
                    key={tab}
                    onClick={() => setDatasetPreviewTab(tab)}
                    className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${datasetPreviewTab === tab ? "bg-indigo-600 text-white" : "bg-white dark:bg-gray-800 text-indigo-600 dark:text-indigo-400 border border-indigo-300 dark:border-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/30"}`}
                  >
                    {tab.toUpperCase()}
                  </button>
                ))}
              </div>
              <pre className="text-xs bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-700 rounded-lg p-4 overflow-auto max-h-72 text-gray-700 dark:text-gray-300">
                {JSON.stringify(activePendingDataset[datasetPreviewTab], null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
