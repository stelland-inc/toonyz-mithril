"use client";

import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { useMithril } from "../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { phrase } from "@/utils/phrases";
import { getChapter, recordPromptProvenance, saveBgSheetSettings, updateBackgroundAngleImage, updateBackgroundAnglePrompts, saveBackground, saveBackgroundWithId, updateBackgroundReferenceData, getBackgrounds, clearBgSheet, clearBackgroundAngles, deleteBackground, updateBackground as updateBackgroundFirestore } from "../services/firestore";
import { uploadBackgroundImage, uploadBackgroundReferenceImage, deleteBackgroundReferenceImage, deleteBackgroundImage } from "../services/s3";
import type { Translate } from "@/lib/i18n";
import { useTranslateOnSave } from "../hooks/useTranslateOnSave";
import { containsHangul } from "@/lib/promptTranslate";
import PromptReadingBadge from "../shared/PromptReadingBadge";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import TranslationBadge from "../shared/TranslationBadge";
import {
  Sparkles,
  Download,
  Image as ImageIcon,
  Pencil,
  Save,
  FileDown,
  Trash2,
  Upload,
  X,
  Check,
  FileUp,
  Package,
  FileJson,
  Shuffle,
  ChevronDown,
  Loader2,
} from "lucide-react";
import JSZip from "jszip";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
} from "@/components/shadcnUI/DropdownMenu";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/shadcnUI/Table";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/shadcnUI/Dialog";
import { saveAs } from "file-saver";
import BgSheetImageEditor from "./BgSheetImageEditor";
import BgDetectionPanel from "./BgDetectionPanel";
import BgViewPromptModal from "./BgViewPromptModal";
import { useBgOrchestrator, type AngleUpdate } from "./useBgOrchestrator";
import { getActiveProjectBgJobs, mapBgJobToAngleUpdate } from "../services/firestore/jobQueue";
import type { Background, BgSheetResultMetadata, ReferenceAnalysis } from "./types";
import { getBackgroundSlotNumber, getBackgroundLocationNumber } from "../shared/backgroundResolution";
import { useLocationRegistry } from "../hooks/useLocationRegistry";
import { useGlossaryStaleness } from "../hooks/useGlossaryStaleness";
import { GlossaryStaleBadge } from "../shared/GlossaryStaleBadge";
import { isMockPipelineEnabled, MOCK_BACKGROUND_NAMES, getMockImageUrl } from "../Studio/mockPipeline";

// 9 specialized camera angles matching storyboard production workflow
const BACKGROUND_ANGLES = [
  "Front View",
  "Worm View",
  "Character A View",
  "Character B View",
  "Rear View",
  "Bird's Eye View",
  "Over-Shoulder A",
  "Over-Shoulder B",
  "Floor Close-up",
];

// Upper bound on how long the sequential generator waits for one slot's terminal
// Firestore status before giving the concurrency slot back. A job that dies without
// writing a terminal status would otherwise hold its slot forever and stall the batch.
const JOB_COMPLETION_TIMEOUT_MS = 5 * 60 * 1000;

// Helper to get shot suffix (1-9) from angle string
// Handles both standard angles like "Front View" and storyboard angles like "1-3" or "Front View (1-3)"
const getShotSuffix = (angleString: string): string => {
  // First check if it's a standard angle name
  const standardIndex = BACKGROUND_ANGLES.indexOf(angleString);
  if (standardIndex >= 0) {
    return String(standardIndex + 1);
  }

  // Check for parenthetical format like "Front View (1-3)"
  const parenMatch = angleString.match(/\(([^)]+)\)/);
  if (parenMatch) {
    const idParts = parenMatch[1].split('-');
    return idParts.length >= 2 ? idParts[1] : "";
  }

  // Check for direct format like "1-3"
  const idParts = angleString.split('-');
  return idParts.length >= 2 ? idParts[1] : "";
};

// Person-exclusion principle (PD): every value describes only architecture,
// objects, lighting, material, and color — never a person/character/body part.
// "No characters, no people." is baked into all 9 so no wrapper suffix is
// required and the personExclusion guard passes on every path.
//
// Novel-view mandate (#628): every slot must force a redraw from a new camera
// position instead of copying the master frame's composition — reference image
// stays style-only. Distance band + anchor-object frame-height % (from PD)
// encode relative scale per slot so depth reads consistently across the sheet.
const NOVEL_VIEW_CLAUSE =
  "Same location seen from a NEW camera position — redraw the scene fully at this angle/distance. Do NOT reproduce the reference/master frame composition.";

const angleToDetailedPrompt: Record<string, string> = {
  "Front View":
    `A slight closeup of the background. Distance: mid shot, anchor object at ~35% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Worm View":
    `A worm's eye view low angle version of the background. Distance: near shot, foreground element at ~50% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Character A View":
    `Detect a large noticeable object at eye level and make a closeup. Distance: mid shot, object at ~40% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Character B View":
    `Detect a different large noticeable object at eye level and make a closeup. Distance: mid shot, object at ~40% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Rear View":
    `Detect a corner of the background and make a closeup. Part of the ceiling/sky should be visible. Distance: mid shot, elements at ~30% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Bird's Eye View":
    `A high angle almost bird's eye view of the background. Distance: far shot, wide coverage with no dominant object. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Over-Shoulder A":
    `Detect a large object at eye level and make a closeup. Part of the ceiling/sky should be visible. Distance: mid shot, object at ~40% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Over-Shoulder B":
    `Detect a different large object at eye level and make a closeup. Part of the ceiling/sky should be visible. Distance: mid shot, object at ~40% of frame height. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
  "Floor Close-up":
    `Detect the floor/ground surface and do a macroshot of it. Distance: near shot, macro framing with no depth cue. ${NOVEL_VIEW_CLAUSE} No characters, no people. 2d anime background style.`,
};

interface LoaderProps {
  t: Translate;
  onCancel?: () => void;
}

const Loader: React.FC<LoaderProps> = ({ t, onCancel }) => (
  <div className="flex flex-col items-center justify-center space-y-4 py-8">
    <div className="animate-spin rounded-full h-12 w-12 border-t-4 border-b-4 border-[#619CD1]"></div>
    <p className="text-sm text-gray-500 dark:text-gray-400">
      {t("bgsheet_ai_analyzing")}
    </p>
    {onCancel && (
      <Button
        variant="outline"
        onClick={onCancel}
        className="h-auto mt-2 px-4 py-1.5 text-sm rounded-lg border-[#272727] bg-[#211F21] text-gray-400 hover:text-[#E8E8E8] hover:border-[#619CD1]"
      >
        {t("cancel")}
      </Button>
    )}
  </div>
);

const EditableField = ({
  label,
  value,
  onChange,
  onBlur,
  collapsible,
  defaultCollapsed,
  translationBadge,
  reading,
}: {
  label: string;
  value: string;
  onChange: (newValue: string) => void;
  /** Fired when the field loses focus — used for translate-on-save (#803). */
  onBlur?: () => void;
  collapsible?: boolean;
  defaultCollapsed?: boolean;
  /** Rendered next to the label when a Korean source exists for this field (#803). */
  translationBadge?: React.ReactNode;
  /**
   * #804 reading layer. When present the field shows `reading.text` — a Korean
   * rendering of the canonical English `value` — and edits are held in a local
   * draft until blur, when `reading.onCommitKo` translates them back. `value`
   * is never written from here, because it is what reaches the provider.
   */
  reading?: {
    text: string;
    isLoading: boolean;
    onCommitKo: (koText: string) => void;
    registerNode: (el: HTMLElement | null) => void;
  };
}) => {
  const [collapsed, setCollapsed] = useState(!!defaultCollapsed);
  // Korean draft. `isDirty` keeps a late-arriving rendering from overwriting
  // what the director has already started typing.
  const [koDraft, setKoDraft] = useState<string | null>(null);
  const [isDirty, setIsDirty] = useState(false);

  // Depend on the rendering itself, not the `reading` object — the caller
  // rebuilds that literal every render, which would re-run this on each pass.
  const isReadingActive = !!reading;
  const readingText = reading?.text;
  useEffect(() => {
    if (!isReadingActive || isDirty) return;
    setKoDraft(readingText ?? null);
  }, [isReadingActive, isDirty, readingText]);

  const displayValue = reading ? koDraft ?? reading.text : value;

  const handleChange = (next: string) => {
    if (!reading) {
      onChange(next);
      return;
    }
    setKoDraft(next);
    setIsDirty(true);
  };

  const handleBlur = () => {
    if (!reading) {
      onBlur?.();
      return;
    }
    // An untouched draft is still the machine rendering — committing it would
    // round-trip KO->EN and rewrite the description with a paraphrase of the
    // English it came from.
    if (!isDirty || koDraft === null) return;
    setIsDirty(false);
    reading.onCommitKo(koDraft);
  };

  const fieldProps = {
    value: displayValue,
    onChange: (e: React.ChangeEvent<HTMLTextAreaElement>) => handleChange(e.target.value),
    onBlur: handleBlur,
    disabled: !!reading?.isLoading,
    className:
      "w-full bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md p-2 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none transition duration-150 text-sm resize-none disabled:opacity-60",
    rows: displayValue.split("\n").length > 1 ? 3 : 2,
  };

  if (!collapsible) {
    return (
      <div ref={reading?.registerNode}>
        <div className="flex items-center gap-2 mb-1">
          <label className="block text-sm font-medium text-gray-500 dark:text-gray-400">
            {label}
          </label>
          {translationBadge}
        </div>
        <Textarea {...fieldProps} className={`${fieldProps.className} !text-sm`} />
      </div>
    );
  }

  return (
    <div>
      <div className="flex items-center gap-2 mb-1">
        <Button
          variant="ghost"
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          className="h-auto p-0 flex items-center gap-1 text-sm font-medium text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-300 hover:bg-transparent"
        >
          <ChevronDown className={`w-3.5 h-3.5 transition-transform ${collapsed ? "-rotate-90" : ""}`} />
          {label}
        </Button>
        {translationBadge}
      </div>
      {/* Registration sits on the expanded body: a collapsed card must not pay
          for a rendering nobody has opened. */}
      {!collapsed && (
        <div ref={reading?.registerNode}>
          <Textarea {...fieldProps} className={`${fieldProps.className} !text-sm`} />
        </div>
      )}
    </div>
  );
};

// CSV Export utility
const escapeCsvField = (field: string | null | undefined): string => {
  if (field === null || field === undefined) {
    return '""';
  }
  const stringField = String(field);
  if (/[",\n]/.test(stringField)) {
    return `"${stringField.replace(/"/g, '""')}"`;
  }
  return stringField;
};

const exportToCSV = (backgrounds: Background[]): void => {
  let csvContent = "data:text/csv;charset=utf-8,";
  csvContent += "Type,Name,Description,Image Angle,Image Prompt\n";
  backgrounds.forEach((bg) => {
    if (bg.images.length > 0) {
      bg.images.forEach((img) => {
        const row = [
          "Background",
          escapeCsvField(bg.name),
          escapeCsvField(bg.description),
          escapeCsvField(img.angle),
          escapeCsvField(img.prompt),
        ].join(",");
        csvContent += row + "\n";
      });
    } else {
      const row = [
        "Background",
        escapeCsvField(bg.name),
        escapeCsvField(bg.description),
        "",
        "",
      ].join(",");
      csvContent += row + "\n";
    }
  });

  const encodedUri = encodeURI(csvContent);
  const link = document.createElement("a");
  link.setAttribute("href", encodedUri);
  link.setAttribute("download", "bg_sheet_data.csv");
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

const downloadImage = (base64: string, filename: string): void => {
  const link = document.createElement("a");
  link.href = `data:image/jpeg;base64,${base64}`;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

const downloadImageFromUrl = async (url: string, filename: string): Promise<void> => {
  const proxyResponse = await fetch(`/api/image-proxy?url=${encodeURIComponent(url)}`);
  const { base64, contentType } = await proxyResponse.json();
  const link = document.createElement("a");
  link.href = `data:${contentType};base64,${base64}`;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

// === Phase 7: Import/Export Utilities ===

// CSV Import data structure - only name and description (angles always use the 9 standard perspectives)
interface CsvBackgroundData {
  name: string;
  description: string;
  csvContext?: string; // Aggregated image prompt context from imagePromptCol
}

// Parse CSV content into rows, handling multi-line quoted fields
const parseCsvRows = (csvContent: string): string[][] => {
  const rows: string[][] = [];
  let currentRow: string[] = [];
  let currentField = "";
  let inQuotes = false;

  for (let i = 0; i < csvContent.length; i++) {
    const char = csvContent[i];
    const nextChar = csvContent[i + 1];

    if (char === '"') {
      if (inQuotes && nextChar === '"') {
        // Escaped quote within quoted field
        currentField += '"';
        i++; // Skip next quote
      } else {
        // Toggle quote state
        inQuotes = !inQuotes;
      }
    } else if (char === "," && !inQuotes) {
      // Field separator (only when not in quotes)
      currentRow.push(currentField.trim());
      currentField = "";
    } else if ((char === "\n" || (char === "\r" && nextChar === "\n")) && !inQuotes) {
      // Row separator (only when not in quotes)
      currentRow.push(currentField.trim());
      if (currentRow.some(field => field)) { // Only add non-empty rows
        rows.push(currentRow);
      }
      currentRow = [];
      currentField = "";
      if (char === "\r") i++; // Skip \n after \r
    } else if (char === "\r" && !inQuotes) {
      // Handle standalone \r as row separator
      currentRow.push(currentField.trim());
      if (currentRow.some(field => field)) {
        rows.push(currentRow);
      }
      currentRow = [];
      currentField = "";
    } else {
      // Regular character (including newlines inside quotes)
      currentField += char;
    }
  }

  // Handle last field/row
  if (currentField || currentRow.length > 0) {
    currentRow.push(currentField.trim());
    if (currentRow.some(field => field)) {
      rows.push(currentRow);
    }
  }

  return rows;
};

// Column mapping configuration for CSV import
interface CsvColumnMapping {
  backgroundIdCol: number;    // Default: 4 (column E)
  backgroundPromptCol: number; // Default: 5 (column F)
  imagePromptCol: number;      // Default: 7 (column H)
}

const DEFAULT_CSV_COLUMN_MAPPING: CsvColumnMapping = {
  backgroundIdCol: 4,
  backgroundPromptCol: 5,
  imagePromptCol: 7,
};

// CSV Import parser - parses storyboard CSV to extract background names and descriptions only.
// Angles are always the 9 standard perspectives regardless of CSV content.
const parseCsvForImport = (csvContent: string, columnMapping: CsvColumnMapping = DEFAULT_CSV_COLUMN_MAPPING): Map<string, CsvBackgroundData> => {
  // Map: background name -> { name, description }
  const result = new Map<string, CsvBackgroundData>();

  const rows = parseCsvRows(csvContent);
  if (rows.length <= 1) return result; // Only header or empty

  let lastBgPrefix: string | null = null; // Track last valid BG prefix for implicit rows

  const { backgroundIdCol, backgroundPromptCol, imagePromptCol } = columnMapping;
  const minRequiredCols = Math.max(backgroundIdCol, backgroundPromptCol) + 1;

  // Skip header row, parse data rows
  for (let i = 1; i < rows.length; i++) {
    const fields = rows[i];
    if (fields.length < minRequiredCols) continue;

    const bgIdRaw = fields[backgroundIdCol]?.trim() || "";
    const bgPrompt = fields[backgroundPromptCol]?.trim() || "";
    const imagePrompt = fields.length > imagePromptCol ? (fields[imagePromptCol]?.trim() || "") : "";

    let bgPrefix = "";

    // Match pattern like "1-1", "1-3", "2-5-1"
    const match = bgIdRaw.match(/^(\d+)-(.+)$/);

    if (match) {
      bgPrefix = match[1];
      lastBgPrefix = bgPrefix;
    } else if (!bgIdRaw && lastBgPrefix && bgPrompt) {
      // Implicit row for previous BG (row with empty ID but has description)
      bgPrefix = lastBgPrefix;
    } else {
      continue; // Skip rows without valid Background ID
    }

    const bgName = `Background ${bgPrefix}`;

    if (!result.has(bgName)) {
      result.set(bgName, { name: bgName, description: "", csvContext: "" });
    }

    const existingData = result.get(bgName)!;

    // Update description if we have a better one (longer)
    if (bgPrompt && bgPrompt.length > (existingData.description?.length ?? 0)) {
      existingData.description = bgPrompt;
    }

    // Aggregate image prompt context (longest wins)
    if (imagePrompt && imagePrompt.length > (existingData.csvContext?.length ?? 0)) {
      existingData.csvContext = imagePrompt;
    }
  }

  return result;
};

// JSON Project Export interface
interface BgSheetProjectExport {
  version: string;
  exportDate: string;
  styleKeyword: string;
  backgroundBasePrompt: string;
  backgrounds: Array<{
    id: string;
    name: string;
    description: string;
    plannedPrompts?: string[];
    referenceAnalysis?: {
      floorType: string;
      rightObject: string;
      leftObject: string;
      rearObject: string;
      ceilingObject: string;
      topLeftObject: string;
      topRightObject: string;
    };
    images: Array<{
      angle: string;
      prompt: string;
      isActive: boolean;
      csvContext?: string;
      hasImage: boolean;
    }>;
  }>;
}

export default function BgSheetGenerator() {
  const { setStageResult, bgSheetGenerator, startBgSheetAnalysis, cancelBgSheetAnalysis, clearBgSheetAnalysis, setBgSheetResult, setActiveBgPartIndex, pushBgsToAssets, customApiKey, storyboardGenerator, getScenesForPart, getGeneratedPartIndices, getStoryPartIndices } = useMithril();
  const { toast } = useToast();
  const { t } = useLanguage();
  const { currentProjectId } = useProject();
  const { save: translateDescriptionOnSave } = useTranslateOnSave();
  const { save: translateViewPromptOnSave } = useTranslateOnSave();
  // #804: one reading layer for every card on the sheet — shared observer and
  // request batching.
  const readTranslation = usePromptReadingTranslation(currentProjectId);
  const { isAnalyzing, error: analysisError, result: contextResult } = bgSheetGenerator;
  const { resolveMatchedLocationId } = useLocationRegistry();
  const { isBackgroundStale, getGlossaryVersion } = useGlossaryStaleness(currentProjectId);

  // State from Stage 1
  const [originalText, setOriginalText] = useState<string>("");
  const [fileName, setFileName] = useState<string>("");

  // Main state
  const [backgrounds, setBackgrounds] = useState<Background[]>([]);
  const [error, setError] = useState<string>("");
  const [isSaved, setIsSaved] = useState<boolean>(false);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [isLoadingData, setIsLoadingData] = useState<boolean>(true);

  // Use ref to track hydration to avoid triggering re-renders
  const hasHydratedRef = useRef<boolean>(false);

  // Global settings
  const [styleKeyword, setStyleKeyword] = useState<string>(
    "2020 Japanese Anime Style, Pastel Color"
  );
  const [backgroundBasePrompt, setBackgroundBasePrompt] = useState<string>(
    "2D anime background art, clean linework, soft cel shading with gradients, bright and vibrant colors, clean anime aesthetic."
  );
  const [referenceImageName, setReferenceImageName] = useState<string>("");

  // Refs to avoid stale closures in async callbacks
  const styleKeywordRef = useRef(styleKeyword);
  const backgroundBasePromptRef = useRef(backgroundBasePrompt);

  // Editor state
  const [editingTarget, setEditingTarget] = useState<{
    bgId: string;
    imageIndex: number;
    currentImage: string;
    initialPrompt: string;
  } | null>(null);

  // Master reference generation state (per background)
  const [isGeneratingMaster, setIsGeneratingMaster] = useState<Record<string, boolean>>({});

  // Master reference remix state (per background)
  const [isRemixingMaster, setIsRemixingMaster] = useState<Record<string, boolean>>({});
  const [remixPrompts, setRemixPrompts] = useState<Record<string, string>>({});

  // Batch prompt planning state (per background)
  const [isPlanningPrompts, setIsPlanningPrompts] = useState<Record<string, boolean>>({});

  // Detected-background sidebar (#596): overlays the sheet and scopes generation.
  const [isBgSidebarCollapsed, setIsBgSidebarCollapsed] = useState(false);

  // Reference-view prompt popup (#596): opened by clicking a reference-view image.
  const [promptModalTarget, setPromptModalTarget] = useState<{
    bgId: string;
    imageIndex: number;
  } | null>(null);

  // Part selection for multi-part storyboards
  const [selectedPartIndex, setSelectedPartIndex] = useState<number>(0);
  const [isPushingBgsToAssets, setIsPushingBgsToAssets] = useState(false);
  const [isZipping, setIsZipping] = useState(false);

  // Sequential generation stop control (per background)
  const stopGenerationRef = useRef<Record<string, boolean>>({});

  // AbortController for canceling in-flight requests on unmount
  const abortControllerRef = useRef<AbortController | null>(null);

  // === Orchestrator Integration ===
  // Enable orchestrator mode (can be controlled by env variable)
  const useOrchestrator = process.env.NEXT_PUBLIC_USE_BG_ORCHESTRATOR === 'true';

  // Track active jobs: Map<`${bgId}-${angle}`, jobId>
  const activeJobsRef = useRef<Map<string, string>>(new Map());
  // Resolvers for awaiting job completion in the concurrency-limited loop
  const jobCompletionResolversRef = useRef<Map<string, () => void>>(new Map());
  const isMountedRef = useRef(true);
  // Mirror backgrounds state for use in callbacks without stale closures
  // In-flight view-prompt commits, keyed by `${bgId}:${shotSuffix}` — the same
  // grain the edit itself fans out over. `handleGenerateSingleView` awaits the
  // entry before reading `img.prompt`, so a generate that races a Korean edit
  // uses the translated text instead of the pre-edit value.
  const pendingPromptCommitsRef = useRef<Map<string, Promise<void>>>(new Map());
  const backgroundsRef = useRef<Background[]>([]);
  useEffect(() => { backgroundsRef.current = backgrounds; }, [backgrounds]);

  // Raised by handleAngleUpdate on a completion, flushed by the effect below once the
  // matching state update has committed.
  const pendingMetadataSyncRef = useRef(false);

  // Releases the sequential generator's waiter for a slot that will never produce a
  // terminal Firestore update — an early-return guard or a submit that never landed.
  const releaseJobWaiter = useCallback((bgId: string, angle: string) => {
    const angleKey = `${bgId}-${angle}`;
    jobCompletionResolversRef.current.get(angleKey)?.();
    jobCompletionResolversRef.current.delete(angleKey);
  }, []);

  // Auto-correct selectedPartIndex if the selected part no longer exists
  const generatedPartIndices = getGeneratedPartIndices();
  const storyPartIndices = getStoryPartIndices();
  useEffect(() => {
    if (storyPartIndices.length === 0) return;
    if (!storyPartIndices.includes(selectedPartIndex)) {
      const newPartIndex = storyPartIndices[storyPartIndices.length - 1] ?? 0;
      setSelectedPartIndex(newPartIndex);
      setActiveBgPartIndex(newPartIndex);
    }
  }, [storyPartIndices, selectedPartIndex]);

  // Backgrounds filtered to the selected part (all if single-part)
  const displayedBackgrounds = useMemo(
    () => generatedPartIndices.length > 1
      ? backgrounds.filter(bg => (bg.partIndex ?? 0) === selectedPartIndex)
      : backgrounds,
    [backgrounds, generatedPartIndices.length, selectedPartIndex]
  );

  // Handle angle updates from orchestrator
  const handleAngleUpdate = useCallback((update: AngleUpdate) => {
    if (!isMountedRef.current) return;

    const angleKey = `${update.bgId}-${update.angle}`;
    const trackedJobId = activeJobsRef.current.get(angleKey);
    const isTrackedJob = trackedJobId === update.jobId;
    const hasNewImageUrl = update.imageUrl && update.imageUrl.trim() !== "";

    // Only process updates from the job we're tracking for this angle
    // This prevents old completed jobs from overwriting the generating state of new jobs
    if (!isTrackedJob && trackedJobId) {
      // We have a different job tracked for this angle - ignore this update
      return;
    }

    // Persist before touching state. The prompt rides along on the job document, so
    // this no longer needs to read a React snapshot — which is what used to save an
    // empty prompt next to a valid image when the ref lagged the pending state.
    if (update.status === "completed" && hasNewImageUrl && currentProjectId) {
      const bgData = backgroundsRef.current.find(b => b.id === update.bgId);
      resolveMatchedLocationId(bgData ? getBackgroundLocationNumber(bgData) : undefined)
        .then((matchedLocationId) =>
          updateBackgroundAngleImage(
            currentProjectId,
            update.bgId,
            update.angle,
            update.imageUrl!.split('?')[0],
            update.prompt,
            update.bgName,
            bgData?.description,
            matchedLocationId,
            getGlossaryVersion(),
          )
        )
        .catch(console.error);

      // The metadata sync needs the post-update backgrounds, so it is deferred to an
      // effect rather than run inside the updater below (updaters must stay pure —
      // StrictMode double-invokes them).
      pendingMetadataSyncRef.current = true;
    }

    // Find the background and angle index
    setBackgrounds(prevBgs => {
      const bgIndex = prevBgs.findIndex(bg => bg.id === update.bgId);
      if (bgIndex === -1) return prevBgs;

      const bg = prevBgs[bgIndex];
      const angleIndex = bg.images?.findIndex(img => img.angle === update.angle);
      if (angleIndex === undefined || angleIndex === -1) return prevBgs;

      const updatedBgs = [...prevBgs];
      const updatedImages = [...bg.images];

      // Preserve old imageUrl/imageBase64 during generation unless new one is valid
      const existingImage = updatedImages[angleIndex];
      let newImageUrl = existingImage.imageUrl;
      if (hasNewImageUrl) {
        // Add cache-busting timestamp to force browser to fetch new image
        const baseUrl = update.imageUrl!.split('?')[0];
        newImageUrl = `${baseUrl}?t=${Date.now()}`;
      }

      updatedImages[angleIndex] = {
        ...existingImage,
        imageUrl: newImageUrl,
        imageBase64: hasNewImageUrl ? "" : existingImage.imageBase64, // Clear base64 when S3 URL arrives
        isGenerating: update.status !== "completed" && update.status !== "failed",
      };

      // The prompt the job actually ran with is authoritative — adopt it so the slot
      // matches what was persisted, and so a reload replay repopulates a blank slot.
      if (update.status === "completed" && update.prompt) {
        updatedImages[angleIndex] = { ...updatedImages[angleIndex], prompt: update.prompt };
      }

      updatedBgs[bgIndex] = { ...bg, images: updatedImages };

      return updatedBgs;
    });

    // Cleanup on completion/failure (no success toast to avoid noise with batch generation)
    if (update.status === "completed" && isTrackedJob) {
      activeJobsRef.current.delete(angleKey);
      jobCompletionResolversRef.current.get(angleKey)?.();
      jobCompletionResolversRef.current.delete(angleKey);
    } else if (update.status === "failed" && isTrackedJob) {
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_generation_failed"),
        description: `${update.bgName} - ${update.angle}: ${update.error || t("bgsheet_unknown_error")}`,
      });
      activeJobsRef.current.delete(angleKey);
      jobCompletionResolversRef.current.get(angleKey)?.();
      jobCompletionResolversRef.current.delete(angleKey);
    }
  }, [toast, currentProjectId, resolveMatchedLocationId, getGlossaryVersion, t]);

  // Flush the deferred metadata sync raised by handleAngleUpdate. Runs after the
  // completion's state update has committed, so `backgrounds` is the post-update value
  // the sync needs — and navigating away preserves the new image.
  useEffect(() => {
    if (!pendingMetadataSyncRef.current) return;
    pendingMetadataSyncRef.current = false;

    const metadata: BgSheetResultMetadata = {
      backgrounds: backgrounds.map((b) => ({
        id: b.id,
        name: b.name,
        description: b.description,
        partIndex: b.partIndex ?? 0,
        locationNumber: b.locationNumber,
        referenceImageUrl: b.referenceImageUrl,
        referenceAnalysis: b.referenceAnalysis,
        plannedPrompts: b.plannedPrompts,
        images: b.images.map((img) => ({
          angle: img.angle,
          prompt: img.prompt,
          imageId: img.imageUrl || "",
        })),
      })),
      styleKeyword: styleKeywordRef.current,
      backgroundBasePrompt: backgroundBasePromptRef.current,
    };
    setBgSheetResult(metadata);
    setStageResult(6, metadata);
  }, [backgrounds, setBgSheetResult, setStageResult]);

  // Initialize orchestrator hook
  const { submitJob: submitBgJob, submitBatch: submitBgBatch, cancelJob: cancelBgJob, pendingUpdates: bgPendingUpdates, clearPendingUpdates: clearBgPendingUpdates } = useBgOrchestrator({
    projectId: currentProjectId,
    onAngleUpdate: handleAngleUpdate,
    enabled: useOrchestrator,
  });

  // Apply pending updates from initial Firestore snapshot once backgrounds are loaded
  useEffect(() => {
    if (bgPendingUpdates.length === 0 || backgrounds.length === 0) return;

    bgPendingUpdates.forEach((update) => {
      const angleKey = `${update.bgId}-${update.angle}`;
      const isTerminal = update.status === 'completed' || update.status === 'failed';
      if (!isTerminal) {
        // Re-track in-flight jobs so subsequent snapshots pick them up
        activeJobsRef.current.set(angleKey, update.jobId);
      }
      handleAngleUpdate(update);
    });
    clearBgPendingUpdates();
  }, [bgPendingUpdates, backgrounds.length, handleAngleUpdate, clearBgPendingUpdates]);

  // Load active jobs on mount (restores in-flight jobs not captured by initial snapshot)
  useEffect(() => {
    if (!useOrchestrator || !currentProjectId) return;

    const loadActiveJobs = async () => {
      try {
        const activeJobs = await getActiveProjectBgJobs(currentProjectId);

        activeJobs.forEach(job => {
          if (job.bg_id && job.bg_angle) {
            const angleKey = `${job.bg_id}-${job.bg_angle}`;
            activeJobsRef.current.set(angleKey, job.id);
            // Process update to sync UI state
            const update = mapBgJobToAngleUpdate(job);
            handleAngleUpdate(update);
          }
        });
      } catch (error) {
        console.error("[BgSheet] Failed to load active jobs:", error);
      }
    };

    loadActiveJobs();
  }, [useOrchestrator, currentProjectId, handleAngleUpdate]);

  // Cleanup on unmount
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // Cleanup: abort any pending requests when component unmounts
  useEffect(() => {
    return () => {
      // eslint-disable-next-line react-hooks/exhaustive-deps -- We intentionally want the latest ref value at cleanup time
      abortControllerRef.current?.abort();
    };
  }, []);

  // Keep refs in sync with state for use in async callbacks
  useEffect(() => {
    styleKeywordRef.current = styleKeyword;
  }, [styleKeyword]);

  useEffect(() => {
    backgroundBasePromptRef.current = backgroundBasePrompt;
  }, [backgroundBasePrompt]);

  // Load chapter from Firestore (from Stage 1)
  useEffect(() => {
    const loadChapter = async () => {
      if (!currentProjectId) return;

      try {
        const chapter = await getChapter(currentProjectId);
        if (chapter?.content) {
          setOriginalText(chapter.content);
          setFileName(chapter.filename);
        }
      } catch (err) {
        console.error("Error loading chapter from Firestore:", err);
      }
    };

    loadChapter();
  }, [currentProjectId]);

  // Hydrate from context result on mount only (run once)
  useEffect(() => {
    // Skip if already hydrated
    if (hasHydratedRef.current) {
      setIsLoadingData(false);
      return;
    }

    if (!contextResult) {
      setIsLoadingData(false);
      return;
    }

    const hydrateFromContext = async () => {
      setIsLoadingData(true);
      try {
        // Reconstruct backgrounds with S3 URLs from context
        const backgroundsWithImages: Background[] = contextResult.backgrounds.map((bgMeta) => ({
          id: bgMeta.id,
          name: bgMeta.name,
          description: bgMeta.description,
          partIndex: bgMeta.partIndex ?? 0,
          // Overlay the persisted angles onto the full slot list rather than adopting
          // the stored array wholesale — a document may hold only the angles that were
          // written (a prompt-only edit, or an image that landed), and mapping it
          // directly would render a sheet with fewer than 9 slots.
          images: (() => {
            const persisted = bgMeta.images ?? [];
            // A CSV import uses its own angle ids ("1-3"), so those sheets keep their
            // own slot list; standard sheets always get the canonical 9.
            const isStandard = persisted.every((img) => BACKGROUND_ANGLES.includes(img.angle));
            const slotAngles = isStandard
              ? BACKGROUND_ANGLES
              : persisted.map((img) => img.angle);

            return slotAngles.map((angle) => {
              const imgMeta = persisted.find((img) => img.angle === angle);
              return {
                angle,
                prompt: imgMeta?.prompt ?? "",
                promptSourceKo: imgMeta?.promptSourceKo || undefined,
                imageBase64: "",  // No base64 when loading from S3
                imageUrl: imgMeta?.imageId || undefined,  // imageId contains S3 URL
                isGenerating: false,
                isActive: true,
                isPromptOpen: false,
              };
            });
          })(),
          // Load reference data from context if available
          referenceImageUrl: bgMeta.referenceImageUrl,
          referenceAnalysis: bgMeta.referenceAnalysis,
          plannedPrompts: bgMeta.plannedPrompts,
        }));

        // Mark as hydrated BEFORE setting state to prevent re-runs
        hasHydratedRef.current = true;

        setBackgrounds(backgroundsWithImages);
        setStyleKeyword(contextResult.styleKeyword);
        setBackgroundBasePrompt(contextResult.backgroundBasePrompt);
        setIsSaved(true);

        // If we have a projectId but context doesn't have reference data, load from Firestore
        if (currentProjectId) {
          try {
            const firestoreBackgrounds = await getBackgrounds(currentProjectId);
            if (firestoreBackgrounds.length > 0) {
              setBackgrounds(prevBgs => prevBgs.map(bg => {
                const firestoreBg = firestoreBackgrounds.find(fb => fb.id === bg.id);
                if (firestoreBg) {
                  return {
                    ...bg,
                    partIndex: firestoreBg.partIndex ?? 0,
                    locationNumber: firestoreBg.locationNumber ?? bg.locationNumber,
                    referenceImageUrl: firestoreBg.referenceImageRef ? `${firestoreBg.referenceImageRef}?t=${Date.now()}` : bg.referenceImageUrl,
                    referenceAnalysis: firestoreBg.referenceAnalysis || bg.referenceAnalysis,
                    plannedPrompts: firestoreBg.plannedPrompts || bg.plannedPrompts,
                    descriptionSourceKo: firestoreBg.descriptionSourceKo ?? bg.descriptionSourceKo,
                  };
                }
                return bg;
              }));
            }
          } catch (error) {
            console.error("Failed to load reference data from Firestore:", error);
          }
        }
      } catch {
        // Ignore errors
        hasHydratedRef.current = true;
      }
      setIsLoadingData(false);
    };

    hydrateFromContext();
  }, [contextResult, currentProjectId]);

  const handleReferenceImageChange = (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = event.target.files?.[0];
    if (file) {
      setReferenceImageName(file.name);
    }
  };

  // Auto-save a single image to S3 and update Firestore + context
  const autoSaveImage = useCallback(async (
    bgId: string,
    angle: string,
    imageBase64: string,
    prompt: string
  ) => {
    if (!currentProjectId) return;

    // Find background info for Firestore upsert
    const background = backgrounds.find(b => b.id === bgId);

    try {
      // 1. Upload image to S3
      const imageUrl = await uploadBackgroundImage(currentProjectId, bgId, angle, imageBase64);

      // 2. Update Firestore (will create document if it doesn't exist)
      const matchedLocationId = await resolveMatchedLocationId(
        background ? getBackgroundLocationNumber(background) : undefined
      );
      await updateBackgroundAngleImage(
        currentProjectId,
        bgId,
        angle,
        imageUrl,
        prompt,
        background?.name,
        background?.description,
        matchedLocationId,
        getGlossaryVersion()
      );

      // 3. Update local state with S3 URL (with cache-busting)
      const imageUrlWithCacheBust = `${imageUrl}?t=${Date.now()}`;
      setBackgrounds((prev) =>
        prev.map((bg) =>
          bg.id === bgId
            ? {
                ...bg,
                images: bg.images.map((img) =>
                  img.angle === angle
                    ? { ...img, imageUrl: imageUrlWithCacheBust, imageBase64: "" }
                    : img
                ),
              }
            : bg
        )
      );

      // 4. Update context state so navigation works (using refs to avoid stale closures)
      setBackgrounds((currentBgs) => {
        const metadata: BgSheetResultMetadata = {
          backgrounds: currentBgs.map((bg) => ({
            id: bg.id,
            name: bg.name,
            description: bg.description,
            partIndex: bg.partIndex ?? 0,
            locationNumber: bg.locationNumber,
            images: bg.images.map((img) => ({
              angle: img.angle,
              prompt: img.prompt,
              imageId: img.imageUrl || "",  // S3 URL stored as imageId
            })),
          })),
          styleKeyword: styleKeywordRef.current,
          backgroundBasePrompt: backgroundBasePromptRef.current,
        };
        setBgSheetResult(metadata);
        // Also update stageResults so useReferenceImages can access the data
        setStageResult(6, metadata);
        return currentBgs;
      });
    } catch (error) {
      console.error("Auto-save failed for image:", error);
    }
  }, [currentProjectId, setBgSheetResult, setStageResult, backgrounds, resolveMatchedLocationId, getGlossaryVersion]);

  const handleAnalyze = useCallback(async () => {
    setError("");
    setIsSaved(false);

    const result = await startBgSheetAnalysis(originalText, styleKeyword, backgroundBasePrompt);

    if (result.length > 0) {
      const taggedResult = result.map(bg => ({ ...bg, partIndex: selectedPartIndex }));
      const updatedBackgrounds = [
        ...backgrounds.filter(bg => (bg.partIndex ?? 0) !== selectedPartIndex),
        ...taggedResult,
      ];
      setBackgrounds(updatedBackgrounds);
      // Convert to BgSheetResultMetadata format for stageResult
      const metadata: BgSheetResultMetadata = {
        backgrounds: updatedBackgrounds.map((bg) => ({
          id: bg.id,
          name: bg.name,
          description: bg.description,
          partIndex: bg.partIndex ?? 0,
          locationNumber: bg.locationNumber,
          images: bg.images.map((img) => ({
            angle: img.angle,
            prompt: img.prompt,
            imageId: img.imageUrl || "",  // Use imageUrl as imageId
          })),
        })),
        styleKeyword,
        backgroundBasePrompt,
      };
      setStageResult(6, metadata);
      setBgSheetResult(metadata);
      setIsSaved(true);
    } else if (analysisError) {
      setError(analysisError);
    }
  }, [originalText, styleKeyword, backgroundBasePrompt, startBgSheetAnalysis, setStageResult, setBgSheetResult, analysisError, backgrounds, selectedPartIndex]);

  const updateBackground = (
    id: string,
    field: keyof Background,
    value: string
  ) => {
    setBackgrounds((bgs) =>
      bgs.map((b) => (b.id === id ? { ...b, [field]: value } : b))
    );
    setIsSaved(false);
  };

  // Translate-on-blur for the visual description field (#803). The field
  // updates local state on every keystroke via `updateBackground` above;
  // this only fires on blur, so it does not call the network per keystroke.
  const commitDescriptionTranslation = useCallback(async (bgId: string) => {
    if (!currentProjectId) return;
    const bg = backgrounds.find((b) => b.id === bgId);
    if (!bg) return;
    const result = await translateDescriptionOnSave(bg.description, "image", currentProjectId);
    if (!result.translated) return;
    setBackgrounds((bgs) =>
      bgs.map((b) =>
        b.id === bgId ? { ...b, description: result.finalValue, descriptionSourceKo: result.sourceKo ?? undefined } : b
      )
    );
    setIsSaved(false);
    updateBackgroundFirestore(currentProjectId, bgId, {
      description: result.finalValue,
      descriptionSourceKo: result.sourceKo,
    }).catch((error) => console.error("Error persisting translated description:", error));
  }, [backgrounds, currentProjectId, translateDescriptionOnSave]);

  // #804 counterpart to `commitDescriptionTranslation`: the Korean editor holds
  // its own draft, so the text to translate is passed in rather than read back
  // off the (still English) canonical field.
  const commitDescriptionKo = useCallback(async (bgId: string, koText: string) => {
    if (!currentProjectId) return;
    const result = await translateDescriptionOnSave(koText, "image", currentProjectId);
    if (!result.translated) return;
    setBackgrounds((bgs) =>
      bgs.map((b) =>
        b.id === bgId
          ? { ...b, description: result.finalValue, descriptionSourceKo: result.sourceKo ?? undefined }
          : b
      )
    );
    setIsSaved(false);
    updateBackgroundFirestore(currentProjectId, bgId, {
      description: result.finalValue,
      descriptionSourceKo: result.sourceKo,
    }).catch((error) => console.error("Error persisting translated description:", error));
  }, [currentProjectId, translateDescriptionOnSave]);

  // "Keep Korean" (#803): writes the Korean source back as the canonical
  // description and clears the stored source. Simplified per #803 Step E —
  // no persisted translation-exempt flag, so a later edit is translated again.
  const keepKoreanDescription = useCallback((bgId: string) => {
    if (!currentProjectId) return;
    const bg = backgrounds.find((b) => b.id === bgId);
    const koreanValue = bg?.descriptionSourceKo;
    if (!bg || koreanValue == null) return;
    setBackgrounds((bgs) =>
      bgs.map((b) => (b.id === bgId ? { ...b, description: koreanValue, descriptionSourceKo: undefined } : b))
    );
    setIsSaved(false);
    updateBackgroundFirestore(currentProjectId, bgId, {
      description: koreanValue,
      descriptionSourceKo: null,
    }).catch((error) => console.error("Error persisting kept Korean description:", error));
  }, [backgrounds, currentProjectId]);

  const handleGenerateBackgroundSheet = async (id: string) => {
    const background = backgrounds.find((b) => b.id === id);
    if (!background) return;

    // Ensure images array exists and has all angles
    if (!background.images || background.images.length === 0) {
      // Initialize images array with all angles if missing
      setBackgrounds((prev) =>
        prev.map((bg) =>
          bg.id === id
            ? {
                ...bg,
                images: BACKGROUND_ANGLES.map((angle) => ({
                  angle,
                  prompt: "",
                  imageBase64: "",
                  imageUrl: undefined,
                  isGenerating: false,
                  isActive: true,
                  isPromptOpen: false,
                })),
              }
            : bg
        )
      );
      // Re-fetch the background after updating
      const updatedBackground = backgrounds.find((b) => b.id === id);
      if (!updatedBackground?.images?.length) {
        // Wait for state update and retry
        setTimeout(() => handleGenerateBackgroundSheet(id), 100);
        return;
      }
    }

    // Create new AbortController for this generation session
    abortControllerRef.current?.abort(); // Cancel any previous generation
    const controller = new AbortController();
    abortControllerRef.current = controller;
    const signal = controller.signal;

    let referenceDescription = background.description;
    const firstImage = background.images?.[0];
    const hasFirstImage = firstImage?.imageBase64 || firstImage?.imageUrl;

    // Generate first image if not exists
    if (!hasFirstImage) {
      const firstImageIdx = 0;
      const imageInfo = background.images[firstImageIdx];

      setBackgrounds((prevBgs) =>
        prevBgs.map((bg) =>
          bg.id === id
            ? {
                ...bg,
                images: bg.images.map((img, idx) =>
                  idx === firstImageIdx ? { ...img, isGenerating: true } : img
                ),
              }
            : bg
        )
      );

      const detailedAngleInstruction =
        angleToDetailedPrompt[imageInfo.angle] || imageInfo.angle;
      const prompt = `${backgroundBasePrompt} ${detailedAngleInstruction} of a ${background.name}. Description: ${background.description}. Additional Style: ${styleKeyword}.`;

      setBackgrounds((prevBgs) =>
        prevBgs.map((bg) =>
          bg.id === id
            ? {
                ...bg,
                images: bg.images.map((img, idx) =>
                  idx === firstImageIdx ? { ...img, prompt } : img
                ),
              }
            : bg
        )
      );

      try {
        const response = await fetch("/api/generate_bg_sheet/generate-image", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt, aspectRatio: "16:9", customApiKey: customApiKey || undefined }),
          signal,
        });

        const data = await response.json();
        // #712 — direct routes are the pipeline's only unversioned edge
        // (logAICall is a prod no-op). Best-effort inside the helper.
        if (currentProjectId) {
          await recordPromptProvenance(currentProjectId, data.promptProvenance);
        }

        if (!response.ok) throw new Error(data.error);

        const newImageBase64 = data.imageBase64;

        setBackgrounds((prevBgs) =>
          prevBgs.map((bg) =>
            bg.id === id
              ? {
                  ...bg,
                  images: bg.images.map((img, idx) =>
                    idx === firstImageIdx
                      ? { ...img, imageBase64: newImageBase64 }
                      : img
                  ),
                }
              : bg
          )
        );

        // Auto-save first image immediately
        await autoSaveImage(background.id, imageInfo.angle, newImageBase64, prompt);

        // Analyze for consistency
        const consistencyResponse = await fetch(
          "/api/generate_bg_sheet/analyze-consistency",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ imageBase64: newImageBase64 }),
            signal,
          }
        );

        const consistencyData = await consistencyResponse.json();
        if (currentProjectId) {
          await recordPromptProvenance(currentProjectId, consistencyData.promptProvenance);
        }

        if (consistencyData.analysis) {
          referenceDescription = consistencyData.analysis;
        }
      } catch (e: unknown) {
        // Don't log abort errors - they're expected when navigating away
        if (e instanceof Error && e.name === "AbortError") return;
        console.error(`Failed to generate base image for ${background.name}:`, e);
        const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
        toast({
          variant: "destructive",
          title: t("bgsheet_toast_image_failed"),
          description: `${background.name}: ${errorMessage}`,
        });
        setBackgrounds((prevBgs) =>
          prevBgs.map((bg) =>
            bg.id === id
              ? {
                  ...bg,
                  images: bg.images.map((img, idx) =>
                    idx === firstImageIdx ? { ...img, isGenerating: false } : img
                  ),
                }
              : bg
          )
        );
        return;
      } finally {
        setBackgrounds((prevBgs) =>
          prevBgs.map((bg) =>
            bg.id === id
              ? {
                  ...bg,
                  images: bg.images.map((img, idx) =>
                    idx === firstImageIdx ? { ...img, isGenerating: false } : img
                  ),
                }
              : bg
          )
        );
      }
    } else {
      // Analyze existing first image for consistency (only if we have base64)
      const firstImageBase64 = background.images[0]?.imageBase64;
      if (firstImageBase64) {
        try {
          const consistencyResponse = await fetch(
            "/api/generate_bg_sheet/analyze-consistency",
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ imageBase64: firstImageBase64 }),
              signal,
            }
          );

          const consistencyData = await consistencyResponse.json();
          if (currentProjectId) {
            await recordPromptProvenance(currentProjectId, consistencyData.promptProvenance);
          }

          if (consistencyData.analysis) {
            referenceDescription = consistencyData.analysis;
          }
        } catch (e: unknown) {
          if (e instanceof Error && e.name === "AbortError") return;
          console.error("Failed to analyze consistency:", e);
        }
      }
      // If no base64 (S3 URL only), we'll use the background description for consistency
    }

    // Generate remaining images (skip those with base64 or S3 URL)
    const remainingIndices = background.images
      .map((img, idx) => ({ img, idx }))
      .filter((item) => !item.img.imageBase64 && !item.img.imageUrl && item.idx !== 0);

    for (const { img, idx } of remainingIndices) {
      setBackgrounds((prevBgs) =>
        prevBgs.map((bg) =>
          bg.id === id
            ? {
                ...bg,
                images: bg.images.map((i, iIdx) =>
                  iIdx === idx ? { ...i, isGenerating: true } : i
                ),
              }
            : bg
        )
      );

      const detailedAngleInstruction =
        angleToDetailedPrompt[img.angle] || img.angle;

      const prompt = `${backgroundBasePrompt} ${detailedAngleInstruction} of ${background.name}.

        PHYSICAL CONSISTENCY RULES (MUST MATCH):
        ${referenceDescription}

        Additional Style: ${styleKeyword}.`;

      setBackgrounds((prevBgs) =>
        prevBgs.map((bg) =>
          bg.id === id
            ? {
                ...bg,
                images: bg.images.map((i, iIdx) =>
                  iIdx === idx ? { ...i, prompt } : i
                ),
              }
            : bg
        )
      );

      try {
        const response = await fetch("/api/generate_bg_sheet/generate-image", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt, aspectRatio: "16:9", customApiKey: customApiKey || undefined }),
          signal,
        });

        const data = await response.json();
        if (currentProjectId) {
          await recordPromptProvenance(currentProjectId, data.promptProvenance);
        }

        if (!response.ok) throw new Error(data.error);

        setBackgrounds((prevBgs) =>
          prevBgs.map((bg) =>
            bg.id === id
              ? {
                  ...bg,
                  images: bg.images.map((i, iIdx) =>
                    iIdx === idx ? { ...i, imageBase64: data.imageBase64 } : i
                  ),
                }
              : bg
          )
        );

        // Auto-save each remaining image immediately after generation
        await autoSaveImage(background.id, img.angle, data.imageBase64, prompt);
      } catch (e) {
        // Don't log abort errors - they're expected when navigating away
        if (e instanceof Error && e.name === "AbortError") return;
        console.error(`Failed to generate ${img.angle} for ${background.name}`, e);
        const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
        toast({
          variant: "destructive",
          title: t("bgsheet_toast_image_failed"),
          description: `${background.name} (${img.angle}): ${errorMessage}`,
        });
      } finally {
        setBackgrounds((prevBgs) =>
          prevBgs.map((bg) =>
            bg.id === id
              ? {
                  ...bg,
                  images: bg.images.map((i, iIdx) =>
                    iIdx === idx ? { ...i, isGenerating: false } : i
                  ),
                }
              : bg
          )
        );
      }
    }

    setIsSaved(false);
  };

  // Whether a background has something for reference-view generation to anchor to.
  // Mirrors the fallbackReferenceUrl resolution in handleGenerateSingleView: a master
  // reference, or — for a reused sheet (#623) — any already-saved angle image.
  const hasGenerationAnchor = (bg: Background): boolean =>
    !!(bg.referenceImageBase64 || bg.referenceImageUrl) ||
    (!!bg.isReusable && bg.images.some((img) => img.imageUrl || img.imageBase64));

  // Generates every background, or only the ids passed in — the detected-background
  // sidebar scopes the run to its checked items (#596). Backgrounds with no anchor are
  // skipped: generation consumes a master reference and never creates one, so running
  // them would emit 9 unanchored images.
  const handleGenerateAll = async (scopedIds?: string[]) => {
    const requested = scopedIds && scopedIds.length > 0
      ? backgrounds.filter((bg) => scopedIds.includes(bg.id))
      : backgrounds;
    const targets = requested.filter(hasGenerationAnchor);
    const skipped = requested.filter((bg) => !hasGenerationAnchor(bg));

    if (skipped.length > 0) {
      toast({
        variant: "destructive",
        title: `${skipped.length}${t("bgsheet_skipped_suffix")}`,
        description: `${skipped.map((bg) => bg.name).join(", ")} — ${t("bgsheet_no_reference_note")}`,
      });
    }

    for (const bg of targets) {
      const isScoped = !!scopedIds && scopedIds.includes(bg.id);
      const needsGeneration = !bg.images || bg.images.length === 0 ||
        bg.images.some((img) => !img.imageBase64 && !img.imageUrl);

      // Everything goes through the sequential path so the planned prompts are used
      // (#596). An explicitly scoped background whose slots are all filled is a
      // regeneration request, so force those slots rather than skipping them.
      if (isScoped && !needsGeneration) {
        await handleGenerateBackgroundsSequential(bg.id, true);
      } else if (needsGeneration) {
        await handleGenerateBackgroundsSequential(bg.id);
      }
    }
  };

  // Adds a background by name from the detected-background sidebar (#596).
  const handleAddBackground = (name: string) => {
    setBackgrounds((prev) => [
      ...prev,
      {
        id: `bg-${Date.now()}-${Math.random().toString(36).slice(2)}`,
        name,
        description: "",
        partIndex: selectedPartIndex,
        images: BACKGROUND_ANGLES.map((angle) => ({
          angle,
          prompt: "",
          imageBase64: "",
          imageUrl: undefined,
          isGenerating: false,
          isActive: true,
          isPromptOpen: false,
        })),
      },
    ]);
    setIsSaved(false);
  };

  // Removes a background from the sheet and, when persisted, from Firestore (#596).
  const handleRemoveBackground = async (bgId: string) => {
    setBackgrounds((prev) => prev.filter((bg) => bg.id !== bgId));
    setIsSaved(false);
    if (currentProjectId) {
      try {
        await deleteBackground(currentProjectId, bgId);
      } catch (err) {
        console.error("[BgSheet] failed to delete background", bgId, err);
      }
    }
  };

  const handleEditImage = (
    bgId: string,
    imageIndex: number,
    currentImage: string
  ) => {
    if (!currentImage) return;

    const bg = backgrounds.find((b) => b.id === bgId);
    let promptText = "";
    if (bg) {
      promptText = `${backgroundBasePrompt}\n\nBackground: ${bg.name}\nDescription: ${bg.description}`;
    }

    if (!promptText.includes(styleKeyword)) {
      promptText += `\n\nStyle: ${styleKeyword}`;
    }

    setEditingTarget({
      bgId,
      imageIndex,
      currentImage,
      initialPrompt: promptText,
    });
  };

  const handleSaveEditedImage = async (
    sketchBase64: string,
    finalPrompt: string,
    styleRef?: string
  ) => {
    if (!editingTarget) return;

    // Create new AbortController for this edit session
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setBackgrounds((prev) =>
      prev.map((b) =>
        b.id === editingTarget.bgId
          ? {
              ...b,
              images: b.images.map((img, i) =>
                i === editingTarget.imageIndex
                  ? { ...img, isGenerating: true }
                  : img
              ),
            }
          : b
      )
    );

    try {
      const response = await fetch(
        "/api/generate_bg_sheet/generate-from-sketch",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sketchBase64,
            prompt: finalPrompt,
            styleReferenceBase64: styleRef,
            customApiKey: customApiKey || undefined,
          }),
          signal: controller.signal,
        }
      );

      const data = await response.json();
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      if (!response.ok) throw new Error(data.error);

      setBackgrounds((prev) =>
        prev.map((b) =>
          b.id === editingTarget.bgId
            ? {
                ...b,
                images: b.images.map((img, i) =>
                  i === editingTarget.imageIndex
                    ? { ...img, isGenerating: false, imageBase64: data.imageBase64 }
                    : img
                ),
              }
            : b
        )
      );

      // Auto-save edited image immediately
      const editedBg = backgrounds.find((b) => b.id === editingTarget.bgId);
      if (editedBg) {
        const editedAngle = editedBg.images[editingTarget.imageIndex]?.angle;
        if (editedAngle) {
          await autoSaveImage(editingTarget.bgId, editedAngle, data.imageBase64, finalPrompt);
        }
      }

      setEditingTarget(null);
      setIsSaved(false);
    } catch (e) {
      // Don't log abort errors - they're expected when navigating away
      if (e instanceof Error && e.name === "AbortError") return;
      console.error("Edit failed", e);
      setBackgrounds((prev) =>
        prev.map((b) =>
          b.id === editingTarget.bgId
            ? {
                ...b,
                images: b.images.map((img, i) =>
                  i === editingTarget.imageIndex
                    ? { ...img, isGenerating: false }
                    : img
                ),
              }
            : b
        )
      );
      const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_edit_failed"),
        description: errorMessage,
      });
    }
  };

  const handleSave = useCallback(async () => {
    if (!currentProjectId) return;

    setIsSaving(true);
    try {
      // 1. Upload any remaining base64 images to S3
      const updatedBackgrounds = [...backgrounds];
      for (let bgIndex = 0; bgIndex < updatedBackgrounds.length; bgIndex++) {
        const bg = updatedBackgrounds[bgIndex];
        for (let imgIndex = 0; imgIndex < bg.images.length; imgIndex++) {
          const img = bg.images[imgIndex];
          if (img.imageBase64 && !img.imageUrl) {
            // Upload to S3
            const imageUrl = await uploadBackgroundImage(currentProjectId, bg.id, img.angle, img.imageBase64);
            const matchedLocationId = await resolveMatchedLocationId(getBackgroundLocationNumber(bg));
            await updateBackgroundAngleImage(currentProjectId, bg.id, img.angle, imageUrl, img.prompt, undefined, undefined, matchedLocationId, getGlossaryVersion());
            // Update local state with S3 URL
            updatedBackgrounds[bgIndex].images[imgIndex] = {
              ...img,
              imageUrl: `${imageUrl}?t=${Date.now()}`,
              imageBase64: "",
            };
          }
        }
      }
      setBackgrounds(updatedBackgrounds);

      // 1.5. Persist the L_ location link once a background has generated
      // images — closes the reuse loop for getBackgroundsByLocationId().
      for (const bg of updatedBackgrounds) {
        if (bg.matchedLocationId && bg.images.some((img) => img.imageUrl)) {
          await updateBackgroundFirestore(currentProjectId, bg.id, {
            matchedLocationId: bg.matchedLocationId,
          });
        }
      }

      // 1.6. Persist every non-empty slot prompt and the planned-prompt array.
      // updateBackgroundAngleImage above only writes a prompt next to an imageRef, so
      // without this a prompt on an ungenerated slot lives in context state only and
      // dies on refresh.
      for (const bg of updatedBackgrounds) {
        const promptEntries = bg.images
          .filter((img) => (img.prompt || "").trim() !== "")
          .map((img) => ({ angle: img.angle, prompt: img.prompt }));
        if (promptEntries.length > 0) {
          const matchedLocationId = await resolveMatchedLocationId(getBackgroundLocationNumber(bg));
          await updateBackgroundAnglePrompts(
            currentProjectId,
            bg.id,
            promptEntries,
            bg.name,
            bg.description,
            matchedLocationId,
            getGlossaryVersion(),
          );
        }
        if (bg.plannedPrompts && bg.plannedPrompts.length > 0) {
          await updateBackgroundReferenceData(
            currentProjectId,
            bg.id,
            { plannedPrompts: bg.plannedPrompts },
            bg.name,
            bg.description,
          );
        }
      }

      // 2. Save settings to Firestore
      await saveBgSheetSettings(currentProjectId, {
        styleKeyword,
        backgroundBasePrompt,
      });

      // 3. Create metadata for context
      const metadata: BgSheetResultMetadata = {
        backgrounds: updatedBackgrounds.map((bg) => ({
          id: bg.id,
          name: bg.name,
          description: bg.description,
          partIndex: bg.partIndex ?? 0,
          locationNumber: bg.locationNumber,
          images: bg.images.map((img) => ({
            angle: img.angle,
            prompt: img.prompt,
            imageId: img.imageUrl || "",  // S3 URL stored as imageId
          })),
        })),
        styleKeyword,
        backgroundBasePrompt,
      };

      // 4. Update context
      setStageResult(6, metadata);
      setBgSheetResult(metadata);
      setIsSaved(true);
      toast({
        variant: "success",
        title: t("bgsheet_toast_saved"),
        description: t("bgsheet_toast_saved_desc"),
      });
    } catch (error) {
      console.error("Save failed:", error);
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_save_failed"),
        description: t("bgsheet_toast_save_failed_desc"),
      });
    } finally {
      setIsSaving(false);
    }
  }, [currentProjectId, backgrounds, styleKeyword, backgroundBasePrompt, setStageResult, setBgSheetResult, toast, resolveMatchedLocationId, getGlossaryVersion, t]);

  // === Master Reference Handlers ===

  // Set reference image and analyze it for spatial elements
  // Also uploads to S3 and saves to Firestore for persistence
  const handleSetReferenceImage = async (bgId: string, base64: string) => {
    const bg = backgrounds.find(b => b.id === bgId);

    // Set the reference image locally (don't auto-populate first view)
    setBackgrounds(bgs => bgs.map(b =>
      b.id === bgId ? { ...b, referenceImageBase64: base64 } : b
    ));
    setIsSaved(false);

    let analysisResult: ReferenceAnalysis | undefined;

    // Analyze reference image for spatial elements
    try {
      const response = await fetch("/api/generate_bg_sheet/analyze-reference", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ imageBase64: base64, customApiKey: customApiKey || undefined }),
      });

      const data = await response.json();
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      if (response.ok && data.analysis) {
        analysisResult = data.analysis as ReferenceAnalysis;
        setBackgrounds(bgs => bgs.map(b =>
          b.id === bgId ? { ...b, referenceAnalysis: analysisResult } : b
        ));
      }
    } catch (e) {
      console.error("Failed to analyze reference image:", e);
    }

    // Upload to S3 and save to Firestore for persistence
    if (currentProjectId) {
      try {
        // Upload reference image to S3
        const referenceImageUrl = await uploadBackgroundReferenceImage(currentProjectId, bgId, base64);

        // Update local state with S3 URL
        const urlWithCacheBust = `${referenceImageUrl}?t=${Date.now()}`;
        setBackgrounds(bgs => bgs.map(b =>
          b.id === bgId ? { ...b, referenceImageUrl: urlWithCacheBust } : b
        ));

        // Save to Firestore
        await updateBackgroundReferenceData(
          currentProjectId,
          bgId,
          {
            referenceImageRef: referenceImageUrl,
            referenceAnalysis: analysisResult || null,
          },
          bg?.name,
          bg?.description
        );

        // Sync updated referenceAnalysis into stage result so ImageGenerator picks it up
        setBackgrounds(bgs => {
          const metadata: BgSheetResultMetadata = {
            backgrounds: bgs.map((b) => ({
              id: b.id,
              name: b.name,
              description: b.description,
              partIndex: b.partIndex ?? 0,
              locationNumber: b.locationNumber,
              referenceImageUrl: b.referenceImageUrl,
              referenceAnalysis: b.referenceAnalysis,
              plannedPrompts: b.plannedPrompts,
              images: b.images.map((img) => ({
                angle: img.angle,
                prompt: img.prompt,
                imageId: img.imageUrl || "",
              })),
            })),
            styleKeyword: styleKeywordRef.current,
            backgroundBasePrompt: backgroundBasePromptRef.current,
          };
          setBgSheetResult(metadata);
          setStageResult(6, metadata);
          return bgs;
        });

        setIsSaved(true);
      } catch (error) {
        console.error("Failed to persist reference image:", error);
        // Don't show error toast - the image is still usable locally
      }
    }
  };

  // Upload reference image from file input
  const handleUploadReference = (bgId: string, e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      const reader = new FileReader();
      reader.onload = (ev) => {
        const base64 = (ev.target?.result as string).split(",")[1];
        handleSetReferenceImage(bgId, base64);
      };
      reader.readAsDataURL(file);
    }
    e.target.value = ""; // Reset input
  };

  // Generate master reference image via AI
  const handleGenerateMasterRef = async (bgId: string) => {
    const bg = backgrounds.find(b => b.id === bgId);
    if (!bg || isGeneratingMaster[bgId]) return;

    setIsGeneratingMaster(prev => ({ ...prev, [bgId]: true }));

    try {
      const prompt = `${backgroundBasePrompt}. Description: ${bg.description}. Style: ${styleKeyword}. EMPTY SCENE, NO CHARACTERS, NO PEOPLE.`;
      console.log("Generating master reference with prompt:", prompt);
      const response = await fetch("/api/generate_bg_sheet/generate-image", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, aspectRatio: "16:9", customApiKey: customApiKey || undefined }),
      });

      const data = await response.json();
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      if (!response.ok) throw new Error(data.error);

      await handleSetReferenceImage(bgId, data.imageBase64);

      toast({
        variant: "success",
        title: t("bgsheet_toast_ref_generated"),
        description: bg.name,
      });

      // The reference is what planning needs, so plan the 9 per-angle prompts right
      // here and paste them onto the slots (#596). Both used to be manual buttons.
      // The base64 is passed explicitly — handleSetReferenceImage's state update has
      // not landed yet, so planning would otherwise see no reference and bail.
      const planned = await handlePlanPrompts(bgId, data.imageBase64);
      if (planned && planned.length > 0) {
        handleApplyPlannedPrompts(bgId, planned);
      }
    } catch (e: unknown) {
      const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_image_failed"),
        description: errorMessage,
      });
    } finally {
      setIsGeneratingMaster(prev => ({ ...prev, [bgId]: false }));
    }
  };

  // Remix master reference image via Gemini (image-to-image variation)
  const handleRemixMasterRef = async (bgId: string) => {
    const bg = backgrounds.find(b => b.id === bgId);
    if (!bg || isRemixingMaster[bgId]) return;

    // Get reference image base64
    let refBase64 = bg.referenceImageBase64;
    if (!refBase64 && bg.referenceImageUrl) {
      try {
        const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(bg.referenceImageUrl.split("?")[0])}`;
        const imageResponse = await fetch(proxyUrl);
        if (imageResponse.ok) {
          const blob = await imageResponse.blob();
          refBase64 = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onloadend = () => resolve((reader.result as string).split(",")[1]);
            reader.onerror = reject;
            reader.readAsDataURL(blob);
          });
          setBackgrounds(bgs => bgs.map(b => b.id === bgId ? { ...b, referenceImageBase64: refBase64 } : b));
        }
      } catch (e) {
        console.error("Failed to fetch reference image for remix:", e);
      }
    }

    if (!refBase64) {
      toast({ variant: "destructive", title: t("bgsheet_toast_no_remix_ref") });
      return;
    }

    setIsRemixingMaster(prev => ({ ...prev, [bgId]: true }));

    try {
      const userInstruction = remixPrompts[bgId]?.trim();
      const prompt = userInstruction
        ? `${userInstruction}. ${backgroundBasePrompt}. Style: ${styleKeyword}. Remove characters and their shadow/reflections from the background. EMPTY SCENE, NO PEOPLE.`
        : `Create a stylistic variation of this background scene. Keep the same location, atmosphere, and visual style but explore a different composition, lighting mood, or time of day. ${backgroundBasePrompt}. Style: ${styleKeyword}. Remove characters and their shadow/reflections from the background. EMPTY SCENE, NO PEOPLE.`;

      const response = await fetch("/api/generate_bg_sheet/generate-from-reference", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ referenceImageBase64: refBase64, prompt, customApiKey: customApiKey || undefined }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error);

      await handleSetReferenceImage(bgId, data.imageBase64);

      toast({
        variant: "success",
        title: t("bgsheet_toast_ref_remixed"),
        description: bg.name,
      });
    } catch (e: unknown) {
      const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_image_failed"),
        description: errorMessage,
      });
    } finally {
      setIsRemixingMaster(prev => ({ ...prev, [bgId]: false }));
    }
  };

  // Remove reference image (also deletes from S3 and Firestore)
  const handleRemoveReference = async (bgId: string) => {
    const bg = backgrounds.find(b => b.id === bgId);

    // Update local state
    setBackgrounds(bgs => bgs.map(b =>
      b.id === bgId
        ? { ...b, referenceImageBase64: undefined, referenceImageUrl: undefined, referenceAnalysis: undefined, plannedPrompts: undefined }
        : b
    ));
    setIsSaved(false);

    // Delete from S3 and Firestore
    if (currentProjectId) {
      try {
        // Delete from S3
        await deleteBackgroundReferenceImage(currentProjectId, bgId);

        // Clear reference data in Firestore
        await updateBackgroundReferenceData(
          currentProjectId,
          bgId,
          {
            referenceImageRef: null,
            referenceAnalysis: null,
            plannedPrompts: null,
          },
          bg?.name,
          bg?.description
        );

        setIsSaved(true);
      } catch (error) {
        console.error("Failed to delete reference image from storage:", error);
        // Don't show error toast - the image is already removed locally
      }
    }
  };

  // Use a generated image as the master reference
  const handleSetGeneratedAsRef = async (bgId: string, base64?: string, imageUrl?: string) => {
    // If we have base64 data, use it directly
    if (base64) {
      handleSetReferenceImage(bgId, base64);
      return;
    }

    // If we only have URL, fetch via proxy to avoid CORS issues
    if (imageUrl) {
      try {
        // Use the S3 proxy endpoint to fetch the image
        const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(imageUrl)}`;
        const response = await fetch(proxyUrl);

        if (!response.ok) {
          throw new Error(`Failed to fetch image: ${response.status}`);
        }

        // Convert response to base64
        const blob = await response.blob();
        const reader = new FileReader();

        reader.onloadend = () => {
          const result = reader.result as string;
          // Remove data URL prefix to get pure base64
          const base64Data = result.split(",")[1];
          if (base64Data) {
            handleSetReferenceImage(bgId, base64Data);
          }
        };

        reader.onerror = () => {
          console.error("Failed to read image blob");
          toast({
            variant: "destructive",
            title: t("bgsheet_toast_set_ref_failed"),
            description: t("bgsheet_toast_process_image_failed"),
          });
        };

        reader.readAsDataURL(blob);
      } catch (error) {
        console.error("Failed to fetch image for reference:", error);
        toast({
          variant: "destructive",
          title: t("bgsheet_toast_set_ref_failed"),
          description: t("bgsheet_toast_load_image_failed"),
        });
      }
    }
  };

  // === Batch Prompt Planning Handlers ===

  // Plan prompts for all 9 angles based on reference image
  // Returns the planned prompts so callers can use them without waiting for the
  // state update to land (#596). `referenceBase64` exists for the same reason on the
  // way in: a caller that has just generated the reference would otherwise be blocked
  // by the guard below, since its setBackgrounds has not reached this closure yet.
  const handlePlanPrompts = async (bgId: string, referenceBase64?: string): Promise<string[] | undefined> => {
    const bg = backgroundsRef.current.find(b => b.id === bgId) ?? backgrounds.find(b => b.id === bgId);
    if (!bg || isPlanningPrompts[bgId]) return;
    if (!referenceBase64 && !bg.referenceImageBase64 && !bg.referenceImageUrl) return;

    setIsPlanningPrompts(prev => ({ ...prev, [bgId]: true }));

    try {
      // Get base64 image - passed in, already in memory, or fetched from URL
      let imageBase64 = referenceBase64 || bg.referenceImageBase64;
      if (!imageBase64 && bg.referenceImageUrl) {
        // Fetch from URL via proxy and convert to base64
        const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(bg.referenceImageUrl.split("?")[0])}`;
        const imageResponse = await fetch(proxyUrl);
        if (!imageResponse.ok) throw new Error("Failed to fetch reference image");
        const blob = await imageResponse.blob();
        imageBase64 = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onloadend = () => {
            const result = reader.result as string;
            resolve(result.split(",")[1]); // Remove data URL prefix
          };
          reader.onerror = reject;
          reader.readAsDataURL(blob);
        });
        // Also update local state with the fetched base64
        setBackgrounds(bgs => bgs.map(b =>
          b.id === bgId ? { ...b, referenceImageBase64: imageBase64 } : b
        ));
      }

      const response = await fetch("/api/generate_bg_sheet/plan-prompts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          imageBase64,
          backgroundDesc: bg.description,
          customApiKey: customApiKey || undefined,
        }),
      });

      const data = await response.json();
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      if (!response.ok) throw new Error(data.error);

      if (data.prompts && Array.isArray(data.prompts) && data.prompts.length === 9) {
        setBackgrounds(bgs => bgs.map(b =>
          b.id === bgId ? { ...b, plannedPrompts: data.prompts } : b
        ));
        setIsSaved(false);

        // Save planned prompts to Firestore
        if (currentProjectId) {
          try {
            await updateBackgroundReferenceData(
              currentProjectId,
              bgId,
              { plannedPrompts: data.prompts },
              bg.name,
              bg.description
            );
            setIsSaved(true);
          } catch (error) {
            console.error("Failed to save planned prompts to Firestore:", error);
          }
        }

        toast({
          variant: "success",
          title: t("bgsheet_toast_prompts_planned"),
          description: `${bg.name}: 9 ${t("bgsheet_prompts_ready")}`,
        });

        return data.prompts as string[];
      }
    } catch (e: unknown) {
      const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_planning_failed"),
        description: errorMessage,
      });
    } finally {
      setIsPlanningPrompts(prev => ({ ...prev, [bgId]: false }));
    }
  };

  // Apply planned prompts to all image cards (Plan Text button)
  // Also opens the prompt textbox for each card
  // Clear all generated images in a single panel
  const handleClearPanelImages = async (bgId: string) => {
    const bg = backgrounds.find(b => b.id === bgId);
    const imagesWithUrls = bg?.images.filter(img => img.imageUrl) ?? [];

    setBackgrounds(prev => prev.map(b =>
      b.id !== bgId ? b : {
        ...b,
        images: b.images.map(img => ({
          ...img,
          imageBase64: "",
          imageUrl: undefined,
          isGenerating: false,
        }))
      }
    ));
    setIsSaved(false);

    if (currentProjectId && imagesWithUrls.length > 0) {
      try {
        await Promise.all(
          imagesWithUrls.map(img => deleteBackgroundImage(currentProjectId, bgId, img.angle))
        );
        await clearBackgroundAngles(currentProjectId, bgId);
        setIsSaved(true);
      } catch (error) {
        console.error("Failed to delete panel images from storage:", error);
      }
    }
  };

  // Copies the planned prompts onto the image slots. `prompts` lets a caller pass an
  // array that has not reached state yet; slots that already carry a prompt are left
  // alone, so an automatic run never overwrites a hand-edited prompt (#596).
  const handleApplyPlannedPrompts = (bgId: string, prompts?: string[]) => {
    setBackgrounds(bgs => bgs.map(bg => {
      if (bg.id !== bgId) return bg;
      const planned = prompts ?? bg.plannedPrompts;
      if (!planned || planned.length === 0) return bg;
      return {
        ...bg,
        plannedPrompts: planned,
        images: bg.images.map((img) => {
          // Get the angle suffix/index to map to planned prompt
          // First try standard angle names (Front View, etc.)
          let angleIndex = BACKGROUND_ANGLES.indexOf(img.angle);

          // If not found, try to extract suffix from CSV-style ID (e.g., "1-3" -> 3)
          if (angleIndex < 0) {
            const parts = img.angle.split("-");
            if (parts.length >= 2) {
              const suffix = parseInt(parts[1], 10);
              if (!isNaN(suffix) && suffix >= 1 && suffix <= 9) {
                angleIndex = suffix - 1; // Convert 1-based to 0-based index
              }
            }
          }

          const plannedPrompt = angleIndex >= 0 && angleIndex < planned.length
            ? planned[angleIndex]
            : "";

          // An existing prompt wins — this runs automatically now.
          return { ...img, prompt: img.prompt || plannedPrompt };
        })
      };
    }));
    setIsSaved(false);
  };

  const handleCancelImageGeneration = async (bgId: string, angle: string) => {
    const angleKey = `${bgId}-${angle}`;
    const jobId = activeJobsRef.current.get(angleKey);
    if (jobId) {
      try {
        await cancelBgJob({ jobId });
      } catch (e) {
        console.warn("[BgSheet] Failed to cancel job:", e);
      }
      activeJobsRef.current.delete(angleKey);
    }
    setBackgrounds(prevBgs =>
      prevBgs.map(bg =>
        bg.id === bgId
          ? { ...bg, images: bg.images.map(img => img.angle === angle ? { ...img, isGenerating: false } : img) }
          : bg
      )
    );
  };

  // Update prompt for an image card - REAL-TIME SYNC to planned prompts and other cards
  // with same suffix. Called once per explicit Save/Regenerate from the prompt modal,
  // not per keystroke, so it persists immediately rather than waiting for the Save
  // button — an edit on a slot with no image yet has no other route to Firestore.
  /**
   * Apply a settled view-prompt edit. `prompt` is always canonical English by
   * the time it lands here; `sourceKo` is the Korean it was translated from,
   * or `null` to clear a source left by an earlier translated edit.
   */
  const applyViewPrompt = (bgId: string, index: number, newPrompt: string, sourceKo: string | null) => {
    const bg = backgroundsRef.current.find(b => b.id === bgId);
    const targetImage = bg?.images[index];
    if (!bg || !targetImage) return;

    const suffix = getShotSuffix(targetImage.angle);
    const suffixInt = parseInt(suffix, 10);

    // 1. Update the master planned prompts list if suffix is valid (1-9)
    const newPlanned = bg.plannedPrompts ? [...bg.plannedPrompts] : undefined;
    if (newPlanned && !isNaN(suffixInt) && suffixInt >= 1 && suffixInt <= 9) {
      newPlanned[suffixInt - 1] = newPrompt;
    }

    // 2. Every image in this location sharing the same angle suffix takes the edit
    const touchedAngles = bg.images
      .filter(img => getShotSuffix(img.angle) === suffix)
      .map(img => img.angle);

    setBackgrounds(bgs => bgs.map(b => {
      if (b.id !== bgId) return b;
      return {
        ...b,
        images: b.images.map(img =>
          getShotSuffix(img.angle) === suffix
            ? { ...img, prompt: newPrompt, promptSourceKo: sourceKo ?? undefined }
            : img
        ),
        plannedPrompts: newPlanned ?? b.plannedPrompts,
      };
    }));
    setIsSaved(false);

    if (!currentProjectId) return;
    void (async () => {
      try {
        await updateBackgroundAnglePrompts(
          currentProjectId,
          bgId,
          touchedAngles.map(angle => ({ angle, prompt: newPrompt, promptSourceKo: sourceKo })),
          bg.name,
          bg.description,
        );
        if (newPlanned) {
          await updateBackgroundReferenceData(
            currentProjectId,
            bgId,
            { plannedPrompts: newPlanned },
            bg.name,
            bg.description,
          );
        }
      } catch (error) {
        console.error("[BgSheet] Failed to persist prompt edit:", error);
      }
    })();
  };

  // === Frame Management (Phase 4) ===

  // Frame numbering: creates global frame numbers, skipping inactive frames
  // Total active frames count
  const totalActiveFrames = useMemo(() => {
    return displayedBackgrounds.reduce((acc, bg) => {
      return acc + bg.images.filter(img => img.isActive !== false).length;
    }, 0);
  }, [displayedBackgrounds]);

  // Total active frames with images (downloadable)
  const totalDownloadableFrames = useMemo(() => {
    return displayedBackgrounds.reduce((acc, bg) => {
      return acc + bg.images.filter(img => img.isActive !== false && (img.imageBase64 || img.imageUrl)).length;
    }, 0);
  }, [displayedBackgrounds]);

  // Toggle frame active/inactive
  const handleToggleActive = (bgId: string, index: number) => {
    setBackgrounds(prev => prev.map(bg =>
      bg.id !== bgId ? bg : {
        ...bg,
        images: bg.images.map((img, i) =>
          i === index ? { ...img, isActive: !(img.isActive !== false) } : img
        )
      }
    ));
    setIsSaved(false);
  };

  // === Generation Controls (Phase 5) ===

  // Generate a single view image
  // `overridePrompt` lets a caller supply a prompt that has not reached state yet —
  // the reference-view popup edits and regenerates in one click (#596).
  /**
   * Commit a view-prompt edit (#803). Korean is translated to English *before*
   * it becomes `img.prompt`, because that field is submitted to the provider
   * verbatim — writing Korean there, even briefly, is a leak rather than a
   * display bug. Returns the canonical prompt so a caller that generates in the
   * same gesture (the modal's Regenerate) need not re-read state.
   */
  const commitViewPrompt = async (bgId: string, index: number, newPrompt: string): Promise<string> => {
    const bg = backgroundsRef.current.find(b => b.id === bgId);
    const targetImage = bg?.images[index];
    if (!bg || !targetImage) return newPrompt;

    const pendingKey = `${bgId}:${getShotSuffix(targetImage.angle)}`;

    const commit = (async () => {
      let finalPrompt = newPrompt;
      let sourceKo: string | null = null;
      // The hook short-circuits non-Korean input, but checking here keeps an
      // ordinary English edit fully synchronous.
      if (currentProjectId && containsHangul(newPrompt)) {
        const result = await translateViewPromptOnSave(newPrompt, "image", currentProjectId);
        finalPrompt = result.finalValue;
        sourceKo = result.sourceKo;
      }
      applyViewPrompt(bgId, index, finalPrompt, sourceKo);
      return finalPrompt;
    })();

    const settled = commit.then(() => {}).catch(() => {}).finally(() => {
      if (pendingPromptCommitsRef.current.get(pendingKey) === settled) {
        pendingPromptCommitsRef.current.delete(pendingKey);
      }
    });
    pendingPromptCommitsRef.current.set(pendingKey, settled);

    return commit;
  };

  /** Fire-and-forget commit for callers that only edit (the modal's Save). */
  const handleUpdatePrompt = (bgId: string, index: number, newPrompt: string) => {
    void commitViewPrompt(bgId, index, newPrompt);
  };

  const handleGenerateSingleView = async (bgId: string, index: number, forceRegenerate: boolean = false, overridePrompt?: string) => {
    // Read through the ref: the sequential loop picks slots from backgroundsRef, so a
    // stale state closure here would miss a background the caller just resolved.
    const preCommitBackground = backgroundsRef.current.find(b => b.id === bgId);
    const pendingImage = preCommitBackground?.images[index];
    if (pendingImage) {
      // A Korean edit for this slot may still be round-tripping. Awaiting it is
      // what keeps the pre-edit prompt — or the Korean itself — from reaching
      // the provider.
      const pendingCommit = pendingPromptCommitsRef.current.get(
        `${bgId}:${getShotSuffix(pendingImage.angle)}`
      );
      if (pendingCommit) await pendingCommit;
    }

    const background = backgroundsRef.current.find(b => b.id === bgId);
    if (!background || !background.images || index >= background.images.length) return;

    const imageInfo = background.images[index];
    // Block if already generating, or if image exists and not forcing regenerate.
    // Each bail-out releases the sequential waiter — no job is submitted on these
    // paths, so no Firestore update will ever arrive to release it.
    if (imageInfo.isGenerating) {
      releaseJobWaiter(bgId, imageInfo.angle);
      return;
    }
    if (!forceRegenerate && (imageInfo.imageBase64 || imageInfo.imageUrl)) {
      releaseJobWaiter(bgId, imageInfo.angle);
      return;
    }

    // Set generating state
    setBackgrounds(prevBgs =>
      prevBgs.map(bg =>
        bg.id === bgId
          ? {
              ...bg,
              images: bg.images.map((img, idx) =>
                idx === index ? { ...img, isGenerating: true } : img
              ),
            }
          : bg
      )
    );

    // Extract shot suffix (1-9) from angle string for planned prompt lookup
    const viewSuffix = getShotSuffix(imageInfo.angle);
    const suffixInt = parseInt(viewSuffix, 10);

    // Look up planned prompt by suffix (1-indexed, so subtract 1 for array index)
    const plannedPrompt = (background.plannedPrompts && !isNaN(suffixInt) && suffixInt >= 1 && suffixInt <= 9)
      ? background.plannedPrompts[suffixInt - 1]
      : undefined;

    // Get detailed angle instruction - first try standard angles, then fall back
    const detailedAngleInstruction = angleToDetailedPrompt[imageInfo.angle] ||
      (suffixInt >= 1 && suffixInt <= 9 ? angleToDetailedPrompt[BACKGROUND_ANGLES[suffixInt - 1]] : imageInfo.angle);

    // Build base style prompt
    const baseStylePrompt = `${backgroundBasePrompt}. Description: ${background.description}. Style: ${styleKeyword}.`;

    // Get reference image for consistency (master ref or first generated image)
    // Priority: base64 in memory > URL-fetched base64 > first generated image
    let refImage: string | undefined = background.referenceImageBase64 ||
      (index !== 0 && background.images[0]?.imageBase64 ? background.images[0].imageBase64 : undefined);

    // Reused sheets (#623) carry saved angle images but no master reference —
    // fall back to any other already-generated angle on the sheet so the
    // missing angle stays visually consistent with the other 8.
    const savedAngleImageUrl = background.images.find((img, idx) => idx !== index && img.imageUrl)?.imageUrl;
    const fallbackReferenceUrl = background.referenceImageUrl || (background.isReusable ? savedAngleImageUrl : undefined);

    // If we have a URL but no base64, fetch and cache it
    if (!refImage && fallbackReferenceUrl) {
      try {
        const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(fallbackReferenceUrl.split("?")[0])}`;
        const imageResponse = await fetch(proxyUrl);
        if (imageResponse.ok) {
          const blob = await imageResponse.blob();
          const fetchedBase64 = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onloadend = () => {
              const result = reader.result as string;
              resolve(result.split(",")[1]); // Remove data URL prefix
            };
            reader.onerror = reject;
            reader.readAsDataURL(blob);
          });
          refImage = fetchedBase64;
          // Only cache as the sheet's master reference when it actually is one
          if (background.referenceImageUrl) {
            setBackgrounds(prevBgs =>
              prevBgs.map(bg =>
                bg.id === bgId ? { ...bg, referenceImageBase64: fetchedBase64 } : bg
              )
            );
          }
        }
      } catch (error) {
        console.error("Failed to fetch reference image from URL:", error);
      }
    }

    // Determine final prompt - priority: existing prompt > planned prompt > csvContext-enhanced > auto-generated
    let prompt: string;
    if (overridePrompt?.trim()) {
      prompt = overridePrompt;
    } else if (imageInfo.prompt) {
      prompt = imageInfo.prompt;
    } else if (plannedPrompt) {
      prompt = plannedPrompt;
    } else if (imageInfo.csvContext) {
      // Use storyboard context in the prompt
      prompt = `${baseStylePrompt} ${detailedAngleInstruction}. Scene context: ${imageInfo.csvContext}.`;
    } else {
      prompt = `${baseStylePrompt} ${detailedAngleInstruction} of ${background.name}.`;
    }

    // Update prompt in state
    setBackgrounds(prevBgs =>
      prevBgs.map(bg =>
        bg.id === bgId
          ? {
              ...bg,
              images: bg.images.map((img, idx) =>
                idx === index ? { ...img, prompt } : img
              ),
            }
          : bg
      )
    );

    // === Orchestrator Mode ===
    if (useOrchestrator && currentProjectId) {
      const angleKey = `${bgId}-${imageInfo.angle}`;
      try {
        // Clean up any existing job for this angle
        const existingJobId = activeJobsRef.current.get(angleKey);

        if (existingJobId) {
          try {
            await cancelBgJob({ jobId: existingJobId });
          } catch (e) {
            console.warn("[BgSheet] Failed to cancel existing job:", e);
          }
          activeJobsRef.current.delete(angleKey);
        }

        // Submit to orchestrator with reference URL for style consistency
        const referenceUrl = fallbackReferenceUrl || undefined;
        const result = await submitBgJob({
          projectId: currentProjectId,
          bgId: bgId,
          bgAngle: imageInfo.angle,
          bgName: background.name,
          prompt: prompt,
          aspectRatio: "16:9",
          referenceUrl: referenceUrl,
          apiKey: customApiKey || undefined,
        });

        // Track the job
        activeJobsRef.current.set(angleKey, result.jobId);

        // Don't reset isGenerating here - let the Firestore subscription handle it
        return;
      } catch (e) {
        console.error(`[BgSheet] Failed to submit orchestrator job for ${imageInfo.angle}:`, e);
        const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
        toast({
          variant: "destructive",
          title: t("bgsheet_toast_submit_failed"),
          description: `${background.name} (${imageInfo.angle}): ${errorMessage}`,
        });
        // Reset generating state on error
        setBackgrounds(prevBgs =>
          prevBgs.map(bg =>
            bg.id === bgId
              ? {
                  ...bg,
                  images: bg.images.map((img, idx) =>
                    idx === index ? { ...img, isGenerating: false } : img
                  ),
                }
              : bg
          )
        );
        // The submit never landed, so no Firestore update will ever arrive for this
        // angle — release the waiter here instead.
        releaseJobWaiter(bgId, imageInfo.angle);
        return;
      }
    }

    // === Direct Mode (existing logic) ===
    try {
      let response;

      const refPrompt = refImage
        ? `Background consistent with the reference image style. ${prompt}`
        : prompt;
      response = await fetch("/api/generate_bg_sheet/generate-from-reference", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          referenceImageBase64: refImage || undefined,
          prompt: refPrompt,
          customApiKey: customApiKey || undefined,
        }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error);

      setBackgrounds(prevBgs =>
        prevBgs.map(bg =>
          bg.id === bgId
            ? {
                ...bg,
                images: bg.images.map((img, idx) =>
                  idx === index ? { ...img, imageBase64: data.imageBase64 } : img
                ),
              }
            : bg
        )
      );

      // Auto-save image
      await autoSaveImage(bgId, imageInfo.angle, data.imageBase64, prompt);
    } catch (e) {
      console.error(`Failed to generate ${imageInfo.angle}:`, e);
      const errorMessage = e instanceof Error ? e.message : t("bgsheet_unknown_error");
      toast({
        variant: "destructive",
        title: t("bgsheet_toast_image_failed"),
        description: `${background.name} (${imageInfo.angle}): ${errorMessage}`,
      });
    } finally {
      setBackgrounds(prevBgs =>
        prevBgs.map(bg =>
          bg.id === bgId
            ? {
                ...bg,
                images: bg.images.map((img, idx) =>
                  idx === index ? { ...img, isGenerating: false } : img
                ),
              }
            : bg
        )
      );
      // Resolve the sequential generation promise (direct mode doesn't use orchestrator callbacks)
      releaseJobWaiter(bgId, imageInfo.angle);
    }
  };

  // Sequential generation with range support. `forceRegenerate` re-runs slots that
  // already hold an image — used by the scoped regenerate from the sidebar (#596).
  const handleGenerateBackgroundsSequential = async (bgId: string, forceRegenerate = false) => {
    let background = backgrounds.find(b => b.id === bgId);
    if (!background || !background.images) return;

    // Plan and apply the per-angle prompts up front (#596) — these were two manual
    // buttons before. Planning needs a master reference; without one the cards keep
    // falling back to the generic prompt built in handleGenerateSingleView.
    let planned = background.plannedPrompts;
    const hasReference = !!(background.referenceImageBase64 || background.referenceImageUrl);
    if (hasReference && (!planned || planned.length === 0)) {
      planned = await handlePlanPrompts(bgId);
    }
    if (planned && planned.length > 0) {
      handleApplyPlannedPrompts(bgId, planned);
      background = backgroundsRef.current.find(b => b.id === bgId) ?? background;
    }

    // Reset stop flag and set sequential generation state
    stopGenerationRef.current[bgId] = false;
    setBackgrounds(prev => prev.map(b =>
      b.id === bgId ? { ...b, isSequentiallyGenerating: true } : b
    ));

    // Every active slot that still needs an image
    const indicesToGenerate: number[] = [];
    background.images.forEach((img, idx) => {
      // Skip deactivated frames
      if (img.isActive === false) return;

      // Skip if already has image, unless this is an explicit regeneration
      if (!forceRegenerate && (img.imageBase64 || img.imageUrl)) return;

      indicesToGenerate.push(idx);
    });

    // Generate images with max 3 concurrent in-flight jobs
    const MAX_CONCURRENT = 3;
    const inFlight = new Set<Promise<void>>();

    for (const idx of indicesToGenerate) {
      if (stopGenerationRef.current[bgId]) break;

      // Wait until a slot is free
      while (inFlight.size >= MAX_CONCURRENT) {
        await Promise.race(inFlight);
      }

      // Create a completion promise bridged from the Firestore callback
      const imageInfo = backgroundsRef.current.find(b => b.id === bgId)?.images[idx];
      if (!imageInfo) continue;
      const angleKey = `${bgId}-${imageInfo.angle}`;
      const p: Promise<void> = new Promise<void>((resolve) => {
        // Backstop for a job that never reaches a terminal Firestore status (worker
        // crash, dropped subscription). Without it the slot is held forever and the
        // whole batch stalls at MAX_CONCURRENT.
        let timer: ReturnType<typeof setTimeout> | undefined;
        const settle = () => {
          if (timer !== undefined) clearTimeout(timer);
          jobCompletionResolversRef.current.delete(angleKey);
          resolve();
        };
        jobCompletionResolversRef.current.set(angleKey, settle);
        timer = setTimeout(() => {
          console.warn(`[BgSheet] job timed out after ${JOB_COMPLETION_TIMEOUT_MS}ms:`, angleKey);
          setBackgrounds(prevBgs =>
            prevBgs.map(bg =>
              bg.id === bgId
                ? {
                    ...bg,
                    images: bg.images.map((img, i) =>
                      i === idx ? { ...img, isGenerating: false } : img
                    ),
                  }
                : bg
            )
          );
          settle();
        }, JOB_COMPLETION_TIMEOUT_MS);

        // The prompt is passed through: handleApplyPlannedPrompts' state update has
        // not landed yet, so the slot this reads would still look empty (#596).
        const suffix = parseInt(getShotSuffix(imageInfo.angle), 10);
        const plannedForSlot = planned && suffix >= 1 && suffix <= planned.length
          ? planned[suffix - 1]
          : undefined;
        // Guards a throw before either branch's own try — that would otherwise be an
        // unhandled rejection with the waiter still pending.
        handleGenerateSingleView(bgId, idx, forceRegenerate, imageInfo.prompt || plannedForSlot)
          .catch((e) => {
            console.error(`[BgSheet] generation threw for ${angleKey}:`, e);
            settle();
          });
      });
      inFlight.add(p);
      p.finally(() => inFlight.delete(p));
    }

    // Wait for remaining in-flight jobs to complete
    await Promise.all(inFlight);

    // Clear sequential generation state
    setBackgrounds(prev => prev.map(b =>
      b.id === bgId ? { ...b, isSequentiallyGenerating: false } : b
    ));
    setIsSaved(false);
  };

  // Stop sequential generation
  const handleStopGeneration = (bgId: string) => {
    stopGenerationRef.current[bgId] = true;
    setBackgrounds(prev => prev.map(b =>
      b.id === bgId ? { ...b, isSequentiallyGenerating: false } : b
    ));
  };

  // === Phase 7: Import/Export Handlers ===

  // CSV column mapping state
  const [csvColumnMapping, setCsvColumnMapping] = useState<CsvColumnMapping>(DEFAULT_CSV_COLUMN_MAPPING);
  const [csvPreviewData, setCsvPreviewData] = useState<{ headers: string[]; rows: string[][]; rawContent: string } | null>(null);
  const [showCsvMappingModal, setShowCsvMappingModal] = useState(false);

  // File input refs for import
  const csvImportRef = useRef<HTMLInputElement>(null);
  const jsonImportRef = useRef<HTMLInputElement>(null);

  // CSV Import handler - shows column mapping modal first
  const handleCsvImport = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = async (ev) => {
      const csvContent = ev.target?.result as string;
      const rows = parseCsvRows(csvContent);
      if (rows.length <= 1) {
        toast({
          variant: "destructive",
          title: t("bgsheet_import_failed"),
          description: t("bgsheet_no_data_found"),
        });
        return;
      }
      // Show mapping modal with preview
      setCsvPreviewData({ headers: rows[0], rows: rows.slice(1, 6), rawContent: csvContent });
      setCsvColumnMapping(DEFAULT_CSV_COLUMN_MAPPING);
      setShowCsvMappingModal(true);
    };
    reader.readAsText(file);
    e.target.value = "";
  }, [toast, t]);

  // CSV Import confirm - actually parses and imports after column mapping
  const handleCsvImportConfirm = useCallback(async () => {
    if (!csvPreviewData) return;
    setShowCsvMappingModal(false);

    const csvContent = csvPreviewData.rawContent;
    const importedData = parseCsvForImport(csvContent, csvColumnMapping);

      if (importedData.size === 0) {
        toast({
          variant: "destructive",
          title: t("bgsheet_import_failed"),
          description: t("bgsheet_no_data_found"),
        });
        return;
      }

      // Build updated backgrounds list. In multi-part projects, background names
      // repeat across tabs, so match names only inside the selected part.
      const existingBgNames = new Set(
        backgrounds
          .filter(bg => (bg.partIndex ?? 0) === selectedPartIndex)
          .map(bg => bg.name)
      );
      const updatedBackgrounds: Background[] = [];

      // Update existing backgrounds - update description and csvContext from CSV if better
      for (const bg of backgrounds) {
        const isSelectedPart = (bg.partIndex ?? 0) === selectedPartIndex;
        const csvBgData = isSelectedPart ? importedData.get(bg.name) : undefined;
        if (csvBgData) {
          updatedBackgrounds.push({
            ...bg,
            description: csvBgData.description || bg.description,
            images: bg.images.map(img => ({
              ...img,
              csvContext: csvBgData.csvContext || img.csvContext || "",
            })),
          });
        } else {
          updatedBackgrounds.push(bg);
        }
      }

      // Create new backgrounds from CSV that don't exist yet (always 9 standard angles)
      for (const [bgName, csvBgData] of importedData) {
        if (!existingBgNames.has(bgName)) {
          const newBg: Background = {
            id: `bg-${Date.now()}-${Math.random().toString(36).slice(2)}`,
            name: csvBgData.name,
            description: csvBgData.description,
            partIndex: selectedPartIndex,
            images: BACKGROUND_ANGLES.map(angle => ({
              angle,
              prompt: "",
              imageBase64: "",
              imageUrl: undefined,
              isGenerating: false,
              isActive: true,
              csvContext: csvBgData.csvContext || "",
            })),
          };
          updatedBackgrounds.push(newBg);
        }
      }

      setBackgrounds(updatedBackgrounds);

      // Persist to Firestore immediately so backgrounds survive refresh
      if (currentProjectId) {
        try {
          for (const bg of updatedBackgrounds) {
            if ((bg.partIndex ?? 0) !== selectedPartIndex) continue;
            await saveBackgroundWithId(currentProjectId, bg.id, {
              name: bg.name,
              description: bg.description,
              angles: bg.images.map(img => ({
                angle: img.angle,
                prompt: img.prompt || "",
                imageRef: img.imageUrl || "",
              })),
              partIndex: bg.partIndex ?? 0,
              locationNumber: bg.locationNumber,
              referenceImageRef: bg.referenceImageUrl?.split("?")[0],
              referenceAnalysis: bg.referenceAnalysis,
              plannedPrompts: bg.plannedPrompts,
            });
          }

          // Update context state so it hydrates on refresh
          const metadata: BgSheetResultMetadata = {
            backgrounds: updatedBackgrounds.map(bg => ({
              id: bg.id,
              name: bg.name,
              description: bg.description,
              partIndex: bg.partIndex ?? 0,
              locationNumber: bg.locationNumber,
              images: bg.images.map(img => ({
                angle: img.angle,
                prompt: img.prompt || "",
                imageId: img.imageUrl || "",
              })),
            })),
            styleKeyword,
            backgroundBasePrompt,
          };
          setBgSheetResult(metadata);
          setStageResult(6, metadata);
          setIsSaved(true);
        } catch (err) {
          console.error("Failed to save imported backgrounds to Firestore:", err);
          setIsSaved(false);
        }
      } else {
        setIsSaved(false);
      }

      toast({
        variant: "success",
        title: t("bgsheet_import_success"),
        description: `${importedData.size} ${t("bgsheet_backgrounds_imported")}`,
      });

    setCsvPreviewData(null);
  }, [toast, t, backgrounds, currentProjectId, styleKeyword, backgroundBasePrompt, setBgSheetResult, setStageResult, csvPreviewData, csvColumnMapping, selectedPartIndex]);

  // Dev-only mock loader (see mockPipeline.ts): "Import from Storyboard" needs a
  // real generated storyboard to detect backgrounds from, which the trailer's
  // "Set Up Characters" path never runs — so without this, Background stays
  // permanently empty in mock mode. Builds the same 9-angle shape directly
  // from MOCK_BACKGROUND_NAMES instead of parsing clip data.
  const handleLoadMockBackgrounds = useCallback(async () => {
    const newBackgrounds: Background[] = MOCK_BACKGROUND_NAMES.map((name, bgIdx) => ({
      id: `bg-${Date.now()}-${Math.random().toString(36).slice(2)}`,
      name,
      description: "Mock preview background — no real detection ran.",
      locationNumber: String(bgIdx + 1),
      partIndex: selectedPartIndex,
      images: BACKGROUND_ANGLES.map((angle, angleIdx) => ({
        angle,
        prompt: "",
        imageBase64: "",
        imageUrl: getMockImageUrl(bgIdx + angleIdx),
        isGenerating: false,
        isActive: true,
      })),
    }));

    const updatedBackgrounds = [
      ...backgrounds.filter(bg => (bg.partIndex ?? 0) !== selectedPartIndex),
      ...newBackgrounds,
    ];
    setBackgrounds(updatedBackgrounds);

    if (currentProjectId) {
      try {
        const existingBgs = await getBackgrounds(currentProjectId);
        for (const bg of existingBgs) {
          if ((bg.partIndex ?? 0) === selectedPartIndex) {
            await deleteBackground(currentProjectId, bg.id);
          }
        }
        for (const bg of newBackgrounds) {
          await saveBackgroundWithId(currentProjectId, bg.id, {
            name: bg.name,
            description: bg.description,
            locationNumber: bg.locationNumber,
            partIndex: selectedPartIndex,
            angles: bg.images.map(img => ({
              angle: img.angle,
              prompt: img.prompt || "",
              imageRef: img.imageUrl || "",
            })),
          });
        }

        const metadata: BgSheetResultMetadata = {
          backgrounds: updatedBackgrounds.map(bg => ({
            id: bg.id,
            name: bg.name,
            description: bg.description,
            partIndex: bg.partIndex ?? 0,
            locationNumber: bg.locationNumber,
            images: bg.images.map(img => ({
              angle: img.angle,
              prompt: img.prompt || "",
              imageId: img.imageUrl || "",
            })),
          })),
          styleKeyword,
          backgroundBasePrompt,
        };
        setBgSheetResult(metadata);
        setStageResult(6, metadata);
        setIsSaved(true);
      } catch (err) {
        console.error("Failed to save mock backgrounds to Firestore:", err);
        setIsSaved(false);
      }
    } else {
      setIsSaved(false);
    }

    toast({
      variant: "success",
      title: t("bgsheet_import_success"),
      description: `${newBackgrounds.length} ${t("bgsheet_backgrounds_imported")}`,
    });
  }, [selectedPartIndex, backgrounds, currentProjectId, styleKeyword, backgroundBasePrompt, setBgSheetResult, setStageResult, toast, t]);

  // Storyboard Import handler - imports backgrounds from storyboard data
  const handleImportFromStoryboard = useCallback(async () => {
    const scenes = getScenesForPart(selectedPartIndex);

    if (!scenes || scenes.length === 0) {
      toast({
        variant: "destructive",
        title: t("bgsheet_import_failed"),
        description: t("bgsheet_no_storyboard"),
      });
      return;
    }

    // Parse storyboard clips to extract background names and descriptions only
    const bgMap = new Map<string, { name: string; description: string; locationNumber: string }>();
    const bgOrder: string[] = [];

    for (const scene of scenes) {
      for (const clip of scene.clips) {
        const bgIdRaw = clip.backgroundId?.trim() || "";
        const bgPrompt = clip.backgroundPrompt?.trim() || "";

        if (!bgIdRaw) continue;

        // Extract background prefix (e.g., "1" from "1-1", "1-2")
        const match = bgIdRaw.match(/^(\d+)/);
        if (!match) continue;

        const bgPrefix = match[1];
        const bgName = `Background ${bgPrefix}`;

        if (!bgMap.has(bgName)) {
          // locationNumber is the slot key frames resolve against (#768) — keep
          // it on the sheet so a rename can't break the link.
          bgMap.set(bgName, { name: bgName, description: "", locationNumber: bgPrefix });
          bgOrder.push(bgName);
        }

        const bgData = bgMap.get(bgName)!;

        // Update description if we have a better one (longer)
        if (bgPrompt && bgPrompt.length > bgData.description.length) {
          bgData.description = bgPrompt;
        }
      }
    }

    if (bgMap.size === 0) {
      toast({
        variant: "destructive",
        title: t("bgsheet_import_failed"),
        description: t("bgsheet_no_backgrounds_found"),
      });
      return;
    }

    // Skip backgrounds already generated in a previous part (same name = same location)
    const prevPartBgNames = new Set(
      backgrounds
        .filter(bg => (bg.partIndex ?? 0) < selectedPartIndex)
        .map(bg => bg.name)
    );
    const filteredBgOrder = selectedPartIndex > 0
      ? bgOrder.filter(bgName => !prevPartBgNames.has(bgName))
      : bgOrder;

    // Create backgrounds with the 9 standard perspective angles
    const newBackgrounds: Background[] = filteredBgOrder.map(bgName => {
      const bgData = bgMap.get(bgName)!;
      return {
        id: `bg-${Date.now()}-${Math.random().toString(36).slice(2)}`,
        name: bgData.name,
        description: bgData.description,
        locationNumber: bgData.locationNumber,
        partIndex: selectedPartIndex,
        images: BACKGROUND_ANGLES.map(angle => ({
          angle,
          prompt: "",
          imageBase64: "",
          imageUrl: undefined,
          isGenerating: false,
          isActive: true,
        })),
      };
    });

    // Replace only this part's backgrounds in state, keeping other parts intact
    const updatedBackgrounds = [
      ...backgrounds.filter(bg => (bg.partIndex ?? 0) !== selectedPartIndex),
      ...newBackgrounds,
    ];
    setBackgrounds(updatedBackgrounds);

    // Persist to Firestore immediately so backgrounds survive refresh
    if (currentProjectId) {
      try {
        // Delete only the current part's old backgrounds to avoid duplicates
        const existingBgs = await getBackgrounds(currentProjectId);
        for (const bg of existingBgs) {
          if ((bg.partIndex ?? 0) === selectedPartIndex) {
            await deleteBackground(currentProjectId, bg.id);
          }
        }

        // Save each background to Firestore
        for (const bg of newBackgrounds) {
          await saveBackgroundWithId(currentProjectId, bg.id, {
            name: bg.name,
            description: bg.description,
            locationNumber: bg.locationNumber,
            partIndex: selectedPartIndex,
            angles: bg.images.map(img => ({
              angle: img.angle,
              prompt: img.prompt || "",
              imageRef: img.imageUrl || "",
            })),
          });
        }

        // Update context state so it hydrates on refresh
        const metadata: BgSheetResultMetadata = {
          backgrounds: updatedBackgrounds.map(bg => ({
            id: bg.id,
            name: bg.name,
            description: bg.description,
            partIndex: bg.partIndex ?? 0,
            locationNumber: bg.locationNumber,
            images: bg.images.map(img => ({
              angle: img.angle,
              prompt: img.prompt || "",
              imageId: img.imageUrl || "",
            })),
          })),
          styleKeyword,
          backgroundBasePrompt,
        };
        setBgSheetResult(metadata);
        setStageResult(6, metadata);
        setIsSaved(true);
      } catch (err) {
        console.error("Failed to save imported backgrounds to Firestore:", err);
        setIsSaved(false);
      }
    } else {
      setIsSaved(false);
    }

    const skippedCount = bgMap.size - filteredBgOrder.length;
    const skippedNote = skippedCount > 0 ? ` (${skippedCount}${t("bgsheet_skipped_previous_part")})` : "";
    toast({
      variant: "success",
      title: t("bgsheet_import_success"),
      description: `${newBackgrounds.length} ${t("bgsheet_backgrounds_imported")}${skippedNote}`,
    });
  }, [getScenesForPart, selectedPartIndex, toast, t, currentProjectId, styleKeyword, backgroundBasePrompt, setBgSheetResult, setStageResult, backgrounds]);

  // JSON Project Export handler
  const handleJsonExport = useCallback(() => {
    const projectData: BgSheetProjectExport = {
      version: "1.0",
      exportDate: new Date().toISOString(),
      styleKeyword,
      backgroundBasePrompt,
      backgrounds: backgrounds.map(bg => ({
        id: bg.id,
        name: bg.name,
        description: bg.description,
        plannedPrompts: bg.plannedPrompts,
        referenceAnalysis: bg.referenceAnalysis,
        images: bg.images.map(img => ({
          angle: img.angle,
          prompt: img.prompt,
          isActive: img.isActive !== false,
          csvContext: img.csvContext,
          hasImage: !!(img.imageBase64 || img.imageUrl),
        })),
      })),
    };

    const jsonStr = JSON.stringify(projectData, null, 2);
    const blob = new Blob([jsonStr], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `bgsheet_project_${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    toast({
      variant: "success",
      title: t("bgsheet_export_success"),
      description: t("bgsheet_project_exported"),
    });
  }, [backgrounds, styleKeyword, backgroundBasePrompt, toast, t]);

  // JSON Project Import handler
  const handleJsonImport = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        const jsonContent = ev.target?.result as string;
        const projectData: BgSheetProjectExport = JSON.parse(jsonContent);

        // Validate structure
        if (!projectData.backgrounds || !Array.isArray(projectData.backgrounds)) {
          throw new Error("Invalid project file format");
        }

        // Import settings
        if (projectData.styleKeyword) setStyleKeyword(projectData.styleKeyword);
        if (projectData.backgroundBasePrompt) setBackgroundBasePrompt(projectData.backgroundBasePrompt);

        // Import backgrounds
        const importedBackgrounds: Background[] = projectData.backgrounds.map(bg => ({
          id: bg.id || `bg-${Date.now()}-${Math.random().toString(36).slice(2)}`,
          name: bg.name,
          description: bg.description,
          plannedPrompts: bg.plannedPrompts,
          referenceAnalysis: bg.referenceAnalysis as ReferenceAnalysis | undefined,
          images: bg.images.map(img => ({
            angle: img.angle,
            prompt: img.prompt,
            imageBase64: "",
            imageUrl: undefined,
            isGenerating: false,
            isActive: img.isActive !== false,
            csvContext: img.csvContext,
          })),
        }));

        const taggedImported = importedBackgrounds.map(bg => ({ ...bg, partIndex: selectedPartIndex }));
        setBackgrounds(prev => [
          ...prev.filter(bg => (bg.partIndex ?? 0) !== selectedPartIndex),
          ...taggedImported,
        ]);
        setIsSaved(false);

        toast({
          variant: "success",
          title: t("bgsheet_import_success"),
          description: `${importedBackgrounds.length} ${t("bgsheet_backgrounds_imported")}`,
        });
      } catch (err) {
        console.error("JSON import error:", err);
        toast({
          variant: "destructive",
          title: t("bgsheet_import_failed"),
          description: t("bgsheet_invalid_json"),
        });
      }
    };
    reader.readAsText(file);
    e.target.value = ""; // Reset input
  }, [toast, t, selectedPartIndex]);

  // ZIP Download handler - downloads images from the currently selected part
  // Per-card download (#596): zips one background's master reference plus every
  // generated view, mirroring the download icon in the STEP4 card header.
  const handleDownloadBackground = useCallback(async (bg: Background) => {
    const zip = new JSZip();
    const safeName = bg.name.replace(/[^a-z0-9-]/gi, "_").toLowerCase();
    let fileCount = 0;

    const addImage = async (filename: string, base64?: string, url?: string) => {
      if (base64) {
        zip.file(filename, base64, { base64: true });
        fileCount += 1;
        return;
      }
      if (!url) return;
      try {
        const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(url.split("?")[0])}`;
        const response = await fetch(proxyUrl);
        if (!response.ok) return;
        zip.file(filename, await response.blob());
        fileCount += 1;
      } catch (err) {
        console.error("[BgSheet] failed to fetch image for zip", filename, err);
      }
    };

    await addImage(`${safeName}_ref.jpg`, bg.referenceImageBase64, bg.referenceImageUrl);
    for (let idx = 0; idx < (bg.images?.length ?? 0); idx += 1) {
      const img = bg.images[idx];
      if (!img.imageBase64 && !img.imageUrl) continue;
      await addImage(`${safeName}_${idx + 1}.jpg`, img.imageBase64, img.imageUrl);
    }

    if (fileCount === 0) {
      toast({
        variant: "destructive",
        title: t("bgsheet_no_images"),
      });
      return;
    }

    const content = await zip.generateAsync({ type: "blob" });
    saveAs(content, `${safeName}.zip`);
  }, [toast, t]);

  const handleZipDownload = useCallback(async () => {
    setIsZipping(true);
    try {
    const zip = new JSZip();
    let imageCount = 0;

    // Download only the currently displayed part's backgrounds.
    const sortedBgs = [...displayedBackgrounds].sort((a, b) =>
      a.name.localeCompare(b.name, undefined, { numeric: true })
    );

    for (const [bgIdx, bg] of sortedBgs.entries()) {
      // Create folder for each background
      const folderName = bg.name.replace(/[^a-z0-9-]/gi, "_").toLowerCase();
      const folder = zip.folder(folderName);
      const bgNum = getBackgroundSlotNumber(bg, bgIdx);

      for (const img of bg.images) {
        // Skip deactivated frames
        if (img.isActive === false) continue;

        const angleNum = BACKGROUND_ANGLES.indexOf(img.angle) + 1;
        const fileName = `${bgNum}-${angleNum}.jpg`;

        if (img.imageBase64) {
          // Add base64 image to zip
          folder?.file(fileName, img.imageBase64, { base64: true });
          imageCount++;
        } else if (img.imageUrl) {
          // For S3/CloudFront URLs, fetch via proxy to bypass CORS
          try {
            const proxyResponse = await fetch(`/api/image-proxy?url=${encodeURIComponent(img.imageUrl)}`);
            if (proxyResponse.ok) {
              const { base64 } = await proxyResponse.json();
              folder?.file(fileName, base64, { base64: true });
              imageCount++;
            }
          } catch (err) {
            console.error(`Failed to fetch image for ${bg.name}/${img.angle}:`, err);
          }
        }
      }
    }

    if (imageCount === 0) {
      toast({
        variant: "destructive",
        title: t("bgsheet_no_images"),
        description: t("bgsheet_no_images_to_download"),
      });
      return;
    }

    // Generate and download ZIP
    const content = await zip.generateAsync({ type: "blob" });
    saveAs(content, `bgsheet_part_${selectedPartIndex + 1}_images_${new Date().toISOString().slice(0, 10)}.zip`);

    toast({
      variant: "success",
      title: t("bgsheet_download_success"),
      description: `${imageCount} ${t("bgsheet_images_in_zip")}`,
    });
    } finally {
      setIsZipping(false);
    }
  }, [displayedBackgrounds, selectedPartIndex, toast, t]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold mb-2">{t("bgsheet_title")}</h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm">
          {t("bgsheet_subtitle")}
        </p>
      </div>

      {/* Loading State */}
      {isLoadingData && (
        <div className="flex flex-col items-center justify-center space-y-4 py-12">
          <div className="animate-spin rounded-full h-10 w-10 border-t-4 border-b-4 border-[#619CD1]"></div>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {t("bgsheet_loading")}
          </p>
        </div>
      )}

      {/* Global Configuration */}
      {false && !isLoadingData && (
      <div className="p-4 bg-gray-100 dark:bg-gray-700 rounded-lg space-y-4">
        <h3 className="text-sm font-bold text-gray-700 dark:text-gray-300 flex items-center gap-2">
          <span className="w-1 h-4 bg-[#619CD1] rounded-full"></span>
          {t("bgsheet_global_config")}
        </h3>

        <div>
          <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-1">
            {t("bgsheet_base_prompt")}
          </label>
          <textarea
            value={backgroundBasePrompt}
            onChange={(e) => {
              setBackgroundBasePrompt(e.target.value);
              setIsSaved(false);
            }}
            rows={2}
            className="w-full bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-md p-2 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none text-sm resize-none"
            placeholder={t("bgsheet_base_prompt_placeholder")}
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-1">
            {t("bgsheet_style_keywords")}
          </label>
          <input
            type="text"
            value={styleKeyword}
            onChange={(e) => {
              setStyleKeyword(e.target.value);
              setIsSaved(false);
            }}
            placeholder={t("bgsheet_style_placeholder")}
            className="w-full bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-md p-2 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none text-sm"
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-1">
            {t("bgsheet_reference_image")}
          </label>
          <label className="w-full cursor-pointer bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-lg p-2 flex items-center justify-center transition duration-200 group">
            <ImageIcon className="w-5 h-5 text-gray-400 group-hover:text-gray-600 dark:group-hover:text-gray-300" />
            <span className="ml-2 text-gray-500 dark:text-gray-400 group-hover:text-gray-700 dark:group-hover:text-gray-300 truncate text-sm">
              {referenceImageName || t("bgsheet_upload_optional")}
            </span>
            <input
              type="file"
              accept="image/*"
              onChange={handleReferenceImageChange}
              className="hidden"
            />
          </label>
        </div>
      </div>
      )}

      {/* Text Preview from Stage 1 */}
      {!isLoadingData && (originalText ? (
        <div className="p-4 bg-gray-100 dark:bg-gray-700 rounded-lg">
          <div className="flex justify-between items-center mb-2">
            <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
              {fileName}
            </span>
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {originalText.length.toLocaleString()} {t("chars")}
            </span>
          </div>
          <div className="max-h-24 overflow-y-auto scrollbar-hide">
            <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
              {originalText.slice(0, 300)}
              {originalText.length > 300 && "..."}
            </pre>
          </div>
        </div>
      ) : (
        <div className="p-4 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
          <p className="text-sm text-yellow-700 dark:text-yellow-400">
            {t("storysplitter_upload_file_first")}
          </p>
        </div>
      ))}

      {/* Part selector - always visible when multiple parts exist */}
      {!isLoadingData && storyPartIndices.length > 1 && (
        <div className="flex items-center gap-2">
          <span className="text-xs text-gray-400 dark:text-gray-500">{t("storysplitter_part")}:</span>
          <div className="flex gap-1">
            {storyPartIndices.map((partIdx) => (
              <Button
                key={partIdx}
                variant="ghost"
                onClick={() => { setSelectedPartIndex(partIdx); setActiveBgPartIndex(partIdx); }}
                className={`h-auto px-3 py-1.5 rounded-md text-sm font-medium ${
                  selectedPartIndex === partIdx
                    ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                    : "text-gray-400 hover:text-[#E8E8E8] hover:bg-transparent"
                }`}
              >
                {partIdx + 1}
              </Button>
            ))}
          </div>
        </div>
      )}

      {/* Import from Storyboard & Import Options - only show when no results */}
      {!isLoadingData && !isAnalyzing && displayedBackgrounds.length === 0 && (
        <div className="flex flex-col items-center gap-3">
          {/* Primary: Import from Storyboard */}
          <Button
            onClick={() => (isMockPipelineEnabled() ? void handleLoadMockBackgrounds() : handleImportFromStoryboard())}
            disabled={!isMockPipelineEnabled() && generatedPartIndices.length === 0}
            className="h-auto rounded-full px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-gray-400 font-medium flex items-center justify-center gap-2"
          >
            <Sparkles className="w-5 h-5" />
            {t("bgsheet_import_storyboard")}
          </Button>
          {!isMockPipelineEnabled() && generatedPartIndices.length === 0 && (
            <p className="text-xs text-gray-400 dark:text-gray-500">
              {t("bgsheet_no_storyboard_hint")}
            </p>
          )}
          <div className="flex gap-2">
            <span className="text-xs text-gray-400 dark:text-gray-500 self-center">
              {t("bgsheet_or_import")}
            </span>
            {/* CSV Import */}
            <label className="cursor-pointer">
              <div className="flex items-center gap-1.5 bg-gray-500 hover:bg-gray-600 text-white font-medium px-3 py-1.5 rounded-lg transition-colors text-xs">
                <FileUp className="w-3.5 h-3.5" />
                <span>{t("bgsheet_import_csv")}</span>
              </div>
              <input
                ref={csvImportRef}
                type="file"
                accept=".csv"
                onChange={handleCsvImport}
                className="hidden"
              />
            </label>
            {/* JSON Import */}
            <label className="cursor-pointer">
              <div className="flex items-center gap-1.5 bg-blue-500 hover:bg-blue-600 text-white font-medium px-3 py-1.5 rounded-lg transition-colors text-xs">
                <FileUp className="w-3.5 h-3.5" />
                <span>{t("bgsheet_import_json")}</span>
              </div>
              <input
                ref={jsonImportRef}
                type="file"
                accept=".json"
                onChange={handleJsonImport}
                className="hidden"
              />
            </label>
          </div>
        </div>
      )}

      {/* Error Display */}
      {!isLoadingData && error && (
        <div
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg"
          role="alert"
        >
          <strong className="font-bold">{t("storysplitter_error")} </strong>
          <span>{error}</span>
        </div>
      )}

      {/* Loader */}
      {!isLoadingData && isAnalyzing && <Loader t={t} onCancel={cancelBgSheetAnalysis} />}

      {/* Results */}
      {!isLoadingData && displayedBackgrounds.length > 0 && !isAnalyzing && (
        <div className="space-y-4 relative">
          {/* Detected-background sidebar (#596). Expanded it overlays the sheet, so the
              two share a positioning context; collapsed, the sheet reserves the rail's
              width instead. */}
          <BgDetectionPanel
            backgrounds={displayedBackgrounds.map((bg) => ({
              id: bg.id,
              name: bg.name,
              generatedCount: bg.images?.filter((img) => img.imageBase64 || img.imageUrl).length ?? 0,
              totalCount: bg.images?.length || BACKGROUND_ANGLES.length,
              hasReference: hasGenerationAnchor(bg),
            }))}
            onGenerateSelected={(ids) => handleGenerateAll(ids)}
            onAddBackground={handleAddBackground}
            onRemoveBackground={handleRemoveBackground}
            isGenerating={displayedBackgrounds.some((bg) => bg.isSequentiallyGenerating)}
            isCollapsed={isBgSidebarCollapsed}
            onToggleCollapse={setIsBgSidebarCollapsed}
          />

          <div className={`space-y-4 ${isBgSidebarCollapsed ? "pl-12" : ""}`}>
          {/* Results Header */}
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-2">
            <div className="flex items-center gap-3">
              <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
                <span className="w-1 h-5 bg-[#619CD1] rounded-full"></span>
                {t("bgsheet_backgrounds")} ({displayedBackgrounds.length})
              </h3>
              <span className="text-xs text-gray-500 dark:text-gray-400 bg-gray-200 dark:bg-gray-600 px-2 py-1 rounded">
                {totalActiveFrames} {t("bgsheet_active_frames")}
              </span>
            </div>
            <div className="flex gap-2 flex-wrap">
              <Button
                onClick={handleSave}
                disabled={isSaved || isSaving}
                className={`h-auto rounded-full flex items-center gap-2 px-3 py-1.5 font-medium text-sm ${
                  isSaved
                    ? "bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 hover:bg-green-100"
                    : isSaving
                    ? "bg-[#619CD1]/70 cursor-wait"
                    : "bg-[#619CD1] hover:bg-[#4A84BA]"
                }`}
              >
                {isSaving ? (
                  <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                ) : (
                  <Save className="w-4 h-4" />
                )}
                <span>{isSaving ? t("bgsheet_saving") : isSaved ? t("bgsheet_saved") : t("bgsheet_save")}</span>
              </Button>
              <Button
                onClick={() => handleGenerateAll()}
                disabled={isAnalyzing}
                className="h-auto rounded-full flex items-center gap-2 px-3 py-1.5 bg-[#619CD1] hover:bg-[#4A84BA] font-medium text-sm disabled:opacity-50"
              >
                <Sparkles className="w-4 h-4" />
                <span>{t("bgsheet_generate_all")}</span>
              </Button>
              {/* Export dropdown (CSV / JSON) */}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="secondary" className="h-auto rounded-full flex items-center gap-2 bg-gray-600 hover:bg-gray-700 text-white font-medium px-3 py-1.5 text-sm">
                    <FileDown className="w-4 h-4" />
                    <span>{t("bgsheet_export")}</span>
                    <ChevronDown className="w-3.5 h-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  <DropdownMenuItem onClick={() => exportToCSV(backgrounds)}>
                    <FileDown className="w-4 h-4" />
                    <span>{t("bgsheet_export_csv")}</span>
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={handleJsonExport}>
                    <FileJson className="w-4 h-4" />
                    <span>{t("bgsheet_export_json")}</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              {/* ZIP Download */}
              <Button
                onClick={handleZipDownload}
                disabled={totalDownloadableFrames === 0 || isZipping}
                className="h-auto rounded-full flex items-center gap-2 bg-[#619CD1] hover:bg-[#4A84BA] font-medium px-3 py-1.5 text-sm disabled:opacity-50"
              >
                {isZipping ? <Loader2 className="w-4 h-4 animate-spin" /> : <Package className="w-4 h-4" />}
                <span>{t("bgsheet_download_zip")}</span>
                <span className="bg-white/20 text-white text-[10px] font-bold px-1.5 py-0.5 rounded-full min-w-[20px] text-center">
                  {totalDownloadableFrames}/{totalActiveFrames}
                </span>
              </Button>
              {false && (
              <button
                onClick={async () => {
                  // Debug: show how many images are detected per background in this part
                  console.log("[BgSheet] pushBgsToAssets: part", selectedPartIndex);
                  displayedBackgrounds.forEach(bg => {
                    const localImages = bg.images.filter(i => i.imageUrl || i.imageBase64);
                    console.log(
                      "[BgSheet] bg",
                      { id: bg.id, name: bg.name, partIndex: bg.partIndex ?? 0 },
                      { localImageCount: localImages.length }
                    );
                  });
                  setIsPushingBgsToAssets(true);
                  try {
                    await pushBgsToAssets(selectedPartIndex);
                  } finally {
                    setIsPushingBgsToAssets(false);
                  }
                }}
                disabled={isPushingBgsToAssets || displayedBackgrounds.reduce((count, bg) => count + bg.images.filter(i => i.imageUrl || i.imageBase64).length, 0) === 0}
                className="px-3 py-1.5 bg-teal-700 hover:bg-teal-600 disabled:bg-gray-800 disabled:text-gray-600 text-white border border-teal-600 disabled:border-gray-700 rounded-lg text-sm font-bold transition-colors flex items-center gap-2"
                title={t("bgsheet_push_to_assets_title")}
              >
                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-4 h-4">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M9 8.25H7.5a2.25 2.25 0 0 0-2.25 2.25v9a2.25 2.25 0 0 0 2.25 2.25h9a2.25 2.25 0 0 0 2.25-2.25v-9a2.25 2.25 0 0 0-2.25-2.25H15m0-3-3-3m0 0-3 3m3-3V15" />
                </svg>
                {isPushingBgsToAssets ? t("bgsheet_pushing") : `${t("bgsheet_push_to_assets")} (${displayedBackgrounds.reduce((count, bg) => count + bg.images.filter(i => i.imageUrl || i.imageBase64).length, 0)})`}
              </button>
              )}
              <Button
                onClick={() => {
                  setBackgrounds(prev => prev.filter(bg => (bg.partIndex ?? 0) !== selectedPartIndex));
                  if (generatedPartIndices.length <= 1) clearBgSheetAnalysis();
                }}
                className="h-auto rounded-full flex items-center gap-2 bg-red-600 hover:bg-red-700 font-medium px-3 py-1.5 text-sm"
              >
                <Trash2 className="w-4 h-4" />
              </Button>
            </div>
          </div>

          {/* Background Cards */}
          <div className="space-y-6 max-h-[100vh] overflow-y-auto pr-1 scrollbar-hide">
            {[...displayedBackgrounds].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map((bg, bgSortedIndex) => (
              <Card
                key={bg.id}
                className="bg-gray-100 dark:bg-gray-700 rounded-lg p-4 space-y-4 border-0"
              >
                {isBackgroundStale(bg.id) && (
                  <div className="flex">
                    <GlossaryStaleBadge />
                  </div>
                )}

                {bg.isReusable && bg.matchedLocationId && (
                  <div className="flex items-center gap-2 px-3 py-1.5 bg-green-500/10 text-green-600 dark:text-green-400 rounded-lg border border-green-500/20 text-xs font-medium">
                    <span>✓</span>
                    <span>
                      {t("bgsheet_reusable_detected")} ({bg.matchedLocationId})
                    </span>
                  </div>
                )}

                {/* Card header (#596): name, the collapsible 시각적 설명 field, and the
                    card's own download / delete actions, per the STEP4 mockup. */}
                <div className="flex items-start gap-3">
                  <div className="flex items-center gap-1.5 shrink-0 pt-0.5">
                    <span className="text-[#619CD1] text-sm leading-none">★</span>
                    <Input
                      type="text"
                      value={bg.name}
                      onChange={(e) => updateBackground(bg.id, "name", e.target.value)}
                      className="w-40 h-auto bg-transparent px-1 py-0.5 !text-base font-bold text-gray-900 dark:text-gray-100 rounded border-0 focus-visible:ring-1 focus-visible:ring-[#619CD1]"
                    />
                  </div>
                  <div className="flex-1 min-w-0">
                    {(() => {
                      // The description is machine-authored English. In Korean
                      // it is rendered for reading (#804) and edited as Korean,
                      // round-tripping back to English on blur (#803).
                      const descriptionRendering = readTranslation.active
                        ? readTranslation.getDisplay(bg.description, bg.descriptionSourceKo)
                        : null;
                      return (
                        <EditableField
                          label={t("bgsheet_visual_description")}
                          value={bg.description}
                          onChange={(v) => updateBackground(bg.id, "description", v)}
                          onBlur={() => void commitDescriptionTranslation(bg.id)}
                          collapsible
                          defaultCollapsed
                          reading={
                            descriptionRendering
                              ? {
                                  text: descriptionRendering.text,
                                  isLoading: descriptionRendering.isLoading,
                                  onCommitKo: (koText) => void commitDescriptionKo(bg.id, koText),
                                  registerNode: (el) =>
                                    readTranslation.registerNode(el, bg.description, "image"),
                                }
                              : undefined
                          }
                          translationBadge={
                            bg.descriptionSourceKo ? (
                              <TranslationBadge
                                sourceKo={bg.descriptionSourceKo}
                                onKeepKorean={() => keepKoreanDescription(bg.id)}
                              />
                            ) : descriptionRendering?.isTranslated ? (
                              <PromptReadingBadge englishText={bg.description} />
                            ) : undefined
                          }
                        />
                      );
                    })()}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Button
                      variant="secondary"
                      onClick={() => handleDownloadBackground(bg)}
                      className="h-auto flex items-center justify-center w-9 h-8 rounded-lg bg-gray-200 dark:bg-gray-600 hover:bg-gray-300 dark:hover:bg-gray-500 text-gray-600 dark:text-gray-200"
                      title={t("bgsheet_download_background")}
                    >
                      <Download className="w-4 h-4" />
                    </Button>
                    <Button
                      onClick={() => handleRemoveBackground(bg.id)}
                      className="h-auto flex items-center justify-center w-9 h-8 rounded-lg bg-red-600 hover:bg-red-700"
                      title={t("bgsheet_delete_background")}
                    >
                      <Trash2 className="w-4 h-4" />
                    </Button>
                  </div>
                </div>

                {/* Two-column body: master reference on the left, 참조 뷰 grid on the
                    right (#596). */}
                <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,34%)_minmax(0,1fr)] gap-4 items-start">

                {/* Master Reference Panel */}
                <div className="bg-white dark:bg-gray-800 rounded-lg p-3 border border-gray-200 dark:border-gray-600">
                  <div className="flex items-center justify-between mb-2">
                    <div className="flex items-center gap-1.5">
                      <h4 className="text-xs font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                        {t("bgsheet_master_reference")}
                      </h4>
                      {(bg.referenceImageBase64 || bg.referenceImageUrl) && (
                        <Button
                          variant="ghost"
                          onClick={() => {
                            const filename = `${bg.name.replace(/[^a-z0-9-]/gi, "_").toLowerCase()}_ref.jpg`;
                            if (bg.referenceImageBase64) {
                              downloadImage(bg.referenceImageBase64, filename);
                            } else if (bg.referenceImageUrl) {
                              downloadImageFromUrl(bg.referenceImageUrl, filename);
                            }
                          }}
                          className="h-auto p-0.5 text-gray-400 hover:text-[#E8E8E8] hover:bg-transparent"
                          title={t("bgsheet_download_reference")}
                        >
                          <Download className="w-3.5 h-3.5" />
                        </Button>
                      )}
                    </div>
                    {(bg.referenceImageBase64 || bg.referenceImageUrl) && (
                      <Button
                        variant="ghost"
                        onClick={() => handleRemoveReference(bg.id)}
                        className="h-auto p-1 text-gray-400 hover:text-red-500 hover:bg-transparent"
                        title={t("bgsheet_remove_reference")}
                      >
                        <X className="w-4 h-4" />
                      </Button>
                    )}
                  </div>

                  {(bg.referenceImageBase64 || bg.referenceImageUrl) ? (
                    <div className="flex flex-col gap-4">
                      {/* Reference image. The remix row moved to the card footer (#596). */}
                      <div className="flex flex-col gap-2">
                        <div className="relative aspect-video rounded-lg overflow-hidden border border-gray-200 dark:border-gray-600">
                          <img
                            src={bg.referenceImageBase64 ? `data:image/jpeg;base64,${bg.referenceImageBase64}` : bg.referenceImageUrl}
                            alt={t("bgsheet_master_reference")}
                            className="w-full h-full object-cover"
                          />
                        </div>
                        <Button
                          variant="outline"
                          onClick={() => handleGenerateMasterRef(bg.id)}
                          disabled={isGeneratingMaster[bg.id] || isRemixingMaster[bg.id]}
                          className="h-auto w-full flex items-center justify-center gap-1.5 px-2 py-2 bg-[#619CD1]/10 hover:bg-[#619CD1]/20 text-[#619CD1] border-[#619CD1]/20 disabled:opacity-50"
                        >
                          {isGeneratingMaster[bg.id] ? (
                            <div className="w-3 h-3 border-2 border-[#619CD1]/30 border-t-[#619CD1] rounded-full animate-spin" />
                          ) : (
                            <Sparkles className="w-3 h-3" />
                          )}
                          <span className="text-xs font-medium">
                            {/* A master reference exists, so this run replaces it (#596). */}
                            {t("bgsheet_regenerate_reference")}
                          </span>
                        </Button>
                      </div>

                    </div>
                  ) : (
                    /* Empty state: a click-to-upload dropzone above the generate
                       button, per the STEP4 mockup (#596). */
                    <div className="flex flex-col gap-2">
                      <label className="cursor-pointer">
                        <div className="flex flex-col items-center justify-center gap-2 aspect-video rounded-lg border border-dashed border-gray-300 dark:border-gray-500 bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors">
                          <Upload className="w-8 h-8 text-gray-400 dark:text-gray-500" />
                          <span className="text-xs text-gray-600 dark:text-gray-400">
                            {t("bgsheet_upload_reference")}
                          </span>
                        </div>
                        <input
                          type="file"
                          accept="image/*"
                          onChange={(e) => handleUploadReference(bg.id, e)}
                          className="hidden"
                        />
                      </label>

                      {/* Generate Reference Button */}
                      <Button
                        variant="outline"
                        onClick={() => handleGenerateMasterRef(bg.id)}
                        disabled={isGeneratingMaster[bg.id]}
                        className="h-auto w-full flex items-center justify-center gap-2 px-3 py-2 bg-[#619CD1]/10 hover:bg-[#619CD1]/20 text-[#619CD1] border-[#619CD1]/20 disabled:opacity-50"
                      >
                        {isGeneratingMaster[bg.id] ? (
                          <div className="w-4 h-4 border-2 border-[#619CD1]/30 border-t-[#619CD1] rounded-full animate-spin" />
                        ) : (
                          <Sparkles className="w-4 h-4" />
                        )}
                        <span className="text-xs font-medium">
                          {t("bgsheet_generate_reference")}
                        </span>
                      </Button>
                    </div>
                  )}
                </div>

                {/* Right column: 참조 뷰 header, its controls, and the view grid (#596) */}
                <div className="space-y-3">

                {/* Generation Controls */}
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div className="flex items-center gap-2">
                    <h4 className="text-sm font-bold text-gray-700 dark:text-gray-200">
                      {t("bgsheet_reference_views")}
                    </h4>
                    {/* 전체 생성 — the mockup's primary per-card action (#596) */}
                    {!bg.isReusable && !bg.isSequentiallyGenerating && (
                      <Button
                        onClick={() => handleGenerateBackgroundsSequential(bg.id)}
                        className="h-auto text-[11px] bg-[#619CD1] hover:bg-[#4A84BA] px-3 py-1 rounded-md font-medium"
                      >
                        {t("bgsheet_generate_all_views")}
                      </Button>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    {/* Clear Images Button */}
                    {bg.images.some(img => img.imageBase64 || img.imageUrl) && (
                      <Button
                        variant="outline"
                        onClick={() => handleClearPanelImages(bg.id)}
                        className="h-auto text-xs bg-gray-500/10 text-gray-400 px-3 py-1 rounded-full border-gray-500/20 hover:bg-red-500/10 hover:text-red-400 hover:border-red-500/20"
                        title={t("bgsheet_clear_panel_images")}
                      >
                        {t("bgsheet_clear_images")}
                      </Button>
                    )}
                    {/* Stop — the start half of this pair is now the 전체 생성 button
                        next to the 참조 뷰 heading (#596). */}
                    {!bg.isReusable && bg.isSequentiallyGenerating && (
                      <Button
                        onClick={() => handleStopGeneration(bg.id)}
                        className="h-auto text-xs bg-red-600 hover:bg-red-600 px-3 py-1 rounded-full font-bold animate-pulse"
                      >
                        {t("bgsheet_stop")}
                      </Button>
                    )}
                    {/* Legacy generate all views button */}
                    {/* <button
                      onClick={() => handleGenerateBackgroundSheet(bg.id)}
                      className="text-xs bg-[#619CD1]/10 text-[#619CD1] px-3 py-1 rounded-full hover:bg-[#619CD1]/20 border border-[#619CD1]/20 transition-colors"
                    >
                      {t("bgsheet_generate_all_views")}
                    </button> */}
                  </div>
                </div>

                {/* Image Grid — 5 across, so the 9 angles land as 5 + 4 like the
                    STEP4 mockup (#596). */}
                <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-3">
                  {(bg.images && bg.images.length > 0 ? bg.images : BACKGROUND_ANGLES.map((angle) => ({
                    angle,
                    prompt: "",
                    imageBase64: "",
                    imageUrl: undefined,
                    isGenerating: false,
                    isActive: true,
                    isPromptOpen: false,
                    csvContext: "",
                  }))).map((img, idx) => {
                    const hasImage = img.imageBase64 || img.imageUrl;
                    const imageSrc = img.imageBase64
                      ? `data:image/jpeg;base64,${img.imageBase64}`
                      : img.imageUrl;
                    const isActive = img.isActive !== false;
                    const standardAngleIndex = BACKGROUND_ANGLES.indexOf(img.angle);
                    const slotLabel = standardAngleIndex >= 0
                      ? `${getBackgroundSlotNumber(bg, bgSortedIndex)}-${standardAngleIndex + 1}`
                      : img.angle;

                    return (
                      <div
                        key={idx}
                        className={`flex flex-col gap-1 rounded-lg border border-transparent p-1 transition-all ${!isActive ? "opacity-40 grayscale" : ""}`}
                      >
                        {/* Image Container */}
                        <div
                          className="group relative bg-gray-200 dark:bg-gray-800 rounded-lg overflow-hidden border border-gray-300 dark:border-gray-600 aspect-video"
                        >
                          {hasImage ? (
                            <>
                              {/* Clicking the image opens the prompt popup for this
                                  slot (#596). The hover overlay sits above it, so its
                                  own buttons still win the click. */}
                              <img
                                src={imageSrc}
                                alt={img.angle}
                                onClick={() => setPromptModalTarget({ bgId: bg.id, imageIndex: idx })}
                                className="w-full h-full object-cover cursor-pointer"
                              />
                              {/* Hover overlay for edit/download/set-as-ref */}
                              {!img.isGenerating && (
                                <div className="absolute inset-0 bg-black/60 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center gap-2 backdrop-blur-sm">
                                  {(img.imageBase64 || img.imageUrl) && (
                                    <Button
                                      variant="ghost"
                                      onClick={() => {
                                        const filename = `${slotLabel}.jpg`;
                                        if (img.imageBase64) {
                                          downloadImage(img.imageBase64, filename);
                                        } else if (img.imageUrl) {
                                          downloadImageFromUrl(img.imageUrl, filename);
                                        }
                                      }}
                                      className="h-auto p-1.5 bg-white/10 hover:bg-white/20 rounded-full text-white"
                                      title={t("download")}
                                    >
                                      <Download className="w-4 h-4" />
                                    </Button>
                                  )}
                                  {(img.imageBase64 || img.imageUrl) && (
                                    <Button
                                      variant="ghost"
                                      onClick={() => handleSetGeneratedAsRef(bg.id, img.imageBase64, img.imageUrl)}
                                      className="h-auto p-1.5 bg-white/10 hover:bg-white/20 rounded-full text-white"
                                      title={t("bgsheet_set_as_reference")}
                                    >
                                      <ImageIcon className="w-4 h-4" />
                                    </Button>
                                  )}
                                  <Button
                                    onClick={() =>
                                      handleEditImage(bg.id, idx, img.imageBase64 || img.imageUrl || "")
                                    }
                                    className="h-auto p-1.5 bg-[#619CD1] hover:bg-[#4A84BA] rounded-full shadow-lg"
                                    title={t("edit")}
                                  >
                                    <Pencil className="w-3 h-3" />
                                  </Button>
                                </div>
                              )}
                              {/* Loading overlay for regeneration */}
                              {img.isGenerating && (
                                <div className="absolute inset-0 bg-black/60 flex flex-col items-center justify-center backdrop-blur-sm">
                                  <div className="animate-spin rounded-full h-6 w-6 border-t-2 border-b-2 border-[#619CD1]"></div>
                                  <span className="mt-2 text-xs text-white">{t("bgsheet_generating")}</span>
                                  <Button
                                    variant="outline"
                                    onClick={() => handleCancelImageGeneration(bg.id, img.angle)}
                                    className="h-auto mt-2 px-3 py-1 text-xs bg-transparent border-white/30 text-white/70 hover:text-white hover:border-white/60 hover:bg-transparent"
                                  >
                                    {t("cancel")}
                                  </Button>
                                </div>
                              )}
                            </>
                          ) : img.isGenerating ? (
                            <div className="absolute inset-0 flex flex-col items-center justify-center">
                              <div className="animate-spin rounded-full h-6 w-6 border-t-2 border-b-2 border-[#619CD1]"></div>
                              <span className="mt-2 text-xs text-gray-400">{t("bgsheet_generating")}</span>
                              <Button
                                variant="outline"
                                onClick={() => handleCancelImageGeneration(bg.id, img.angle)}
                                className="h-auto mt-2 px-3 py-1 text-xs border-[#272727] bg-[#211F21] text-gray-400 hover:text-[#E8E8E8] hover:border-[#619CD1]"
                              >
                                {t("cancel")}
                              </Button>
                            </div>
                          ) : (
                            <Button
                              variant="ghost"
                              onClick={() => handleGenerateSingleView(bg.id, idx)}
                              className="h-auto absolute inset-0 flex flex-col items-center justify-center text-gray-400 dark:text-gray-500 text-xs p-2 text-center hover:bg-gray-100 dark:hover:bg-gray-700 rounded-none group"
                            >
                              <ImageIcon className="w-6 h-6 mb-1 group-hover:text-[#619CD1] transition-colors" />
                              <span className="group-hover:text-[#619CD1] transition-colors">
                                {t("bgsheet_click_to_generate")}
                              </span>
                            </Button>
                          )}
                        </div>

                        {/* Frame Info Bar — the 1-1 slot label and the 프롬프트 pill
                            that opens the prompt popup, per the STEP4 mockup (#596).
                            The label doubles as the active toggle: deactivated slots
                            are skipped by 전체 생성 and left out of the ZIP. */}
                        <div className="flex items-center gap-1.5 px-1">
                          <Button
                            variant="ghost"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleToggleActive(bg.id, idx);
                            }}
                            className={`h-auto shrink-0 text-[10px] font-mono rounded px-1 py-0.5 ${
                              isActive
                                ? "text-gray-500 dark:text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-700"
                                : "text-gray-400 line-through hover:bg-gray-200 dark:hover:bg-gray-700"
                            }`}
                            title={`${img.angle} — ${isActive ? t("bgsheet_click_deactivate") : t("bgsheet_click_activate")}`}
                          >
                            {slotLabel}
                          </Button>
                          <Button
                            variant="secondary"
                            onClick={() => setPromptModalTarget({ bgId: bg.id, imageIndex: idx })}
                            className="h-auto flex-1 min-w-0 text-[10px] font-medium px-2 py-0.5 bg-gray-300 dark:bg-gray-600 hover:bg-gray-400 dark:hover:bg-gray-500 text-gray-700 dark:text-gray-200"
                          >
                            {t("bgsheet_prompt")}
                          </Button>
                        </div>

                        {/* Storyboard Context (csvContext) - always visible when available */}
                        {img.csvContext && (
                          <div className="px-1 mt-1">
                            <p className="text-[10px] text-gray-500 dark:text-gray-400 leading-relaxed line-clamp-3" title={img.csvContext}>
                              {img.csvContext}
                            </p>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
                </div>
                </div>

                {/* Card footer (#596): the remix instruction bar spanning the card,
                    with Upload / 수정 on the right. The mockup's 저장 sits here too, but
                    saving is sheet-wide — it stays in the results toolbar instead. */}
                <div className="flex items-center gap-2">
                  <div className="flex-1 min-w-0 flex items-center gap-2 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-600 rounded-lg px-3 py-2">
                    <Pencil className="w-4 h-4 shrink-0 text-gray-400 dark:text-gray-500" />
                    <Input
                      type="text"
                      value={remixPrompts[bg.id] || ""}
                      onChange={(e) => setRemixPrompts(prev => ({ ...prev, [bg.id]: e.target.value }))}
                      onKeyDown={(e) => { if (e.key === "Enter") handleRemixMasterRef(bg.id); }}
                      placeholder={t("bgsheet_remix_placeholder")}
                      className="flex-1 min-w-0 h-auto border-0 bg-transparent !text-sm text-gray-700 dark:text-gray-300 placeholder-gray-400 focus-visible:ring-0"
                    />
                  </div>
                  <label className="cursor-pointer shrink-0">
                    <div className="flex items-center gap-1.5 px-3 py-2 bg-gray-200 dark:bg-gray-600 hover:bg-gray-300 dark:hover:bg-gray-500 rounded-lg text-gray-700 dark:text-gray-200 transition-colors">
                      <Upload className="w-4 h-4" />
                      <span className="text-xs font-medium">
                        {t("bgsheet_upload")}
                      </span>
                    </div>
                    <input
                      type="file"
                      accept="image/*"
                      onChange={(e) => handleUploadReference(bg.id, e)}
                      className="hidden"
                    />
                  </label>
                  <Button
                    onClick={() => handleRemixMasterRef(bg.id)}
                    disabled={isRemixingMaster[bg.id] || isGeneratingMaster[bg.id]}
                    className="h-auto shrink-0 flex items-center gap-1.5 px-4 py-2 bg-[#DCE9F8] hover:bg-[#CFE0F5] disabled:opacity-50 text-gray-900 rounded-lg text-xs font-bold"
                    title={t("bgsheet_remix_title")}
                  >
                    {isRemixingMaster[bg.id] ? (
                      <div className="w-3 h-3 border-2 border-gray-500/30 border-t-gray-700 rounded-full animate-spin" />
                    ) : (
                      <Shuffle className="w-3 h-3" />
                    )}
                    <span>{t("bgsheet_remix")}</span>
                  </Button>
                </div>
              </Card>
            ))}
          </div>
          </div>
        </div>
      )}

      {/* CSV Column Mapping Modal */}
      {showCsvMappingModal && csvPreviewData && (
        <Dialog
          open
          onOpenChange={(open) => { if (!open) { setShowCsvMappingModal(false); setCsvPreviewData(null); } }}
        >
          <DialogContent closeOnOutsideClick className="max-w-3xl w-full max-h-[80vh] overflow-y-auto p-6 bg-white dark:bg-gray-800">
            <DialogHeader className="flex-row items-center justify-between space-y-0 mb-4 text-left">
              <DialogTitle className="text-lg font-bold text-gray-900 dark:text-white">{t("bgsheet_csv_mapping_title")}</DialogTitle>
              <Button
                variant="ghost"
                onClick={() => { setShowCsvMappingModal(false); setCsvPreviewData(null); }}
                className="h-auto p-1 text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 hover:bg-transparent"
              >
                <X className="w-5 h-5" />
              </Button>
            </DialogHeader>

            {/* Column Mapping Selectors */}
            <div className="grid grid-cols-3 gap-4 mb-5">
              {([
                { label: t("bgsheet_csv_col_background_id"), key: "backgroundIdCol" as const, defaultCol: 4 },
                { label: t("bgsheet_csv_col_background_prompt"), key: "backgroundPromptCol" as const, defaultCol: 5 },
                { label: t("bgsheet_csv_col_image_prompt"), key: "imagePromptCol" as const, defaultCol: 7 },
              ]).map(({ label, key, defaultCol }) => (
                <div key={key}>
                  <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">{label}</label>
                  <select
                    value={csvColumnMapping[key]}
                    onChange={(e) => setCsvColumnMapping(prev => ({ ...prev, [key]: Number(e.target.value) }))}
                    className="w-full bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md px-2 py-1.5 text-sm text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
                  >
                    {csvPreviewData.headers.map((header, colIdx) => (
                      <option key={colIdx} value={colIdx}>
                        {String.fromCharCode(65 + colIdx)}: {header || `${t("bgsheet_csv_column")} ${colIdx + 1}`}
                      </option>
                    ))}
                  </select>
                  <span className="text-[10px] text-gray-400 dark:text-gray-500">
                    {t("bgsheet_csv_default")}: {t("bgsheet_csv_column")} {String.fromCharCode(65 + defaultCol)}
                  </span>
                </div>
              ))}
            </div>

            {/* Preview Table */}
            <div className="mb-4">
              <p className="text-xs font-medium text-gray-500 dark:text-gray-400 mb-2">{t("preview")} ({csvPreviewData.rows.length} {t("bgsheet_csv_rows")})</p>
              <div className="overflow-x-auto border border-gray-200 dark:border-gray-600 rounded-lg">
                <Table className="min-w-full text-[10px]">
                  <TableHeader>
                    <TableRow className="bg-gray-100 dark:bg-gray-700 hover:bg-gray-100 dark:hover:bg-gray-700">
                      {csvPreviewData.headers.map((header, colIdx) => {
                        const isMapped = colIdx === csvColumnMapping.backgroundIdCol
                          || colIdx === csvColumnMapping.backgroundPromptCol
                          || colIdx === csvColumnMapping.imagePromptCol;
                        return (
                          <TableHead
                            key={colIdx}
                            className={`h-auto px-2 py-1.5 text-left font-bold whitespace-nowrap ${
                              isMapped
                                ? "text-[#619CD1] bg-blue-50 dark:bg-blue-900/20"
                                : "text-gray-600 dark:text-gray-400"
                            }`}
                          >
                            <span className="text-[9px] text-gray-400 mr-1">{String.fromCharCode(65 + colIdx)}</span>
                            {header || `${t("bgsheet_csv_column")} ${colIdx + 1}`}
                          </TableHead>
                        );
                      })}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {csvPreviewData.rows.map((row, rowIdx) => (
                      <TableRow key={rowIdx} className="border-t border-gray-200 dark:border-gray-700">
                        {csvPreviewData.headers.map((_, colIdx) => {
                          const isMapped = colIdx === csvColumnMapping.backgroundIdCol
                            || colIdx === csvColumnMapping.backgroundPromptCol
                            || colIdx === csvColumnMapping.imagePromptCol;
                          return (
                            <TableCell
                              key={colIdx}
                              className={`px-2 py-1 max-w-[200px] truncate ${
                                isMapped
                                  ? "text-gray-900 dark:text-white font-medium bg-blue-50/50 dark:bg-blue-900/10"
                                  : "text-gray-500 dark:text-gray-400"
                              }`}
                              title={row[colIdx] || ""}
                            >
                              {row[colIdx] || ""}
                            </TableCell>
                          );
                        })}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </div>

            {/* Actions */}
            <div className="flex justify-end gap-3">
              <Button
                variant="ghost"
                onClick={() => { setShowCsvMappingModal(false); setCsvPreviewData(null); }}
                className="h-auto px-4 py-2 text-sm text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200 hover:bg-transparent"
              >
                {t("cancel")}
              </Button>
              <Button
                onClick={handleCsvImportConfirm}
                className="h-auto px-4 py-2 text-sm bg-[#619CD1] hover:bg-[#4A84BA] font-medium rounded-lg"
              >
                {t("bgsheet_import")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      )}

      {/* Reference-view prompt popup (#596) */}
      {(() => {
        if (!promptModalTarget) return null;
        const modalBg = backgrounds.find((b) => b.id === promptModalTarget.bgId);
        const modalImg = modalBg?.images?.[promptModalTarget.imageIndex];
        if (!modalBg || !modalImg) return null;
        const standardAngleIndex = BACKGROUND_ANGLES.indexOf(modalImg.angle);
        const sortedIndex = [...displayedBackgrounds]
          .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))
          .findIndex((b) => b.id === modalBg.id);
        const modalSlotLabel = standardAngleIndex >= 0
          ? `${getBackgroundSlotNumber(modalBg, Math.max(sortedIndex, 0))}-${standardAngleIndex + 1}`
          : modalImg.angle;
        return (
          <BgViewPromptModal
            isOpen
            onClose={() => setPromptModalTarget(null)}
            slotLabel={modalSlotLabel}
            backgroundName={modalBg.name}
            imageSrc={
              modalImg.imageBase64
                ? `data:image/jpeg;base64,${modalImg.imageBase64}`
                : modalImg.imageUrl || null
            }
            prompt={modalImg.prompt || ""}
            reading={
              readTranslation.active
                ? {
                    ...readTranslation.getDisplay(modalImg.prompt || "", modalImg.promptSourceKo),
                    registerNode: (el) =>
                      readTranslation.registerNode(el, modalImg.prompt || "", "image"),
                  }
                : undefined
            }
            onPromptChange={(value) =>
              handleUpdatePrompt(promptModalTarget.bgId, promptModalTarget.imageIndex, value)
            }
            onRegenerate={async (value) => {
              // Commit before generating: the modal hands over a raw draft, and
              // `overridePrompt` bypasses `img.prompt` entirely — so an
              // untranslated draft would go straight to the provider.
              const finalPrompt = await commitViewPrompt(
                promptModalTarget.bgId,
                promptModalTarget.imageIndex,
                value
              );
              await handleGenerateSingleView(
                promptModalTarget.bgId,
                promptModalTarget.imageIndex,
                true,
                finalPrompt
              );
            }}
            isGenerating={!!modalImg.isGenerating}
          />
        );
      })()}

      {/* Image Editor Modal */}
      <BgSheetImageEditor
        isOpen={!!editingTarget}
        initialImage={editingTarget?.currentImage || null}
        initialPrompt={editingTarget?.initialPrompt || ""}
        onClose={() => setEditingTarget(null)}
        onSave={handleSaveEditedImage}
      />
    </div>
  );
}
