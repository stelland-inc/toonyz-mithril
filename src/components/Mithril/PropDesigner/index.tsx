"use client";

import React, { useState, useCallback, useMemo, useEffect, useRef } from "react";
import { useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { applyProjectStyle, getProjectStylePrompt, pickStageStyle } from "../Studio/styleConfig";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { Prop, DetectedId, DetectionSession, getCharacterDesignSheetPrompt, getObjectDesignSheetPrompt, getEasyModeCharacterPrompt, isIdentitySheetPrompt } from "./types";
import type { IdConverterEntity } from "../services/firestore/types";
import { getStageIdByKey } from "../config/projectTypes";
import { StageSidebarPortal } from "../StageSidebarContext";
import { Tag, ChevronDown, Settings2, LayoutGrid, Save as SaveIcon, FileDown, Trash2 } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Input } from "@/components/shadcnUI/Input";
import PropListView from "./PropListView";
import { shortDisplayName } from "../shared/displayName";
import { SheetGrid, SheetSectionHeader, SheetViewToggle, focusOwnCard, useSheetView } from "../shared/SheetViews";
import StoryboardTable from "./StoryboardTable";
import StyleProfilePanel from "./StyleProfilePanel";
import { usePropImageOrchestrator } from "./usePropImageOrchestrator";
import type { PropUpdate } from "./usePropImageOrchestrator";
import {
  savePropDesignerSettings,
  saveProp,
  saveDetectedIds,
  updateProp,
  updatePropReferenceImage,
  getProps,
  deleteProp,
  getIdConverter,
  getMasterCharacters,
  linkMasterCharacterCanonicalId,
  extractCanonicalIdToken,
  buildMasterAppearanceSeed,
  promoteSheetToMaster,
  getIdentitySheet,
  recordPromptProvenance,
} from "../services/firestore";
import { getStyleProfile, saveStyleProfile } from "../services/firestore/propDesigner";

// #968: send the glossary's source gender facts to detect and honour them on the way back.
const USE_CHARACTER_SOURCE_FACTS = process.env.NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS === "true";
import { getBackgrounds, saveBackground, updateBackgroundAngleImage } from "../services/firestore/bgSheet";
import { uploadBackgroundImage, uploadPropDesignSheetImage } from "../services/s3";
import type { StyleProfile, MasterCharacterDocument } from "../services/firestore/types";
import {
  getCustomMannequinTemplates,
  addCustomMannequinTemplate,
  deleteCustomMannequinTemplate,
  type CustomMannequinTemplate,
} from "../services/firestore/mannequinTemplates";
import { isMockPipelineEnabled, mockDelay, MOCK_CHARACTER_NAMES, MOCK_IMAGE_URL, MOCK_PROP_ITEMS } from "../Studio/mockPipeline";
import { useElapsed, useRotatingLabel } from "../Studio/useShimmerStatus";

// CSV clip structure for imported data
// CSV headers: Scene,Clip,Length,Accumulated Time,Background ID,Background Prompt,Story,
// Image Prompt (Start),Image Prompt (End),Video Prompt,Sora Video Prompt,
// Dialogue (Ko),Dialogue (En),SFX (Ko),SFX (En),BGM (Ko),BGM (En)
interface CsvClip {
  story: string;
  imagePrompt: string;
  imagePromptEnd: string;
  videoPrompt: string;
  dialogue: string;
  dialogueEn: string;
  backgroundId: string;
  backgroundPrompt: string;
  length: string;
  accumulatedTime: string;
  soraVideoPrompt: string;
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  refFileName: string;
}

interface CsvScene {
  clips: CsvClip[];
}

// Curated genre list for the picker below — covers the auto-detect keywords
// already used on CSV import (see handleCSVImport's sampleText.match(...))
// plus the common adaptation genres, so both paths land on the same values.
const GENRE_OPTIONS = [
  "Modern",
  "High Fantasy",
  "Sci-Fi / Cyberpunk",
  "Historical Period",
  "School Life / Slice of Life",
  "Romance",
  "Action / Thriller",
  "Horror",
  "Mystery / Detective",
  "Isekai",
  "Post-Apocalyptic",
  "Superhero",
] as const;

// CSV parser - handles quoted fields and multi-line values
const parseCSV = (text: string): string[][] => {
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
};

const areDetectedIdsEqual = (left: DetectedId[], right: DetectedId[]): boolean => {
  if (left === right) return true;
  if (left.length !== right.length) return false;

  for (let i = 0; i < left.length; i++) {
    const leftItem = left[i];
    const rightItem = right[i];

    if (
      leftItem.id !== rightItem.id ||
      leftItem.category !== rightItem.category ||
      leftItem.occurrences !== rightItem.occurrences
    ) {
      return false;
    }

    if (leftItem.clipIds.length !== rightItem.clipIds.length) return false;
    for (let j = 0; j < leftItem.clipIds.length; j++) {
      if (leftItem.clipIds[j] !== rightItem.clipIds[j]) return false;
    }

    if (leftItem.contexts.length !== rightItem.contexts.length) return false;
    for (let j = 0; j < leftItem.contexts.length; j++) {
      const leftContext = leftItem.contexts[j];
      const rightContext = rightItem.contexts[j];

      if (
        leftContext.clipId !== rightContext.clipId ||
        leftContext.text !== rightContext.text ||
        leftContext.refFileName !== rightContext.refFileName
      ) {
        return false;
      }
    }
  }

  return true;
};

/** Shimmering, rotating status text for the Detect All button — mirrors the
 *  agent-screen pipeline UI (PipelineProgress/AgentThinking) so a long detect
 *  pass reads the same way everywhere. Mounted only while analysis is running,
 *  so useElapsed/useRotatingLabel naturally reset on each fresh run. */
function DetectAllStatusText({ labels }: { labels: string[] }) {
  const elapsed = useElapsed();
  const shownLabel = useRotatingLabel(labels);
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        key={shownLabel}
        className="bg-clip-text text-transparent"
        style={{
          backgroundImage:
            "linear-gradient(90deg, rgba(255,255,255,0.35) 35%, rgba(255,255,255,1) 50%, rgba(255,255,255,0.35) 65%)",
          backgroundSize: "200% 100%",
          animation: "propdesigner-shimmer-text 1.6s linear infinite, propdesigner-label-fade-in 300ms ease-out",
        }}
      >
        {shownLabel}
      </span>
      <span className="font-mono text-[10px] text-white/60 tabular-nums">{elapsed}</span>
    </span>
  );
}

const PROP_NAME_MAX_LENGTH = 10;
// How long to wait for the Gemini name call before giving up and falling back
// to a hard truncation — character creation shouldn't stall on a slow/flaky
// text call when a perfectly usable name already exists as an image-gen prompt.
const PROP_NAME_TIMEOUT_MS = 15000;

// Pure hard-truncate fallback — used when the Gemini name call fails, times
// out, or isn't configured. No comma/break heuristic here: at a 10-char
// budget a "first natural break" almost never lands under the limit anyway.
function derivePropNameFallback(trimmed: string): string {
  return trimmed.length > PROP_NAME_MAX_LENGTH
    ? `${trimmed.slice(0, PROP_NAME_MAX_LENGTH).trim()}…`
    : trimmed;
}

// IP→Video only (see docs/updates/2026-09-29-*.md): this resolves the prop's
// `name` ONCE, before the prop is ever created, and that name is never
// programmatically changed afterward by anything in this file. That matters —
// `@`-mention resolution in IpVideoGenerator.tsx re-matches `@Name` against
// the CURRENT name every time, so a rename after creation would silently
// break any already-typed `@OldName` mention. Resolving up front sidesteps
// that entirely. (The storyboard-based flow's character_canon.py join is a
// separate, out-of-scope risk — this function is not used there.)
async function resolvePropName(
  trimmed: string,
  category: 'character' | 'object',
  customApiKey: string | null | undefined
): Promise<string> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), PROP_NAME_TIMEOUT_MS);
  try {
    const res = await fetch('/api/generate_prop_sheet/generate-name', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ description: trimmed, category, customApiKey: customApiKey || undefined }),
      signal: controller.signal,
    });
    const data = (await res.json()) as { error?: string; name?: string };
    if (!res.ok || !data.name) throw new Error(data?.error || 'Name generation failed.');
    return data.name;
  } catch {
    // Non-fatal by design — a slow/failed name call must never block
    // character/item creation, which is why this has no setError() call.
    return derivePropNameFallback(trimmed);
  } finally {
    clearTimeout(timeout);
  }
}

const DEFAULT_PROP_STYLE_KEYWORD = "anime 2d style";

export default function PropDesigner() {
  const { t } = useLanguage();
  const { toast } = useToast();
  const { currentProjectId, currentProject } = useProject();
  const {
    storyboardGenerator,
    getScenesForPart,
    getGeneratedPartIndices,
    propDesignerGenerator,
    setPropDesignerResult,
    clearPropDesignerData,
    customApiKey,
    setCurrentStage,
    projectType,
  } = useMithril();

  const characterLabelingStageId = useMemo(
    () => getStageIdByKey(projectType, 'character-labeling'),
    [projectType]
  );

  // #10-issue-list item 8 (Notion): the storyboard stage is visibility:'tool' for
  // storyboard-based project types (not shown in the main stepper), but had no
  // remaining entry point anywhere in the UI — genuinely unreachable. Give it the
  // same "jump button in Advanced Settings" treatment as characterLabelingStageId.
  const storyboardStageId = useMemo(
    () => getStageIdByKey(projectType, 'storyboard'),
    [projectType]
  );

  // File input ref for CSV import
  const csvInputRef = useRef<HTMLInputElement>(null);
  // Guard: prevent context-restore useEffect from re-running after our own syncToContext writes
  const hasRestoredFromContext = useRef(false);
  // Track which prop IDs have been pushed so we can sync it into local sessions
  const pushedPropIdsRef = useRef<Set<string>>(new Set());
  // Lets the worker cancel an in-flight character/object detect call (Detect All).
  const detectAbortControllerRef = useRef<AbortController | null>(null);
  const [isHoveringDetectAll, setIsHoveringDetectAll] = useState(false);

  // Local state
  const [sessions, setSessions] = useState<DetectionSession[]>([]);
  // Mirror of `sessions` for reads inside async detection chains. Sequential
  // detect calls (e.g. "Detect All") run in one tick before a re-render, so the
  // `sessions` closure is stale for the second call — read/write this ref instead.
  const sessionsRef = useRef<DetectionSession[]>([]);
  useEffect(() => {
    sessionsRef.current = sessions;
  }, [sessions]);
  const [detectedIds, setDetectedIds] = useState<DetectedId[]>([]);
  const [genre, setGenre] = useState<string>("Modern");
  const [styleKeyword, setStyleKeyword] = useState<string>(
    () => pickStageStyle("", getProjectStylePrompt(currentProject), DEFAULT_PROP_STYLE_KEYWORD)
  );
  const [isEasyMode, setIsEasyMode] = useState(true);
  const [isAnalyzingCharacters, setIsAnalyzingCharacters] = useState(false);
  const [isAnalyzingObjects, setIsAnalyzingObjects] = useState(false);
  const [showAdvancedSettings, setShowAdvancedSettings] = useState(false);
  // Manual ID input (Advanced Settings) — mirrors DetectionPanel's add-ID control
  const [newIdInput, setNewIdInput] = useState("");
  const [newIdCategory, setNewIdCategory] = useState<"character" | "object">("character");
  const [error, setError] = useState<string | null>(null);
  // Session counters for auto-naming
  const [characterSessionCount, setCharacterSessionCount] = useState(0);
  const [objectSessionCount, setObjectSessionCount] = useState(0);

  // Series-scoped character masters (#443), for the "Link to Character Master" picker
  const [masterCharacters, setMasterCharacters] = useState<MasterCharacterDocument[]>([]);
  // Tracks in-flight "Promote to series master" calls, keyed by prop ID (#837)
  const [isPromoting, setIsPromoting] = useState<Record<string, boolean>>({});
  useEffect(() => {
    const seriesId = currentProject?.seriesId;
    if (!seriesId) {
      setMasterCharacters([]);
      return;
    }
    let cancelled = false;
    void getMasterCharacters(seriesId)
      .then((masters) => {
        if (!cancelled) setMasterCharacters(masters);
      })
      .catch(() => {
        if (!cancelled) setMasterCharacters([]);
      });
    return () => {
      cancelled = true;
    };
  }, [currentProject?.seriesId]);

  // Style profile for this project
  const [styleProfile, setStyleProfile] = useState<StyleProfile | null>(null);

  // IP→영상 전용: 캐릭터 생성 시 자동으로 곁들이는 배경 1장. 다른 프로젝트 타입은
  // 자체 bg-sheet 스테이지가 있으므로 이 state/로직은 projectType === 'ip-to-video'일 때만 쓰인다.
  const isIpToVideo = projectType === "ip-to-video";
  const [ipBackground, setIpBackground] = useState<{
    id: string;
    name: string;
    imageUrl: string;
    prompt: string;
  } | null>(null);
  const [isGeneratingIpBackground, setIsGeneratingIpBackground] = useState(false);
  const ipBackgroundHydratedRef = useRef(false);
  // Mirrors `ipBackground` for the completion-handler cascade below (handlePropOrchestratorUpdate
  // is defined before generateIpBackground in this file — same forward-reference problem
  // sessionsRef solves for `sessions`).
  const ipBackgroundRef = useRef(ipBackground);
  useEffect(() => {
    ipBackgroundRef.current = ipBackground;
  }, [ipBackground]);
  // Populated once handleGenerateImage/generateIpBackground are declared further down,
  // so the completion handler above them can still call the latest version.
  const handleGenerateImageRef = useRef<
    (sessionId: string, propId: string, prompt: string, referenceImages?: string[]) => Promise<void>
  >(async () => {});
  const generateIpBackgroundRef = useRef<() => Promise<void>>(async () => {});

  // IP→영상 전용: 프롬프트로 캐릭터/아이템 만들기 (draft 카드는 PropListView 내부 로컬 상태)
  const [isCreatingIpCharacter, setIsCreatingIpCharacter] = useState(false);
  const [isCreatingIpItem, setIsCreatingIpItem] = useState(false);
  const [ipBackgroundPrompt, setIpBackgroundPrompt] = useState("");
  const [showMasterCharacterPicker, setShowMasterCharacterPicker] = useState(false);

  useEffect(() => {
    if (!isIpToVideo || !currentProjectId || ipBackgroundHydratedRef.current) return;
    ipBackgroundHydratedRef.current = true;
    void getBackgrounds(currentProjectId)
      .then((backgrounds) => {
        const existing = backgrounds[0];
        const mediumAngle = existing?.angles.find((a) => a.angle === "medium" && a.imageRef);
        if (existing && mediumAngle) {
          setIpBackground({
            id: existing.id,
            name: existing.name,
            imageUrl: mediumAngle.imageRef,
            prompt: mediumAngle.prompt || existing.description || "",
          });
        }
      })
      .catch(() => {
        // Non-fatal: background generation stays available, just starts from scratch
      });
  }, [isIpToVideo, currentProjectId]);

  // Global custom mannequin templates (shared across all projects)
  const [customTemplates, setCustomTemplates] = useState<CustomMannequinTemplate[]>([]);

  // Derive flat props array from all sessions (for context persistence compatibility)
  const allProps = useMemo(() => sessions.flatMap(s => s.props), [sessions]);

  // Both categories render here. CharacterSheetGenerator is a tool-visibility
  // stage nobody walks through, so PropDesigner is the only place a detected
  // character is ever seen — filtering the list to objects made the character
  // detect pass silently produce nothing on screen.
  const visibleProps = allProps;
  const [itemsView, changeItemsView] = useSheetView("prop-card-");
  // 전체 생성 lives in the page header; the list renders it into this slot.
  const [batchSlot, setBatchSlot] = useState<HTMLDivElement | null>(null);

  // The sheet renders as one flat list in the page body (#732), but every mutation
  // handler is still keyed by session. Resolve a prop back to its owning session so
  // the flat list can call them without a per-session component instance.
  const sessionIdByPropId = useMemo(() => {
    const map = new Map<string, string>();
    sessions.forEach((session) => {
      session.props.forEach((prop) => map.set(prop.id, session.id));
    });
    return map;
  }, [sessions]);

  // IDs manually added by the user (supplement IDConverter glossary)
  const [manualIds, setManualIds] = useState<Array<{id: string; category: "character" | "object"}>>([]);

  // IDConverter glossary — authoritative entity source for detection
  const [idConverterGlossary, setIdConverterGlossary] = useState<IdConverterEntity[]>([]);
  // Derived map of variantId → description from IDConverter glossary
  const idDescriptions = useMemo(() => {
    const map = new Map<string, string>();
    for (const entity of idConverterGlossary) {
      if (entity.type === "LOCATION") continue;
      for (const variant of entity.variants) {
        if (variant.description) map.set(variant.id, variant.description);
      }
    }
    return map;
  }, [idConverterGlossary]);
  // #968: variantId → gender the glossary read from the source text. Empty when the gate is
  // OFF or the glossary predates the gender fields, in which case nothing is sent.
  const characterSourceFacts = useMemo(() => {
    const facts: Record<string, { gender: "female" | "male" | "unknown"; evidence?: string }> = {};
    if (!USE_CHARACTER_SOURCE_FACTS) return facts;
    for (const entity of idConverterGlossary) {
      if (entity.type !== "CHARACTER") continue;
      for (const variant of entity.variants) {
        if (!variant.gender) continue;
        facts[variant.id] = {
          gender: variant.gender,
          ...(variant.genderEvidence ? { evidence: variant.genderEvidence } : {}),
        };
      }
    }
    return facts;
  }, [idConverterGlossary]);
  // CSV imported scenes (local storyboard data)
  const [importedScenes, setImportedScenes] = useState<CsvScene[]>([]);
  // Version counter to force re-computation when CSV is imported
  const [importVersion, setImportVersion] = useState(0);
  // CSV Genre
  const [csvGenre, setCsvGenre] = useState<string | null>(null);

  // Per-clip generated preview images (key: "sIdx-cIdx", value: base64 data URL)
  const [generatedClipImages, setGeneratedClipImages] = useState<Record<string, string>>({});

  // Helper: update props within a specific session
  const updateSessionProps = useCallback((sessionId: string, updater: (props: Prop[]) => Prop[]) => {
    setSessions(prev => prev.map(s =>
      s.id === sessionId ? { ...s, props: updater(s.props) } : s
    ));
  }, []);

  // CSV Import handler
  const handleCSVImport = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) {
      return;
    }


    const reader = new FileReader();
    reader.onload = (event) => {
      const text = event.target?.result as string;
      if (!text) {
        return;
      }


      const rows = parseCSV(text);

      if (rows.length < 2) {
        setError("CSV file is empty or has no data rows");
        return;
      }

      const header = rows[0].map((h) => h.trim());

      const getIdx = (labels: string[]) =>
        header.findIndex((h) =>
          labels.some((l) => h === l || h.toLowerCase() === l.toLowerCase())
        );

      // Match CSV headers: Scene,Clip,Length,Accumulated Time,Background ID,Background Prompt,Story,
      // Image Prompt (Start),Image Prompt (End),Video Prompt,Sora Video Prompt,
      // Dialogue (Ko),Dialogue (En),SFX (Ko),SFX (En),BGM (Ko),BGM (En)
      const map = {
        scene: getIdx(["Scene"]),
        clip: getIdx(["Clip"]),
        length: getIdx(["Length"]),
        accTime: getIdx(["Accumulated Time"]),
        bgId: getIdx(["Background ID"]),
        bgPrompt: getIdx(["Background Prompt"]),
        story: getIdx(["Story"]),
        imgStart: getIdx(["Image Prompt (Start)"]),
        imgEnd: getIdx(["Image Prompt (End)"]),
        vid: getIdx(["Video Prompt"]),
        soraVid: getIdx(["Sora Video Prompt"]),
        dia: getIdx(["Dialogue (Ko)"]),
        diaEn: getIdx(["Dialogue (En)"]),
        sfx: getIdx(["SFX (Ko)"]),
        sfxEn: getIdx(["SFX (En)"]),
        bgm: getIdx(["BGM (Ko)"]),
        bgmEn: getIdx(["BGM (En)"]),
        // Input CSV column header, not UI copy — has to stay literal in both languages.
        // eslint-disable-next-line mithril/no-raw-hangul
        refFileName: getIdx(["Reference Filename", "Reference Image", "Ref Image", "참조 이미지"]),
      };

      const clips: CsvClip[] = [];
      for (let i = 1; i < rows.length; i++) {
        const row = rows[i];
        if (!row || row.length === 0) continue;
        const val = (idx: number) => (idx >= 0 && idx < row.length ? row[idx] : "");
        clips.push({
          story: val(map.story),
          imagePrompt: val(map.imgStart),
          imagePromptEnd: val(map.imgEnd),
          videoPrompt: val(map.vid),
          dialogue: val(map.dia),
          dialogueEn: val(map.diaEn),
          backgroundId: val(map.bgId),
          backgroundPrompt: val(map.bgPrompt),
          length: val(map.length),
          accumulatedTime: val(map.accTime),
          soraVideoPrompt: val(map.soraVid),
          sfx: val(map.sfx),
          sfxEn: val(map.sfxEn),
          bgm: val(map.bgm),
          bgmEn: val(map.bgmEn),
          refFileName: val(map.refFileName),
        });
      }

      if (clips.length > 0) {
      }

      if (clips.length === 0) {
        setError("No valid clips found in CSV");
        return;
      }


      // Parse Genre from remaining rows
      let parsedGenre: string | null = null;

      for (let i = 1; i < rows.length; i++) {
        const row = rows[i];
        if (!row || row.length === 0) continue;
        const firstCol = row[0]?.trim() || "";
        // Input CSV row label, not UI copy.
        // eslint-disable-next-line mithril/no-raw-hangul
        if (firstCol.toLowerCase().includes("genre") || firstCol.toLowerCase().includes("장르")) {
          if (row.length > 1 && row[1]?.trim()) {
            parsedGenre = row[1].trim();
          }
          break;
        }
      }

      // Clear existing sessions and detected IDs to start fresh with imported data
      setSessions([]);
      setCharacterSessionCount(0);
      setObjectSessionCount(0);
      setDetectedIds([]);

      // Set the scenes and increment version to force re-computation
      const newScenes: CsvScene[] = [{ clips }];
      setImportedScenes(newScenes);
      setImportVersion(prev => prev + 1);

      if (parsedGenre) {
        setCsvGenre(parsedGenre);
        setGenre(parsedGenre);
      } else {
        // Auto-detect genre from content if not found in CSV
        const sampleText = clips.slice(0, 10).map((c) => `${c.story} ${c.imagePrompt}`).join(" ");
        if (sampleText.match(/sword|magic|castle|knight|dragon|kingdom/i)) {
          setGenre("High Fantasy");
        } else if (sampleText.match(/spaceship|laser|robot|cyberpunk|future|neon/i)) {
          setGenre("Sci-Fi / Cyberpunk");
        } else if (sampleText.match(/historical|joseon|dynasty|samurai|ancient/i)) {
          setGenre("Historical Period");
        } else if (sampleText.match(/school|student|classroom|romance/i)) {
          setGenre("School Life / Slice of Life");
        }
      }

      setError(null);
    };

    reader.readAsText(file);
    // Clear the input value so the same file can be selected again
    if (e.target) e.target.value = "";
  }, []);

  useEffect(() => {
    if (importedScenes.length > 0) {
    }
  }, [importedScenes]);

  // Memoized on the (stable, useCallback'd) getter itself — calling it directly
  // in the render body would return a fresh array every render (Object.keys()
  // always allocates), which fed into activeScenes below and re-triggered the
  // ID-detection effect on every render, causing an infinite update loop
  // whenever knownIds was empty (see the setDetectedIds guard there too).
  const generatedPartIndices = useMemo(() => getGeneratedPartIndices(), [getGeneratedPartIndices]);

  // Load IDConverter glossary whenever the project changes
  useEffect(() => {
    if (!currentProjectId) return;
    getIdConverter(currentProjectId).then((doc) => {
      setIdConverterGlossary(doc?.glossary ?? []);
    });
  }, [currentProjectId]);

  // Load style profile whenever the project changes
  useEffect(() => {
    if (!currentProjectId) return;
    getStyleProfile(currentProjectId).then(setStyleProfile).catch(() => {});
  }, [currentProjectId]);

  // Load global custom mannequin templates once on mount
  useEffect(() => {
    getCustomMannequinTemplates().then(setCustomTemplates).catch(() => {});
  }, []);

  const handleAddToTemplates = useCallback(async (prop: Prop) => {
    if (!prop.designSheetImageUrl) return;
    await addCustomMannequinTemplate(prop.designSheetImageUrl, prop.name.toUpperCase());
    const updated = await getCustomMannequinTemplates();
    setCustomTemplates(updated);
  }, []);

  const handleSaveStyleProfile = useCallback(async (anchors: string[], styleRules: string) => {
    if (!currentProjectId) return;
    await saveStyleProfile(currentProjectId, { anchors, styleRules, styleKeyword });
    const updated = await getStyleProfile(currentProjectId);
    setStyleProfile(updated);
  }, [currentProjectId, styleKeyword]);

  const handleDeleteCustomTemplate = useCallback(async (id: string) => {
    await deleteCustomMannequinTemplate(id);
    setCustomTemplates((prev) => prev.filter((t) => t.id !== id));
  }, []);

  // Determine active scenes (context or imported)
  // IDConverter glossary is the authoritative entity source (project-wide, not part-scoped),
  // so PropDesigner always scans all storyboard parts rather than a single selected part.
  const contextGenre = storyboardGenerator.genre;
  const hasImportedScenes = importedScenes.length > 0;

  // Use a memoized value that depends on the actual array lengths
  // Prioritize imported scenes when user explicitly imports a CSV
  const activeScenes = useMemo(() => {
    if (hasImportedScenes) {
      return importedScenes;
    }
    return generatedPartIndices.flatMap((idx) => getScenesForPart(idx));
  }, [importedScenes, hasImportedScenes, generatedPartIndices, getScenesForPart]);

  const scenesForDetection = activeScenes;

  // Load from context on mount (only if we don't have imported scenes)
  useEffect(() => {
    // Skip loading from context if we have imported scenes (CSV import should take precedence)
    if (hasImportedScenes) {
      return;
    }
    // Skip if we already restored — prevents feedback loop where our own
    // syncToContext updates propDesignerGenerator.result and re-triggers this effect
    if (hasRestoredFromContext.current) {
      return;
    }

    if (propDesignerGenerator.result) {
      const result = propDesignerGenerator.result;
      const hasRestorableSessionData =
        (result.sessions?.length ?? 0) > 0 || (result.props?.length ?? 0) > 0;

      setGenre(result.settings?.genre || "Modern");
      setStyleKeyword(
        pickStageStyle(result.settings?.styleKeyword, getProjectStylePrompt(currentProject), DEFAULT_PROP_STYLE_KEYWORD)
      );
      setDetectedIds(result.detectedIds || []);
      setManualIds(result.manualIds || []);

      const loadedProps: Prop[] = result.props.map((p) => ({
        id: p.id,
        name: p.name,
        category: p.category,
        description: p.description,
        descriptionKo: p.descriptionKo,
        csvDescription: p.csvDescription,
        appearingClips: p.appearingClips || [],
        contextPrompts: p.contextPrompts || [],
        designSheetPrompt: p.designSheetPrompt || "",
        designSheetPromptSourceKo: p.designSheetPromptSourceKo || undefined,
        designSheetImageUrl: p.designSheetImageRef,
        headlessSheetImageUrl: p.headlessSheetImageRef,
        referenceImageUrl: p.referenceImageRef,
        referenceImages: p.referenceImageRefs,
        age: p.age,
        gender: p.gender,
        genderSource: p.genderSource,
        genderEvidence: p.genderEvidence,
        hairColor: p.hairColor,
        hairStyle: p.hairStyle,
        eyeColor: p.eyeColor,
        dominantOutfitColor: p.dominantOutfitColor,
        expression: p.expression,
        personality: p.personality,
        role: p.role,
        isVariant: p.isVariant,
        variantDetails: p.variantDetails,
        variantVisuals: p.variantVisuals,
        pushedToAssets: p.pushedToAssets,
        masterCharacterId: p.masterCharacterId,
        identitySheetSource: p.identitySheetSource,
        descriptionBeforeMaster: p.descriptionBeforeMaster,
        isGenerating: false,
      }));

      // Restore sessions if available, otherwise create legacy sessions from flat props
      if (result.sessions && result.sessions.length > 0) {
        const restoredSessions: DetectionSession[] = result.sessions.map(sm => ({
          id: sm.id,
          name: sm.name,
          type: sm.type,
          timestamp: sm.timestamp,
          isMinimized: true, // Start minimized since loaded from context
          props: sm.props.map(p => ({
            id: p.id,
            name: p.name,
            category: p.category,
            description: p.description,
            descriptionKo: p.descriptionKo,
            csvDescription: p.csvDescription,
            appearingClips: p.appearingClips || [],
            contextPrompts: p.contextPrompts || [],
            designSheetPrompt: p.designSheetPrompt || "",
            designSheetPromptSourceKo: p.designSheetPromptSourceKo || undefined,
            designSheetImageUrl: p.designSheetImageRef,
            headlessSheetImageUrl: p.headlessSheetImageRef,
            referenceImageUrl: p.referenceImageRef,
            referenceImages: p.referenceImageRefs,
            age: p.age,
            gender: p.gender,
            genderSource: p.genderSource,
            genderEvidence: p.genderEvidence,
            hairColor: p.hairColor,
            hairStyle: p.hairStyle,
            eyeColor: p.eyeColor,
            dominantOutfitColor: p.dominantOutfitColor,
            expression: p.expression,
            personality: p.personality,
            role: p.role,
            isVariant: p.isVariant,
            variantDetails: p.variantDetails,
            variantVisuals: p.variantVisuals,
            pushedToAssets: p.pushedToAssets,
            masterCharacterId: p.masterCharacterId,
            identitySheetSource: p.identitySheetSource,
            descriptionBeforeMaster: p.descriptionBeforeMaster,
            isGenerating: false,
          })),
        }));
        setSessions(restoredSessions);
        const charCount = restoredSessions.filter(s => s.type === "character").length;
        const objCount = restoredSessions.filter(s => s.type === "object").length;
        setCharacterSessionCount(charCount);
        setObjectSessionCount(objCount);
      } else {
        // Legacy: create sessions from flat props array
        const restoredSessions: DetectionSession[] = [];
        const characterProps = loadedProps.filter(p => p.category === "character");
        const objectProps = loadedProps.filter(p => p.category === "object");
        let charCount = 0;
        let objCount = 0;
        if (characterProps.length > 0) {
          charCount = 1;
          restoredSessions.push({
            id: crypto.randomUUID(),
            name: "Character Sheet #1",
            type: "character",
            props: characterProps,
            timestamp: Date.now(),
            isMinimized: true,
          });
        }
        if (objectProps.length > 0) {
          objCount = 1;
          restoredSessions.push({
            id: crypto.randomUUID(),
            name: "Object Sheet #1",
            type: "object",
            props: objectProps,
            timestamp: Date.now(),
            isMinimized: true,
          });
        }
        setSessions(restoredSessions);
        setCharacterSessionCount(charCount);
        setObjectSessionCount(objCount);
      }

      if (hasRestorableSessionData) {
        hasRestoredFromContext.current = true;
      }
    }
  }, [propDesignerGenerator.result, hasImportedScenes]);

  // Persist manualIds to context whenever the user adds/removes/toggles one
  useEffect(() => {
    if (!hasRestoredFromContext.current) return;
    syncToContext(sessions);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [manualIds]);

  // Sync pushedToAssets from context into local sessions after pushPropsToAssets is called.
  // This prevents the next syncToContext call from wiping the pushed flag.
  useEffect(() => {
    if (!hasRestoredFromContext.current || !propDesignerGenerator.result?.props) return;
    const newlyPushed = propDesignerGenerator.result.props.filter(
      p => p.pushedToAssets && !pushedPropIdsRef.current.has(p.id)
    );
    if (newlyPushed.length === 0) return;
    const newlyPushedIds = new Set(newlyPushed.map(p => p.id));
    newlyPushed.forEach(p => pushedPropIdsRef.current.add(p.id));
    // Update local sessions without triggering syncToContext
    setSessions(prev => prev.map(s => ({
      ...s,
      props: s.props.map(p => newlyPushedIds.has(p.id) ? { ...p, pushedToAssets: true } : p),
    })));
  }, [propDesignerGenerator.result?.props]);

  // Load genre from storyboard context (when not using CSV import)
  useEffect(() => {
    if (hasImportedScenes) return;
    if (propDesignerGenerator.result) return; // Already loaded from saved state

    if (contextGenre) {
      setGenre(contextGenre);
    }
  }, [contextGenre, hasImportedScenes, propDesignerGenerator.result]);

  // Extract IDs from storyboard clips (context or imported)
  // Build detected IDs from IDConverter glossary, then scan clips for occurrence data
  useEffect(() => {
    // Build authoritative ID→category map from IDConverter glossary
    // LOCATION entities are excluded — they belong to BgSheetGenerator, not PropDesigner
    const knownIds = new Map<string, "character" | "object">();
    for (const entity of idConverterGlossary) {
      if (entity.type === "LOCATION") continue;
      const category = entity.type === "CHARACTER" ? "character" : "object";
      for (const variant of entity.variants) {
        knownIds.set(variant.id, category);
      }
    }

    // Manual IDs added by the user supplement (and can override category of) glossary entries
    for (const m of manualIds) {
      knownIds.set(m.id, m.category);
    }

    if (knownIds.size === 0) {
      setDetectedIds((prev) => (prev.length === 0 ? prev : []));
      return;
    }

    // Scan clips only to build occurrence data for known IDs
    const idOccurrences = new Map<string, { clipIds: string[]; contexts: { clipId: string; text: string; refFileName?: string }[] }>();

    if (scenesForDetection && scenesForDetection.length > 0) {
      scenesForDetection.forEach((scene, sIdx) => {
        scene.clips.forEach((clip, cIdx) => {
          const clipId = `${sIdx + 1}-${cIdx + 1}`;
          const combinedText = [
            clip.story || "",
            clip.imagePrompt || "",
            clip.imagePromptEnd || "",
            clip.videoPrompt || "",
            clip.dialogue || "",
            clip.dialogueEn || "",
            clip.backgroundId || "",
            clip.backgroundPrompt || "",
            clip.soraVideoPrompt || "",
            clip.sfx || "",
            clip.sfxEn || "",
            clip.bgm || "",
            clip.bgmEn || "",
          ].join(" ");
          for (const id of knownIds.keys()) {
            if (!combinedText.includes(id)) continue;
            if (!idOccurrences.has(id)) {
              idOccurrences.set(id, { clipIds: [], contexts: [] });
            }
            const occ = idOccurrences.get(id)!;
            if (!occ.clipIds.includes(clipId)) {
              occ.clipIds.push(clipId);
              const contextText = clip.imagePrompt || clip.story || "";
              if (contextText.includes(id)) {
                const refFileName = (clip as CsvClip).refFileName || undefined;
                occ.contexts.push({ clipId, text: contextText.substring(0, 200), ...(refFileName ? { refFileName } : {}) });
              }
            }
          }
        });
      });
    }

    // All glossary IDs are included, with 0 occurrences if not found in any clip
    const allDetected: DetectedId[] = [];
    for (const [id, category] of knownIds) {
      const occ = idOccurrences.get(id);
      allDetected.push({
        id,
        category,
        clipIds: occ?.clipIds ?? [],
        contexts: occ?.contexts ?? [],
        occurrences: occ?.clipIds.length ?? 0,
      });
    }

    setDetectedIds((prev) => (areDetectedIdsEqual(prev, allDetected) ? prev : allDetected));
  }, [scenesForDetection, importVersion, idConverterGlossary, manualIds]);

  // Toggle ID category
  const handleToggleCategory = useCallback((id: string) => {
    setDetectedIds((prev) =>
      prev.map((d) =>
        d.id === id
          ? { ...d, category: d.category === "character" ? "object" : "character" }
          : d
      )
    );
    // Keep manual entry in sync so the detection useEffect doesn't revert it
    setManualIds((prev) =>
      prev.map((m) =>
        m.id === id ? { ...m, category: m.category === "character" ? "object" : "character" } : m
      )
    );
  }, []);

  // Remove ID from detection
  const handleRemoveId = useCallback((id: string) => {
    setDetectedIds((prev) => prev.filter((d) => d.id !== id));
    setManualIds((prev) => prev.filter((m) => m.id !== id));
  }, []);

  // Add a new ID that was missed by IDConverter
  const handleAddManualId = useCallback((id: string, category: "character" | "object") => {
    setManualIds((prev) => {
      if (prev.some((m) => m.id === id)) return prev;
      return [...prev, { id, category }];
    });
  }, []);

  // Helper to convert Prop to metadata for context persistence
  const propToMetadata = useCallback((p: Prop) => ({
    id: p.id,
    name: p.name,
    category: p.category,
    description: p.description,
    descriptionKo: p.descriptionKo,
    csvDescription: p.csvDescription,
    appearingClips: p.appearingClips,
    contextPrompts: p.contextPrompts,
    designSheetPrompt: p.designSheetPrompt,
    designSheetPromptSourceKo: p.designSheetPromptSourceKo,
    designSheetImageRef: p.designSheetImageUrl || "",
    headlessSheetImageRef: p.headlessSheetImageUrl,
    referenceImageRef: p.referenceImageUrl,
    referenceImageRefs: p.referenceImages,
    age: p.age,
    gender: p.gender,
    genderSource: p.genderSource,
    genderEvidence: p.genderEvidence,
    hairColor: p.hairColor,
    hairStyle: p.hairStyle,
    eyeColor: p.eyeColor,
    personality: p.personality,
    role: p.role,
    isVariant: p.isVariant,
    variantDetails: p.variantDetails,
    variantVisuals: p.variantVisuals,
    pushedToAssets: p.pushedToAssets,
    masterCharacterId: p.masterCharacterId,
    identitySheetSource: p.identitySheetSource,
    descriptionBeforeMaster: p.descriptionBeforeMaster,
  }), []);

  const persistPropDesignerSnapshot = useCallback(async (updatedSessions: DetectionSession[]) => {
    if (!currentProjectId) return;

    await savePropDesignerSettings(currentProjectId, {
      styleKeyword,
      propBasePrompt: "",
      genre,
    });

    await saveDetectedIds(
      currentProjectId,
      detectedIds.map((d) => ({
        id: d.id,
        category: d.category,
        clipIds: d.clipIds,
        contexts: d.contexts,
        occurrences: d.occurrences,
      }))
    );

    const snapshotProps = updatedSessions.flatMap((s) => s.props);
    for (const prop of snapshotProps) {
      await saveProp(currentProjectId, {
        id: prop.id,
        name: prop.name,
        category: prop.category,
        description: prop.description,
        descriptionKo: prop.descriptionKo,
        csvDescription: prop.csvDescription,
        appearingClips: prop.appearingClips,
        contextPrompts: (prop.contextPrompts || []).map((ctx) => ({
          clipId: ctx.clipId,
          text: ctx.text,
          ...(ctx.refFileName ? { refFileName: ctx.refFileName } : {}),
        })),
        designSheetPrompt: prop.designSheetPrompt,
        designSheetPromptSourceKo: prop.designSheetPromptSourceKo,
        designSheetImageRef: prop.designSheetImageUrl,
        headlessSheetImageRef: prop.headlessSheetImageUrl,
        referenceImageRef: prop.referenceImageUrl,
        referenceImageRefs: prop.referenceImages?.filter((img) =>
          img.startsWith("http://") || img.startsWith("https://")
        ),
        age: prop.age,
        gender: prop.gender,
        genderSource: prop.genderSource,
        genderEvidence: prop.genderEvidence,
        hairColor: prop.hairColor,
        hairStyle: prop.hairStyle,
        eyeColor: prop.eyeColor,
        dominantOutfitColor: prop.dominantOutfitColor,
        expression: prop.expression,
        personality: prop.personality,
        role: prop.role,
        isVariant: prop.isVariant,
        variantDetails: prop.variantDetails,
        variantVisuals: prop.variantVisuals,
        masterCharacterId: prop.masterCharacterId,
        identitySheetSource: prop.identitySheetSource,
        descriptionBeforeMaster: prop.descriptionBeforeMaster,
      });
    }
  }, [currentProjectId, detectedIds, genre, styleKeyword]);

  // Helper to sync all sessions to context
  const syncToContext = useCallback((updatedSessions: DetectionSession[]) => {
    const flatProps = updatedSessions.flatMap(s => s.props);
    if (process.env.NODE_ENV !== "production") {
      const withUrl = flatProps.filter(p => !!p.designSheetImageUrl).length;
      const withBase64 = flatProps.filter(p => !!p.designSheetImageBase64).length;
      const pushed = flatProps.filter(p => !!p.pushedToAssets).length;
      const charCount = flatProps.filter(p => p.category === "character").length;
      const objCount = flatProps.filter(p => p.category === "object").length;
    }
    setPropDesignerResult({
      settings: { styleKeyword, propBasePrompt: "", genre },
      props: flatProps.map(propToMetadata),
      detectedIds,
      manualIds,
      sessions: updatedSessions.map(s => ({
        id: s.id,
        name: s.name,
        type: s.type,
        timestamp: s.timestamp,
        props: s.props.map(propToMetadata),
      })),
    });
  }, [styleKeyword, genre, detectedIds, manualIds, setPropDesignerResult, propToMetadata]);

  // Handle real-time prop update from backend orchestrator (WaveSpeed job completed/failed)
  const handlePropOrchestratorUpdate = useCallback((update: PropUpdate) => {
    if (update.status === "completed" && update.imageUrl) {
      setSessions(prev => {
        const updated = prev.map(s => ({
          ...s,
          props: s.props.map(p =>
            p.id === update.propId
              ? { ...p, isGenerating: false, designSheetImageUrl: update.imageUrl!, pushedToAssets: true, identitySheetSource: "local" as const }
              : p
          ),
        }));
        setTimeout(() => syncToContext(updated), 0);
        return updated;
      });
      if (currentProjectId) {
        void updateProp(currentProjectId, update.propId, { identitySheetSource: "local" });
      }

      // IP→영상 전용: 캐릭터 생성이 끝나면 세션에 이미 추가돼 있지만 아직 생성 안 된
      // 아이템들과 배경 1장을 자동으로 이어서 생성한다. 새 아이템을 지어내는 게 아니라
      // 이미 있는 것들을 마저 돌리는 것 — 스토리보드가 없어 자동 탐지 근거가 없다.
      if (isIpToVideo) {
        const completedProp = sessionsRef.current.flatMap((s) => s.props).find((p) => p.id === update.propId);
        if (completedProp?.category === "character") {
          sessionsRef.current.forEach((session) => {
            session.props.forEach((p) => {
              if (p.category === "object" && !p.designSheetImageUrl && !p.isGenerating) {
                const prompt =
                  p.designSheetPrompt ||
                  getObjectDesignSheetPrompt({ name: p.name, description: p.description || "" }, genre, styleKeyword);
                void handleGenerateImageRef.current(session.id, p.id, prompt, p.referenceImages);
              }
            });
          });
          if (!ipBackgroundRef.current) {
            void generateIpBackgroundRef.current();
          }
        }
      }
    } else if (update.status === "failed") {
      setSessions(prev =>
        prev.map(s => ({
          ...s,
          props: s.props.map(p =>
            p.id === update.propId ? { ...p, isGenerating: false } : p
          ),
        }))
      );
      if (update.error) setError(update.error);
    }
  }, [syncToContext, currentProjectId, isIpToVideo, genre, styleKeyword]);

  const { submitJob: submitPropJob } = usePropImageOrchestrator({
    projectId: currentProjectId || "",
    onPropUpdate: handlePropOrchestratorUpdate,
    enabled: !!currentProjectId,
  });

  // Helper to create a new session from detection results and save to Firestore
  const createSessionFromDetection = useCallback(
    async (newProps: Prop[], category: "character" | "object") => {
      // Read from the ref, not the `sessions` closure, so sequential detect
      // calls in one tick (Detect All) build on each other's results.
      const baseSessions = sessionsRef.current;

      // If a session of this category already exists, update the most recent one in-place
      const existingSessionIndex = baseSessions.reduce<number>(
        (found, s, i) => (s.type === category ? i : found),
        -1
      );

      let targetSession: DetectionSession;
      let updatedSessions: DetectionSession[];

      if (existingSessionIndex !== -1) {
        targetSession = {
          ...baseSessions[existingSessionIndex],
          props: newProps,
          timestamp: Date.now(),
          isMinimized: false,
        };
        updatedSessions = baseSessions.map((s, i) => (i === existingSessionIndex ? targetSession : s));
      } else {
        const sessionNumber = category === "character"
          ? characterSessionCount + 1
          : objectSessionCount + 1;
        const sessionName = category === "character"
          ? `Character Sheet #${sessionNumber}`
          : `Object Sheet #${sessionNumber}`;

        targetSession = {
          id: crypto.randomUUID(),
          name: sessionName,
          type: category,
          props: newProps,
          timestamp: Date.now(),
          isMinimized: false,
        };

        if (category === "character") {
          setCharacterSessionCount(prev => prev + 1);
        } else {
          setObjectSessionCount(prev => prev + 1);
        }

        updatedSessions = [...baseSessions, targetSession];
      }

      // Keep the ref in sync synchronously so a following detect call in the
      // same tick sees this session before React re-renders.
      sessionsRef.current = updatedSessions;
      setSessions(updatedSessions);

      if (process.env.NODE_ENV !== "production") {
        const withUrl = newProps.filter(p => !!p.designSheetImageUrl).length;
        const withBase64 = newProps.filter(p => !!p.designSheetImageBase64).length;
        const withRefs = newProps.filter(p => (p.referenceImages?.length || 0) > 0).length;
        console.log("[PropDesigner][createSessionFromDetection]", {
          category,
          props: newProps.length,
          withUrl,
          withBase64,
          withRefs,
          sessionName: targetSession.name,
          reused: existingSessionIndex !== -1,
        });
      }

      await persistPropDesignerSnapshot(updatedSessions);

      // Update context
      syncToContext(updatedSessions);

      return targetSession.id;
    },
    [characterSessionCount, objectSessionCount, syncToContext, persistPropDesignerSnapshot]
  );

  // Dev-only escape hatch (see mockPipeline.ts): the "Import storyboard CSV" CTA
  // normally requires a real CSV file, which the guided/mock preview flow never
  // produces. When the mock flag is set, skip the file picker entirely and drop
  // straight to a finished character session — same shape as a real CSV import
  // (imported scene + detected IDs) followed by a completed AI detection pass.
  const handleLoadMockCharacters = useCallback(async () => {
    setError(null);
    setSessions([]);
    setCharacterSessionCount(0);
    setObjectSessionCount(0);
    setDetectedIds([]);

    await mockDelay(400);

    const [first, second] = MOCK_CHARACTER_NAMES;
    const mockClip: CsvClip = {
      // eslint-disable-next-line mithril/no-raw-hangul -- mock story-content fixture, not UI copy: always Korean regardless of app locale
      story: `${first}${second}이 골목에서 마주친다.`,
      imagePrompt: `${first}, ${second} standing in an alley, tension in the air.`,
      imagePromptEnd: "",
      videoPrompt: "",
      dialogue: "",
      dialogueEn: "",
      backgroundId: "",
      backgroundPrompt: "",
      length: "5",
      accumulatedTime: "5",
      soraVideoPrompt: "",
      sfx: "",
      sfxEn: "",
      bgm: "",
      bgmEn: "",
      refFileName: "",
    };
    setImportedScenes([{ clips: [mockClip] }]);
    setImportVersion((prev) => prev + 1);
    setCsvGenre("fantasy");
    setGenre("fantasy");
    setManualIds((prev) => {
      const additions = MOCK_CHARACTER_NAMES.filter((name) => !prev.some((m) => m.id === name)).map(
        (name) => ({ id: name, category: "character" as const })
      );
      return additions.length > 0 ? [...prev, ...additions] : prev;
    });

    const mockProps: Prop[] = MOCK_CHARACTER_NAMES.map((name) => ({
      id: crypto.randomUUID(),
      name,
      category: "character" as const,
      description: "Mock preview character — no real detection ran.",
      // eslint-disable-next-line mithril/no-raw-hangul -- mock fixture data field, not UI copy
      descriptionKo: "목업 미리보기 캐릭터입니다.",
      appearingClips: ["1-1"],
      contextPrompts: [],
      designSheetPrompt: "",
      designSheetImageUrl: MOCK_IMAGE_URL,
      isGenerating: false,
      age: "20",
      gender: "unknown",
      personality: "determined",
      role: "Protagonist",
    }));

    await createSessionFromDetection(mockProps, "character");

    // Also seed the "아이템" (object) tab — without this, only the Character
    // tab gets mock data and Item stays empty when this button is the entry
    // point (e.g. the trailer flow's "Set Up Characters" path, which never
    // runs the guided prop/bg design step that would otherwise seed items).
    setManualIds((prev) => {
      const additions = MOCK_PROP_ITEMS.filter((item) => !prev.some((m) => m.id === item.name)).map(
        (item) => ({ id: item.name, category: "object" as const })
      );
      return additions.length > 0 ? [...prev, ...additions] : prev;
    });

    const mockObjectProps: Prop[] = MOCK_PROP_ITEMS.map((item) => ({
      id: crypto.randomUUID(),
      name: item.name,
      category: "object" as const,
      description: item.description,
      descriptionKo: item.description,
      appearingClips: ["1-1"],
      contextPrompts: [],
      designSheetPrompt: "",
      designSheetImageUrl: MOCK_IMAGE_URL,
      isGenerating: false,
    }));

    await createSessionFromDetection(mockObjectProps, "object");
  }, [createSessionFromDetection]);

  // Detect characters using AI
  const handleDetectCharacters = useCallback(async (selectedIds?: string[]) => {
    const characterIds = selectedIds && selectedIds.length > 0
      ? selectedIds
      : detectedIds.filter((d) => d.category === "character").map((d) => d.id);

    if (characterIds.length === 0) {
      setError("No character IDs to analyze.");
      return;
    }

    setIsAnalyzingCharacters(true);
    setError(null);

    const controller = new AbortController();
    detectAbortControllerRef.current = controller;

    try {
      // Convert IDConverter variant descriptions to a plain object for the API
      const charDescObj: Record<string, string> = {};
      for (const [id, desc] of idDescriptions.entries()) {
        charDescObj[id] = desc;
      }

      const response = await fetch("/api/generate_prop_sheet/detect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scenes: activeScenes,
          objectIds: [],
          characterIds,
          characterDescriptions: Object.keys(charDescObj).length > 0 ? charDescObj : undefined,
          characterSourceFacts: Object.keys(characterSourceFacts).length > 0 ? characterSourceFacts : undefined,
          genre,
          customApiKey: customApiKey || undefined,
        }),
        signal: controller.signal,
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "API request failed");
      if (currentProjectId) await recordPromptProvenance(currentProjectId, data.promptProvenance);

      // Create a map of existing props by name to preserve images
      const existingPropsByName = new Map<string, Prop>();
      allProps.forEach((p) => {
        if (p.name) {
          existingPropsByName.set(p.name.toLowerCase(), p);
        }
      });

      // Convert API response to Prop objects for characters
      const newCharactersRaw: Prop[] = (data.characters || []).map((char: {
        name: string;
        description: string;
        descriptionKo: string;
        appearingClips: string[];
        contextPrompts: { clipId: string; text: string }[];
        characterSheetPrompt: string;
        // Easy Mode metadata
        age?: string;
        gender?: string;
        genderSource?: "source" | "unset";
        genderEvidence?: string;
        hairColor?: string;
        hairStyle?: string;
        eyeColor?: string;
        dominantOutfitColor?: string;
        expression?: string;
        personality?: string;
        role?: string;
        // Variant detection
        isVariant?: boolean;
        variantDetails?: string | null;
        variantVisuals?: string | null;
      }) => {
        const existing = existingPropsByName.get(char.name.toLowerCase());
        
        // Look up IDConverter variant description for this character
        let csvDescription: string | null = null;
        if (idDescriptions.has(char.name)) {
          csvDescription = idDescriptions.get(char.name)!;
        } else if (idDescriptions.has(char.name.toUpperCase())) {
          csvDescription = idDescriptions.get(char.name.toUpperCase())!;
        } else {
          for (const [variantId, desc] of idDescriptions.entries()) {
            if (char.name.includes(variantId) || char.name.toUpperCase().includes(variantId)) {
              csvDescription = desc;
              break;
            }
          }
        }
        if (csvDescription) {
        }

        // Extract accurate role from CSV description if available
        let resolvedRole = char.role;
        if (csvDescription) {
          const desc = csvDescription.toLowerCase();
          // Check for "Protagonist" first
          if (desc.match(/^protagonist[\.\s,]/i) || desc === "protagonist") {
            resolvedRole = "Protagonist";
          } else {
            // Extract relationship from patterns like "Protagonist's son", "주인공의 아들"
            const relMatch = csvDescription.match(/protagonist'?s?\s+(\w+)/i);
            if (relMatch) {
              // Capitalize the first letter of the extracted role
              resolvedRole = relMatch[1].charAt(0).toUpperCase() + relMatch[1].slice(1).toLowerCase();
            }
          }
        }
        
        // Find base character for variants to inherit physical traits
        let baseChar: Prop | undefined;
        if (char.isVariant) {
          // Match by ID convention: characters share a "C_" prefix and a variant
          // ID embeds the base name (base "C_HANYEOREUM", variant
          // "C_HANYEOREUM_ORIGINAL_YOUNG"). Compare base-core (name minus "C_")
          // with a trailing "_" boundary; pick the longest match for specificity.
          const stripC = (n: string) => n.toUpperCase().replace(/^C_/, "");
          const vCore = stripC(char.name);
          const vd = (char.variantDetails || '').toLowerCase();
          let bestLen = -1;
          for (const p of allProps) {
            if (p.isVariant || p.category !== 'character') continue;
            const bCore = stripC(p.name);
            const idMatch = vCore === bCore || vCore.startsWith(bCore + "_");
            const nameMatch = vd.includes(p.name.toLowerCase());
            if ((idMatch || nameMatch) && bCore.length > bestLen) {
              baseChar = p;
              bestLen = bCore.length;
            }
          }
        }

        // Base character's colors take priority over variant's API-returned values
        const resolvedHairColor = baseChar?.hairColor || char.hairColor;
        const resolvedEyeColor = baseChar?.eyeColor || char.eyeColor;
        // #968: an existing gender wins (as before) and keeps the basis it was saved with.
        const resolvedGender = existing?.gender || char.gender;
        const resolvedGenderSource = existing?.gender ? existing.genderSource : char.genderSource;
        const resolvedGenderEvidence = existing?.gender ? existing.genderEvidence : char.genderEvidence;

        // Build design sheet prompt. Rebuild whenever the seeded value is not already
        // an identity sheet — empty, a legacy 3-view prompt (detect route's
        // characterSheetPrompt / old stored prompt), or a raw master seed — so every
        // character converges on the #547 identity sheet.
        let designPrompt = existing?.designSheetPrompt || char.characterSheetPrompt;
        if (!isIdentitySheetPrompt(designPrompt)) {
          if (isEasyMode) {
            // Easy Mode: use structured metadata template
            designPrompt = getEasyModeCharacterPrompt(
              {
                name: char.name,
                description: char.description,
                csvDescription: csvDescription || undefined,
                age: char.age,
                gender: resolvedGenderSource === "source" ? resolvedGender : char.gender,
                genderSource: resolvedGenderSource,
                hairColor: resolvedHairColor,
                hairStyle: char.hairStyle,
                eyeColor: resolvedEyeColor,
                personality: char.personality,
                role: resolvedRole,
              },
              genre
            );
          } else {
            // Advanced Mode: identity sheet from AI-generated description (#547)
            designPrompt = getCharacterDesignSheetPrompt(
              {
                name: char.name,
                description: char.description,
                csvDescription: csvDescription || undefined,
                gender: resolvedGender,
                genderSource: resolvedGenderSource,
              },
              genre,
              styleKeyword
            );
          }
        }

        // For variants, append color consistency note when the prompt doesn't already embed it
        // (Easy Mode without csvDescription already embeds colors via getEasyModeCharacterPrompt)
        if (char.isVariant && baseChar && (resolvedHairColor || resolvedEyeColor)) {
          const isEasyModeNoCsv = isEasyMode && !csvDescription;
          if (!isEasyModeNoCsv) {
            const parts: string[] = [];
            if (resolvedHairColor) parts.push(`${resolvedHairColor} hair`);
            if (resolvedEyeColor) parts.push(`${resolvedEyeColor} eyes`);
            designPrompt += ` Must keep the same ${parts.join(' and ')} as the base character.`;
          }
        }

        return {
          id: existing?.id || crypto.randomUUID(),
          name: char.name,
          category: "character" as const,
          description: char.description, // Keep AI visual description
          descriptionKo: char.descriptionKo,
          csvDescription: csvDescription || existing?.csvDescription, // Store CSV description separately
          appearingClips: char.appearingClips,
          contextPrompts: char.contextPrompts,
          designSheetPrompt: designPrompt,
          designSheetImageUrl: existing?.designSheetImageUrl,
          designSheetImageBase64: existing?.designSheetImageBase64,
          referenceImageUrl: existing?.referenceImageUrl,
          referenceImageBase64: existing?.referenceImageBase64,
          isGenerating: false,
          // Easy Mode metadata (preserve existing if available)
          age: existing?.age || char.age,
          gender: resolvedGender,
          genderSource: resolvedGenderSource,
          genderEvidence: resolvedGenderEvidence,
          hairColor: existing?.hairColor || resolvedHairColor,
          hairStyle: existing?.hairStyle || char.hairStyle,
          eyeColor: existing?.eyeColor || resolvedEyeColor,
          dominantOutfitColor: existing?.dominantOutfitColor || char.dominantOutfitColor,
          expression: existing?.expression || char.expression,
          personality: existing?.personality || char.personality,
          role: existing?.role || resolvedRole,
          // Variant detection
          isVariant: char.isVariant || false,
          variantDetails: char.variantDetails || undefined,
          variantVisuals: char.variantVisuals || undefined,
          // Character master link (#443) — preserve across re-detection
          masterCharacterId: existing?.masterCharacterId,
          identitySheetSource: existing?.identitySheetSource,
          descriptionBeforeMaster: existing?.descriptionBeforeMaster,
        };
      });

      // Guardrail: keep only requested character IDs, and dedupe by ID/name.
      // This prevents inflated counts when the model returns extra/duplicate entries.
      const normalizeId = (value: string) => value.trim().toUpperCase();
      const requestedCharacterIdSet = new Set(characterIds.map(normalizeId));
      const filteredCharacters = newCharactersRaw.filter((char) =>
        requestedCharacterIdSet.has(normalizeId(char.name))
      );

      const dedupedCharacterMap = new Map<string, Prop>();
      for (const char of filteredCharacters) {
        const key = normalizeId(char.name);
        const existing = dedupedCharacterMap.get(key);
        if (!existing) {
          dedupedCharacterMap.set(key, char);
          continue;
        }

        const mergedAppearingClips = Array.from(
          new Set([...(existing.appearingClips || []), ...(char.appearingClips || [])])
        );
        const mergedContextPrompts = Array.from(
          new Map(
            [...(existing.contextPrompts || []), ...(char.contextPrompts || [])].map((ctx) => [
              `${ctx.clipId}::${ctx.text}`,
              ctx,
            ])
          ).values()
        );

        dedupedCharacterMap.set(key, {
          ...existing,
          appearingClips: mergedAppearingClips,
          contextPrompts: mergedContextPrompts,
          // Prefer longer textual details when one entry is richer.
          description: (char.description?.length || 0) > (existing.description?.length || 0)
            ? char.description
            : existing.description,
          descriptionKo: (char.descriptionKo?.length || 0) > (existing.descriptionKo?.length || 0)
            ? char.descriptionKo
            : existing.descriptionKo,
          isVariant: existing.isVariant || char.isVariant,
          variantDetails: existing.variantDetails || char.variantDetails,
          variantVisuals: existing.variantVisuals || char.variantVisuals,
        });
      }
      const newCharacters: Prop[] = Array.from(dedupedCharacterMap.values());

      await createSessionFromDetection(newCharacters, "character");
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") return;
      setError(err instanceof Error ? err.message : t("propdesigner_detect_characters_failed"));
    } finally {
      setIsAnalyzingCharacters(false);
    }
  }, [
    detectedIds,
    activeScenes,
    genre,
    customApiKey,
    currentProjectId,
    characterSourceFacts,
    allProps,
    createSessionFromDetection,
    idDescriptions,
    isEasyMode,
    t,
  ]);

  // Detect objects using AI
  const handleDetectObjects = useCallback(async (selectedIds?: string[]) => {
    const objectIds = selectedIds && selectedIds.length > 0
      ? selectedIds
      : detectedIds.filter((d) => d.category === "object").map((d) => d.id);

    if (objectIds.length === 0) {
      setError("No object IDs to analyze.");
      return;
    }

    setIsAnalyzingObjects(true);
    setError(null);

    const controller = new AbortController();
    detectAbortControllerRef.current = controller;

    try {
      const response = await fetch("/api/generate_prop_sheet/detect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scenes: activeScenes,
          objectIds,
          characterIds: [],
          genre,
          customApiKey: customApiKey || undefined,
        }),
        signal: controller.signal,
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "API request failed");
      if (currentProjectId) await recordPromptProvenance(currentProjectId, data.promptProvenance);

      // Create a map of existing props by name to preserve images
      const existingPropsByName = new Map<string, Prop>();
      allProps.forEach((p) => {
        if (p.name) {
          existingPropsByName.set(p.name.toLowerCase(), p);
        }
      });

      // Convert API response to Prop objects for objects
      const newObjects: Prop[] = (data.objects || []).map((obj: {
        name: string;
        description: string;
        descriptionKo: string;
        appearingClips: string[];
        contextPrompts: { clipId: string; text: string }[];
        productSheetPrompt: string;
      }) => {
        const existing = existingPropsByName.get(obj.name.toLowerCase());
        
        // Fallback: If AI returns empty prompt, generate one using template
        let designPrompt = existing?.designSheetPrompt || obj.productSheetPrompt;
        if (!designPrompt || designPrompt.trim() === "") {
          designPrompt = getObjectDesignSheetPrompt(
            { name: obj.name, description: obj.description },
            genre,
            styleKeyword
          );
        }
        
        return {
          id: existing?.id || crypto.randomUUID(),
          name: obj.name,
          category: "object" as const,
          description: obj.description,
          descriptionKo: obj.descriptionKo,
          appearingClips: obj.appearingClips,
          contextPrompts: obj.contextPrompts,
          designSheetPrompt: designPrompt,
          designSheetImageUrl: existing?.designSheetImageUrl,
          designSheetImageBase64: existing?.designSheetImageBase64,
          referenceImageUrl: existing?.referenceImageUrl,
          referenceImageBase64: existing?.referenceImageBase64,
          isGenerating: false,
        };
      });

      await createSessionFromDetection(newObjects, "object");
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") return;
      setError(err instanceof Error ? err.message : t("propdesigner_detect_objects_failed"));
    } finally {
      setIsAnalyzingObjects(false);
    }
  }, [
    detectedIds,
    activeScenes,
    genre,
    customApiKey,
    currentProjectId,
    allProps,
    createSessionFromDetection,
    styleKeyword,
    t,
  ]);

  // Item-sheet count for the sidebar button (object-category IDs only).
  const itemIdCount = useMemo(
    () => detectedIds.filter((d) => d.category === "object").length,
    [detectedIds]
  );

  // Lets the worker back out mid-analysis instead of being stuck waiting.
  const handleCancelDetectAll = useCallback(() => {
    detectAbortControllerRef.current?.abort();
    setIsAnalyzingCharacters(false);
    setIsAnalyzingObjects(false);
  }, []);

  // Generate design sheet image for a prop via WaveSpeed backend orchestrator
  const handleGenerateImage = useCallback(
    async (sessionId: string, propId: string, prompt: string, referenceImages?: string[]) => {
      updateSessionProps(sessionId, props =>
        props.map((p) => (p.id === propId ? { ...p, isGenerating: true } : p))
      );

      // Find prop name and category for orchestrator submission
      const prop = sessions.flatMap(s => s.props).find(p => p.id === propId);
      if (!prop) {
        setError("Prop not found");
        return;
      }

      const result = await submitPropJob({
        propId,
        propName: prop.name,
        category: prop.category,
        prompt: applyProjectStyle(prompt, styleKeyword),
        genre,
        styleKeyword,
        referenceImages,
        aspectRatio: "16:9",
      });

      if (!result.success) {
        setError(result.error || "Failed to submit generation job");
        updateSessionProps(sessionId, props =>
          props.map(p => p.id === propId ? { ...p, isGenerating: false } : p)
        );
      }
      // On success: isGenerating stays true; handlePropOrchestratorUpdate clears it when job completes
    },
    [sessions, genre, styleKeyword, submitPropJob, updateSessionProps]
  );

  // IP→영상 전용: 장르/스타일만으로 배경 1장을 생성한다. 스토리보드가 없는 이 플로우에서는
  // useGuidedPropBgDesign.ts의 배경 생성 패턴(단일 "medium" 앵글, /api/generate_bg_sheet/
  // generate-image 동기 호출)을 그대로 재사용한다. ipPrompt나 캐릭터 설명은 절대 섞지 않는다 —
  // 둘 다 사람/캐릭터를 언급할 수밖에 없고, 배경 생성 라우트는 사람 연관 단어가 프롬프트에
  // 있으면 assertNoPersonAssoc()(src/lib/ai/personExclusion.ts)로 무조건 거부한다.
  const generateIpBackground = useCallback(async () => {
    if (!currentProjectId || isGeneratingIpBackground) return;
    setIsGeneratingIpBackground(true);
    setError(null);

    const trimmedUserPrompt = ipBackgroundPrompt.trim();
    const description = trimmedUserPrompt || `An empty establishing-shot environment fitting a ${genre} story setting`;
    const name = "IP Background";
    // "no X or Y" defeats personExclusion.ts's negation stripping (it only
    // recognizes "no <word>" immediately before each banned term) — repeat
    // "no" per term instead of "no characters or people".
    const prompt = `${styleKeyword}. Background art, environment only, no characters, no people. ${description}. Wide establishing shot. Art style: ${styleKeyword}.`;

    try {
      const bgId = ipBackground?.id ?? (await saveBackground(currentProjectId, { name, description, angles: [] }));

      const res = await fetch("/api/generate_bg_sheet/generate-image", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, aspectRatio: "16:9" }),
      });
      const data = (await res.json()) as { error?: string; imageBase64?: string };
      if (!res.ok) throw new Error(data?.error || "Background image generation failed.");
      if (!data.imageBase64) throw new Error("No image was generated.");

      const url = await uploadBackgroundImage(currentProjectId, bgId, "medium", data.imageBase64);
      await updateBackgroundAngleImage(currentProjectId, bgId, "medium", url, prompt, name, description);

      setIpBackground({ id: bgId, name, imageUrl: url, prompt });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Background generation failed.");
    } finally {
      setIsGeneratingIpBackground(false);
    }
  }, [currentProjectId, genre, styleKeyword, ipBackground, isGeneratingIpBackground, ipBackgroundPrompt]);

  useEffect(() => {
    handleGenerateImageRef.current = handleGenerateImage;
  }, [handleGenerateImage]);
  useEffect(() => {
    generateIpBackgroundRef.current = generateIpBackground;
  }, [generateIpBackground]);

  // IP→영상 전용: 자유 텍스트 프롬프트로 캐릭터 하나를 바로 만든다. 스토리보드 감지를
  // 거치지 않고 프롬프트를 description/designSheetPrompt에 그대로 담아 세션에 추가한 뒤
  // /api/generate_prop_sheet/generate-image를 원문 그대로 호출한다(이 라우트는 구조화된
  // 시트 템플릿을 요구하지 않고 순수 텍스트를 그대로 씀 — useGuidedPropBgDesign.ts와 동일 패턴).
  // 완료 처리는 handlePropOrchestratorUpdate를 그대로 재사용해서, job-queue 경로와 똑같이
  // 아이템/배경 자동 연쇄가 이어서 일어나게 한다.
  const handleCreateCharacterFromPrompt = useCallback(
    async (prompt: string, customName?: string, onCreated?: () => void) => {
      const trimmed = prompt.trim();
      if (!currentProjectId || !trimmed || isCreatingIpCharacter) return;
      setIsCreatingIpCharacter(true);
      setError(null);

      const propId = crypto.randomUUID();
      // A name typed in the form wins; otherwise one is generated from the prompt.
      const name = customName?.trim() || (await resolvePropName(trimmed, "character", customApiKey));
      // The same identity-sheet prompt the novel flow builds for its characters (turnaround, expressions, ...), so
      // a character made from a text prompt comes out in the same sheet layout; the project style rides along.
      const identityPrompt = getCharacterDesignSheetPrompt({ name, description: trimmed }, genre || "Modern", styleKeyword);
      const sheetPrompt = styleKeyword.trim() ? `${identityPrompt} Style: ${styleKeyword.trim()}` : identityPrompt;
      const newProp: Prop = {
        id: propId,
        name,
        category: "character",
        description: trimmed,
        descriptionKo: "",
        appearingClips: [],
        contextPrompts: [],
        designSheetPrompt: sheetPrompt,
        isGenerating: true,
      };

      try {
        // createSessionFromDetection replaces a category's session wholesale
        // (that's what a re-run of storyboard detection wants) — merge with
        // whatever characters already exist so this doesn't wipe them out.
        const existingCharacterProps =
          sessionsRef.current.find((s) => s.type === "character")?.props ?? [];
        await createSessionFromDetection([...existingCharacterProps, newProp], "character");
        // The new card is on screen: the input card can close instead of sitting above a duplicate of itself.
        onCreated?.();

        const res = await fetch("/api/generate_prop_sheet/generate-image", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt: sheetPrompt, aspectRatio: "16:9", customApiKey: customApiKey || undefined }),
        });
        const data = (await res.json()) as { error?: string; imageBase64?: string };
        if (!res.ok) throw new Error(data?.error || "Character image generation failed.");
        if (!data.imageBase64) throw new Error("No image was generated.");

        const url = await uploadPropDesignSheetImage(currentProjectId, propId, data.imageBase64);
        handlePropOrchestratorUpdate({
          propId,
          propName: name,
          category: "character",
          jobId: "local-ip-prompt",
          status: "completed",
          imageUrl: url,
          s3FileName: null,
          progress: 1,
        });
      } catch (err) {
        handlePropOrchestratorUpdate({
          propId,
          propName: name,
          category: "character",
          jobId: "local-ip-prompt",
          status: "failed",
          imageUrl: null,
          s3FileName: null,
          progress: 0,
          error: err instanceof Error ? err.message : "Character generation failed.",
        });
      } finally {
        setIsCreatingIpCharacter(false);
      }
    },
    [currentProjectId, isCreatingIpCharacter, customApiKey, genre, styleKeyword, createSessionFromDetection, handlePropOrchestratorUpdate]
  );

  // IP→영상 전용: handleCreateCharacterFromPrompt와 동일한 패턴으로 아이템(category:
  // "object")을 프롬프트로 즉시 만든다. 캐릭터 쪽과 다른 건 category와 세션 타입뿐.
  const handleCreateItemFromPrompt = useCallback(
    async (prompt: string, customName?: string, onCreated?: () => void) => {
      const trimmed = prompt.trim();
      if (!currentProjectId || !trimmed || isCreatingIpItem) return;
      setIsCreatingIpItem(true);
      setError(null);

      const propId = crypto.randomUUID();
      const name = customName?.trim() || (await resolvePropName(trimmed, "object", customApiKey));
      // Same item sheet prompt as the novel flow (white-background product sheet in the project style).
      const sheetPrompt = getObjectDesignSheetPrompt({ name, description: trimmed }, genre || "Modern", styleKeyword);
      const newProp: Prop = {
        id: propId,
        name,
        category: "object",
        description: trimmed,
        descriptionKo: "",
        appearingClips: [],
        contextPrompts: [],
        designSheetPrompt: sheetPrompt,
        isGenerating: true,
      };

      try {
        const existingItemProps =
          sessionsRef.current.find((s) => s.type === "object")?.props ?? [];
        await createSessionFromDetection([...existingItemProps, newProp], "object");
        onCreated?.();

        const res = await fetch("/api/generate_prop_sheet/generate-image", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt: sheetPrompt, aspectRatio: "16:9", customApiKey: customApiKey || undefined }),
        });
        const data = (await res.json()) as { error?: string; imageBase64?: string };
        if (!res.ok) throw new Error(data?.error || "Item image generation failed.");
        if (!data.imageBase64) throw new Error("No image was generated.");

        const url = await uploadPropDesignSheetImage(currentProjectId, propId, data.imageBase64);
        handlePropOrchestratorUpdate({
          propId,
          propName: name,
          category: "object",
          jobId: "local-ip-prompt",
          status: "completed",
          imageUrl: url,
          s3FileName: null,
          progress: 1,
        });
      } catch (err) {
        handlePropOrchestratorUpdate({
          propId,
          propName: name,
          category: "object",
          jobId: "local-ip-prompt",
          status: "failed",
          imageUrl: null,
          s3FileName: null,
          progress: 0,
          error: err instanceof Error ? err.message : "Item generation failed.",
        });
      } finally {
        setIsCreatingIpItem(false);
      }
    },
    [currentProjectId, isCreatingIpItem, customApiKey, genre, styleKeyword, createSessionFromDetection, handlePropOrchestratorUpdate]
  );

  // IP→영상 전용: 시리즈 캐릭터 마스터를 새 로컬 prop으로 즉시 불러온다. identitySheetRef가
  // 있으면 그 이미지를 바로 쓰고(재생성 없음), 없으면 빈 상태로 추가해서 카드의 기존
  // "생성" 버튼으로 이어서 만들 수 있게 한다.
  const handleLoadMasterCharacterAsNewProp = useCallback(
    async (master: MasterCharacterDocument) => {
      if (!currentProjectId) return;
      const propId = crypto.randomUUID();
      const description = buildMasterAppearanceSeed(master) || master.summary || master.name;
      const newProp: Prop = {
        id: propId,
        name: master.name,
        category: "character",
        description,
        descriptionKo: "",
        appearingClips: [],
        contextPrompts: [],
        designSheetPrompt: description,
        designSheetImageUrl: master.identitySheetRef || undefined,
        masterCharacterId: master.id,
        identitySheetSource: master.identitySheetRef ? "series" : undefined,
        isGenerating: false,
      };
      const existingCharacterProps =
        sessionsRef.current.find((s) => s.type === "character")?.props ?? [];
      await createSessionFromDetection([...existingCharacterProps, newProp], "character");
      setShowMasterCharacterPicker(false);
    },
    [currentProjectId, createSessionFromDetection]
  );

  // Set reference images for a prop (supports multiple images)
  const handleSetReferenceImages = useCallback(
    (sessionId: string, propId: string, images: string[]) => {
      setSessions(prev => {
        const updated = prev.map(s =>
          s.id === sessionId
            ? { ...s, props: s.props.map(p => p.id === propId ? { ...p, referenceImages: images } : p) }
            : s
        );
        setTimeout(() => syncToContext(updated), 0);
        return updated;
      });
      // Persist S3 URLs to Firestore (skip base64 — too large for Firestore)
      if (currentProjectId) {
        const urlRefs = images.filter(img => img.startsWith("http://") || img.startsWith("https://"));
        updateProp(currentProjectId, propId, { referenceImageRefs: urlRefs }).catch(console.error);
      }
    },
    [syncToContext, currentProjectId]
  );

  // Update prop fields and sync to context
  const handleUpdateProp = useCallback(
    (sessionId: string, propId: string, updates: Partial<Prop>) => {
      setSessions(prev => {
        // Only sync if the prop actually exists in this session to avoid
        // stale syncToContext calls from other sessions' orchestrator subscriptions
        const propFound = prev.some(s => s.id === sessionId && s.props.some(p => p.id === propId));
        const updated = prev.map(s =>
          s.id === sessionId
            ? { ...s, props: s.props.map(p => p.id === propId ? { ...p, ...updates } : p) }
            : s
        );
        if (propFound) setTimeout(() => syncToContext(updated), 0);
        return updated;
      });
    },
    [syncToContext]
  );

  // Explicit human-confirmed link between a PropDesigner character and a
  // series-scoped character master (#443). Extracts the prop's canonical ID
  // token from its name (#839 — prop.name is "TOKEN: blurb" once labelled,
  // so the raw name is not a valid token) and writes it into the master's
  // canonicalIds (so downstream prompt matching recognizes it), and seeds
  // the design-sheet prompt from the master's fixed appearance so
  // PropDesigner art stays grounded in the same canonical description used
  // elsewhere in the pipeline.
  const handleLinkMasterCharacter = useCallback(
    async (sessionId: string, propId: string, masterCharacterId: string) => {
      const seriesId = currentProject?.seriesId;
      if (!seriesId) return;

      const prop = sessions.find((s) => s.id === sessionId)?.props.find((p) => p.id === propId);
      if (!prop) return;

      // An empty id means "Not linked" (unlink). A non-empty id must resolve to
      // a known master; bail on an unknown id so we never clear the link by
      // accident (e.g. a stale option not in the loaded list).
      const master = masterCharacterId
        ? masterCharacters.find((m) => m.id === masterCharacterId)
        : undefined;
      if (masterCharacterId && !master) return;
      if (master && master.id === prop.masterCharacterId) return; // no-op re-select

      // While linked, the master's canonical appearance seed is the SINGLE source
      // of truth for this character's appearance and fully REPLACES the prop's own
      // description (mixing the two produced contradictions, e.g. silver vs black
      // hair). The pre-link description is preserved in descriptionBeforeMaster so
      // unlinking restores it.
      const wasLinked = Boolean(prop.masterCharacterId);
      // The prop's own description before any master ever replaced it: the stashed
      // original if currently linked, otherwise the live description.
      const baseDescription = wasLinked ? (prop.descriptionBeforeMaster ?? "") : (prop.description ?? "");

      const newSeed = master ? buildMasterAppearanceSeed(master) : "";
      const nextDescription = master ? newSeed : baseDescription;

      const updates: Partial<Prop> = {
        masterCharacterId: master ? master.id : "",
        description: nextDescription,
        // Stash the original on the first link; keep it while switching masters;
        // clear it on unlink (it has just been restored into description).
        descriptionBeforeMaster: master ? baseDescription : "",
        // The sheet on screen belonged to the previous link, so its provenance
        // no longer holds: a stale "series" would keep the SERIES badge on
        // another master's picture and make Generate force local generation
        // instead of adopting the newly linked master's sheet (#837).
        identitySheetSource: "",
        // Rebuild the design-sheet prompt from whichever description now applies.
        designSheetPrompt: getCharacterDesignSheetPrompt(
          { ...prop, description: nextDescription },
          genre,
          styleKeyword
        ),
      };

      console.log("[PromptDebug] master link change", {
        propId: prop.id,
        propName: prop.name,
        action: master ? `link -> ${master.id} (${master.name})` : "unlink",
        previousMasterId: prop.masterCharacterId || "(none)",
        newSeed: newSeed || "(empty)",
        baseDescription,
        oldDescription: prop.description ?? "",
        newDescription: nextDescription,
        newDesignSheetPrompt: updates.designSheetPrompt,
      });

      // Update local state first so the controlled <select> reflects the
      // selection immediately; the Firestore writes below are best-effort and
      // must not block (or, on failure, silently revert) the visible choice.
      handleUpdateProp(sessionId, propId, updates);

      try {
        if (master) {
          const canonicalToken = extractCanonicalIdToken(prop.name);
          if (canonicalToken) {
            await linkMasterCharacterCanonicalId(seriesId, master.id, canonicalToken);
          }
        }
        if (currentProjectId) {
          await updateProp(currentProjectId, propId, updates);
        }
      } catch (err) {
        console.error("Failed to persist character master link:", err);
      }
    },
    [currentProject?.seriesId, masterCharacters, sessions, genre, styleKeyword, handleUpdateProp, currentProjectId]
  );

  // Resolve a series identity sheet and adopt it locally instead of generating
  // (#837 base characters, #842 variants adopting their own promoted sheet).
  // A variant adopts only from its own exact canonical-ID-token entry in
  // variantIdentitySheets — never the base's identitySheetRef, which would
  // put the wrong age/outfit/expression on it (#838). Returns true if the
  // prop now has a resolved (series) sheet and generation was skipped.
  const tryResolveSeriesIdentitySheet = useCallback(
    async (sessionId: string, propId: string): Promise<boolean> => {
      const prop = sessions.find((s) => s.id === sessionId)?.props.find((p) => p.id === propId);
      if (!prop) return false;

      const seriesId = currentProject?.seriesId;
      if (!prop.masterCharacterId || !seriesId) return false;

      let variantToken: string | undefined;
      if (prop.isVariant) {
        const token = extractCanonicalIdToken(prop.name);
        if (!token) return false; // no derivable token — anchor, never fuzzy-match
        variantToken = token;
      }

      try {
        const identitySheet = await getIdentitySheet(seriesId, prop.masterCharacterId, variantToken);
        if (!identitySheet) return false;

        const urlWithCacheBust = `${identitySheet.identitySheetRef}?t=${Date.now()}`;
        handleUpdateProp(sessionId, propId, {
          designSheetImageUrl: urlWithCacheBust,
          designSheetImageBase64: "",
          designSheetPrompt: identitySheet.identitySheetPrompt || "",
          identitySheetSource: "series",
          // An adopted sheet is a sheet: it belongs in the asset sidebar on the
          // same terms as a locally generated one, which is auto-pushed.
          pushedToAssets: true,
        });

        if (currentProjectId) {
          await updateProp(currentProjectId, propId, {
            designSheetImageRef: identitySheet.identitySheetRef,
            designSheetPrompt: identitySheet.identitySheetPrompt || "",
            identitySheetSource: "series",
            pushedToAssets: true,
          });
        }

        toast({
          variant: "success",
          title: t("charsheet_toast_series_sheet"),
          description: `${prop.name}${t("charsheet_toast_series_sheet_desc_suffix")}`,
        });
        return true;
      } catch (error) {
        console.error("Failed to resolve series identity sheet:", error);
        return false;
      }
    },
    [sessions, currentProject?.seriesId, currentProjectId, handleUpdateProp, toast, t]
  );

  // Stable wrapper for the list view: this one is read inside `useCallback`
  // dependency arrays down there, so an inline arrow would rebuild the generate
  // and batch-generate handlers on every render.
  const handleTryResolveSeriesIdentitySheet = useCallback(
    (propId: string): Promise<boolean> => {
      const sessionId = sessionIdByPropId.get(propId);
      if (!sessionId) return Promise.resolve(false);
      return tryResolveSeriesIdentitySheet(sessionId, propId);
    },
    [sessionIdByPropId, tryResolveSeriesIdentitySheet]
  );

  // Promote the currently-generated local sheet to the series master, so every
  // other project linked to this character resolves onto the same identity
  // sheet. Never called automatically — only from this explicit user action
  // (#443 invariant). A variant promotes under its own exact canonical-ID
  // token into variantIdentitySheets, never into the base's identitySheetRef
  // (#842); a variant with no derivable token cannot promote.
  const handlePromoteToSeriesMaster = useCallback(
    async (sessionId: string, propId: string) => {
      const prop = sessions.find((s) => s.id === sessionId)?.props.find((p) => p.id === propId);
      const seriesId = currentProject?.seriesId;
      const designSheetUrl = prop?.designSheetImageUrl;
      if (!prop?.masterCharacterId || !seriesId || !designSheetUrl) {
        return;
      }

      let variantToken: string | undefined;
      if (prop.isVariant) {
        const token = extractCanonicalIdToken(prop.name);
        if (!token) return;
        variantToken = token;
      }

      setIsPromoting((prev) => ({ ...prev, [propId]: true }));
      try {
        await promoteSheetToMaster(seriesId, prop.masterCharacterId, {
          identitySheetRef: designSheetUrl,
          prompt: prop.designSheetPrompt,
          variantToken,
        });

        handleUpdateProp(sessionId, propId, { identitySheetSource: "series" });
        if (currentProjectId) {
          await updateProp(currentProjectId, propId, { identitySheetSource: "series" });
        }

        setMasterCharacters((prev) =>
          prev.map((m) =>
            m.id === prop.masterCharacterId
              ? variantToken
                ? {
                    ...m,
                    variantIdentitySheets: {
                      ...m.variantIdentitySheets,
                      [variantToken]: { ref: designSheetUrl, prompt: prop.designSheetPrompt },
                    },
                  }
                : { ...m, identitySheetRef: designSheetUrl, identitySheetPrompt: prop.designSheetPrompt }
              : m
          )
        );

        toast({
          variant: "success",
          title: t("charsheet_toast_promoted"),
          description: `${prop.name}${t("charsheet_toast_promoted_desc_suffix")}`,
        });
      } catch (error) {
        console.error("Failed to promote sheet to series master:", error);
        toast({
          variant: "destructive",
          title: t("charsheet_toast_promote_failed"),
          description: error instanceof Error ? error.message : t("charsheet_toast_promote_failed_desc"),
        });
      } finally {
        setIsPromoting((prev) => ({ ...prev, [propId]: false }));
      }
    },
    [sessions, currentProject?.seriesId, currentProjectId, handleUpdateProp, toast, t]
  );

  // Update prop name in memory + persist to Firestore
  const handleRenameProp = useCallback(
    async (sessionId: string, propId: string, newName: string) => {
      setSessions(prev => {
        const updated = prev.map(s =>
          s.id === sessionId
            ? { ...s, props: s.props.map(p => p.id === propId ? { ...p, name: newName } : p) }
            : s
        );
        setTimeout(() => syncToContext(updated), 0);
        return updated;
      });
      if (currentProjectId) {
        await updateProp(currentProjectId, propId, { name: newName });
      }
    },
    [syncToContext, currentProjectId]
  );

  // Delete a single prop from a session (removes from UI, Firestore, and S3)
  const handleDeleteProp = useCallback(
    async (sessionId: string, propId: string) => {
      setSessions(prev => {
        const updated = prev.map(s =>
          s.id === sessionId
            ? { ...s, props: s.props.filter(p => p.id !== propId) }
            : s
        );
        setTimeout(() => syncToContext(updated), 0);
        return updated;
      });
      if (currentProjectId) {
        await Promise.all([
          fetch("/api/mithril/s3/image", {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ projectId: currentProjectId, imageType: "prop", propId }),
          }).catch(console.error),
          deleteProp(currentProjectId, propId).catch(console.error),
        ]);
      }
    },
    [syncToContext, currentProjectId]
  );

  // Clear all sessions (local state + context + Firestore)
  const handleClearAll = useCallback(async (sessionId?: string) => {
    if (process.env.NODE_ENV !== "production") {
      console.log("[PropDesigner][handleClearAll] invoked", {
        sessionId: sessionId || null,
        sessions: sessions.length,
        totalProps: allProps.length,
      });
    }
    if (sessionId) {
      // Clear a specific session
      setSessions(prev => {
        const updated = prev.filter(s => s.id !== sessionId);
        if (process.env.NODE_ENV !== "production") {
          console.log("[PropDesigner][handleClearAll] session_cleared", {
            remainingSessions: updated.length,
            removedSessionId: sessionId,
          });
        }
        setTimeout(() => syncToContext(updated), 0);
        return updated;
      });
    } else {
      // Clear all
      if (process.env.NODE_ENV !== "production") {
        const totalProps = allProps.length;
        const withUrl = allProps.filter(p => !!p.designSheetImageUrl).length;
        const withBase64 = allProps.filter(p => !!p.designSheetImageBase64).length;
        const withRefs = allProps.filter(p => (p.referenceImages?.length || 0) > 0).length;
        console.log("[PropDesigner][clearAll]", {
          sessions: sessions.length,
          totalProps,
          withUrl,
          withBase64,
          withRefs,
          hasProject: !!currentProjectId,
        });
      }
      setSessions([]);
      setCharacterSessionCount(0);
      setObjectSessionCount(0);
      await clearPropDesignerData();
    }
  }, [clearPropDesignerData, syncToContext]);

  // Generate a preview image for a specific clip using its imagePrompt
  const handleRequestImageSample = useCallback(async (sceneIndex: number, clipIndex: number) => {
    const scene = activeScenes[sceneIndex];
    if (!scene) return;
    const clip = scene.clips[clipIndex];
    if (!clip) return;

    const prompt = clip.imagePrompt;
    if (!prompt) return;

    const response = await fetch("/api/generate_prop_sheet/generate-image", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt,
        aspectRatio: "16:9",
        customApiKey: customApiKey || undefined,
      }),
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      console.error("[PropDesigner] Image sample generation failed:", errorData);
      return;
    }

    const data = await response.json();
    if (data.imageBase64) {
      const key = `${sceneIndex}-${clipIndex}`;
      setGeneratedClipImages(prev => ({ ...prev, [key]: `data:image/png;base64,${data.imageBase64}` }));
    }
  }, [activeScenes, customApiKey]);

  // JSON file input ref for session import
  const jsonInputRef = useRef<HTMLInputElement>(null);

  // Export session as JSON
  // 저장 / 내보내기 / 삭제 in the page header, like the character page. Every edit is already saved as it happens;
  // 저장 writes the whole snapshot again and says so.
  const [itemsSaveState, setItemsSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const handleSaveItems = useCallback(async () => {
    if (itemsSaveState === "saving") return;
    setItemsSaveState("saving");
    try {
      await persistPropDesignerSnapshot(sessionsRef.current);
      setItemsSaveState("saved");
      toast({ variant: "success", title: t("propdesigner_saved_toast") });
    } catch (err) {
      console.error("[PropDesigner] save failed", err);
      setItemsSaveState("idle");
      toast({ variant: "destructive", title: t("propdesigner_save_failed") });
    }
  }, [itemsSaveState, persistPropDesignerSnapshot, toast, t]);

  const handleExportSession = useCallback(() => {
    const exportData = {
      version: "2.0",
      exportedAt: new Date().toISOString(),
      settings: { styleKeyword, genre },
      detectedIds: detectedIds.map(d => ({ id: d.id, category: d.category, clipIds: d.clipIds, contexts: d.contexts, occurrences: d.occurrences })),
      props: allProps.map(p => ({
        id: p.id, name: p.name, category: p.category, description: p.description, descriptionKo: p.descriptionKo,
        csvDescription: p.csvDescription, appearingClips: p.appearingClips, contextPrompts: p.contextPrompts,
        designSheetPrompt: p.designSheetPrompt, designSheetImageUrl: p.designSheetImageUrl, referenceImages: p.referenceImages,
        age: p.age, gender: p.gender, genderSource: p.genderSource, genderEvidence: p.genderEvidence, hairColor: p.hairColor, hairStyle: p.hairStyle, eyeColor: p.eyeColor,
        personality: p.personality, role: p.role, isVariant: p.isVariant, variantDetails: p.variantDetails, variantVisuals: p.variantVisuals,
      })),
      sessions: sessions.map(s => ({
        id: s.id, name: s.name, type: s.type, timestamp: s.timestamp,
        propIds: s.props.map(p => p.id),
      })),
    };

    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `propdesigner_session_${new Date().toISOString().split("T")[0]}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }, [styleKeyword, genre, detectedIds, allProps, sessions]);

  // Import session from JSON
  const handleImportSession = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      try {
        const text = event.target?.result as string;
        const session = JSON.parse(text);

        // Validate session structure
        if (!session.props || !Array.isArray(session.props)) {
          setError("Invalid session file: missing props array");
          return;
        }

        // Load settings
        if (session.settings) {
          if (session.settings.styleKeyword) setStyleKeyword(session.settings.styleKeyword);
          if (session.settings.genre) setGenre(session.settings.genre);
        }

        // Load detected IDs
        if (session.detectedIds && Array.isArray(session.detectedIds)) {
          setDetectedIds(session.detectedIds);
        }

        // Load props
        const loadedProps: Prop[] = session.props.map((p: Record<string, unknown>) => ({
          id: (p.id as string) || crypto.randomUUID(),
          name: (p.name as string) || "",
          category: (p.category as "character" | "object") || "object",
          description: (p.description as string) || "",
          descriptionKo: (p.descriptionKo as string) || "",
          csvDescription: p.csvDescription as string | undefined,
          appearingClips: (p.appearingClips as string[]) || [],
          contextPrompts: (p.contextPrompts as { clipId: string; text: string }[]) || [],
          designSheetPrompt: (p.designSheetPrompt as string) || "",
          designSheetImageUrl: p.designSheetImageUrl as string | undefined,
          referenceImages: p.referenceImages as string[] | undefined,
          age: p.age as string | undefined,
          gender: p.gender as string | undefined,
          genderSource: p.genderSource as 'source' | 'unset' | undefined,
          genderEvidence: p.genderEvidence as string | undefined,
          hairColor: p.hairColor as string | undefined,
          hairStyle: p.hairStyle as string | undefined,
          eyeColor: p.eyeColor as string | undefined,
          personality: p.personality as string | undefined,
          role: p.role as string | undefined,
          isVariant: p.isVariant as boolean | undefined,
          variantDetails: p.variantDetails as string | undefined,
          variantVisuals: p.variantVisuals as string | undefined,
          isGenerating: false,
        }));

        // Restore sessions from export or create legacy sessions from flat props
        if (session.sessions && Array.isArray(session.sessions)) {
          const propsMap = new Map(loadedProps.map(p => [p.id, p]));
          const importedSessions: DetectionSession[] = session.sessions.map((s: { id: string; name: string; type: "character" | "object"; timestamp: number; propIds: string[] }) => ({
            id: s.id,
            name: s.name,
            type: s.type,
            timestamp: s.timestamp,
            isMinimized: true,
            props: (s.propIds || []).map((id: string) => propsMap.get(id)).filter(Boolean) as Prop[],
          }));
          setSessions(importedSessions);
          setCharacterSessionCount(importedSessions.filter(s => s.type === "character").length);
          setObjectSessionCount(importedSessions.filter(s => s.type === "object").length);
        } else {
          // Legacy v1.0 format: create sessions from flat props
          const importedSessions: DetectionSession[] = [];
          const characterProps = loadedProps.filter(p => p.category === "character");
          const objectProps = loadedProps.filter(p => p.category === "object");
          if (characterProps.length > 0) {
            importedSessions.push({ id: crypto.randomUUID(), name: "Character Sheet #1", type: "character", props: characterProps, timestamp: Date.now(), isMinimized: true });
          }
          if (objectProps.length > 0) {
            importedSessions.push({ id: crypto.randomUUID(), name: "Object Sheet #1", type: "object", props: objectProps, timestamp: Date.now(), isMinimized: true });
          }
          setSessions(importedSessions);
          setCharacterSessionCount(characterProps.length > 0 ? 1 : 0);
          setObjectSessionCount(objectProps.length > 0 ? 1 : 0);
        }

        setError(null);
      } catch (err) {
        setError(t("propdesigner_parse_session_failed_prefix") + (err instanceof Error ? err.message : t("propdesigner_unknown_error")));
      }
    };

    reader.readAsText(file);
    if (e.target) e.target.value = "";
  }, [t]);

  // Check if storyboard is available (from context or imported CSV)
  const hasStoryboard = activeScenes && activeScenes.length > 0;
  // Manually-added IDs (Advanced Settings > "수동 ID 추가") also populate detectedIds
  // with zero occurrences even with no storyboard (see the ID-detection effect above) —
  // the detect/generate panel below needs to show for those too, or there is no way to
  // ever act on a manually-added character/item in a storyboard-less flow like IP → 영상.
  // IP→영상은 detectedIds를 전혀 쓰지 않는다(프롬프트/불러오기로 바로 세션에 prop을
  // 추가) — 캐릭터 목록 자체가 생성 UI("새 캐릭터 생성" 버튼)를 겸하므로 prop이 하나도
  // 없는 새 프로젝트에서도 항상 이 패널을 보여줘야 한다(그래야 첫 캐릭터를 만들 수 있음).
  const hasWorkableProps = hasStoryboard || detectedIds.length > 0 || isIpToVideo;
  const hasContextStoryboard = storyboardGenerator.scenes && storyboardGenerator.scenes.length > 0;

  // IP→영상 (#11): split the flat "Characters and Items" list into two sequential
  // sections so the confirm flow reads character → item instead of everything mixed.
  const ipCharacterProps = useMemo(
    () => (isIpToVideo ? visibleProps.filter((p) => p.category === "character") : []),
    [isIpToVideo, visibleProps]
  );
  const ipItemProps = useMemo(
    () => (isIpToVideo ? visibleProps.filter((p) => p.category === "object") : []),
    [isIpToVideo, visibleProps]
  );

  // Calculate total clips from active scenes
  const totalClips = activeScenes.reduce((acc, scene) => acc + scene.clips.length, 0);

  return (
    <div className="w-full space-y-6">
      {/* Header — same blue-bar "이름 (N)" header as the character page, with the list / grid switch */}
      <div>
        {isIpToVideo ? (
          <>
            <h2 className="text-2xl font-bold mb-2 text-center">{t("propdesigner_ip_page_title")}</h2>
            <p className="text-gray-500 dark:text-gray-400 text-sm text-center">{t("propdesigner_ip_page_subtitle")}</p>
          </>
        ) : (
          <SheetSectionHeader
            id="sheet-own-items"
            title={t("sheetgrid_items")}
            count={visibleProps.filter((p) => p.category === "object").length}
          >
            <SheetViewToggle view={itemsView} onChange={changeItemsView} />
            <div ref={setBatchSlot} className="contents" />
            <button
              type="button"
              onClick={handleExportSession}
              disabled={allProps.length === 0}
              title={t("propdesigner_export_session_title")}
              className="flex items-center gap-2 rounded-lg bg-gray-600 px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-gray-700 disabled:opacity-50"
            >
              <FileDown className="h-4 w-4" />
              <span>{t("propdesigner_export")}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                if (window.confirm(t("propdesigner_clear_all_confirm"))) void handleClearAll();
              }}
              disabled={allProps.length === 0}
              title={t("propdesigner_clear_all_title")}
              aria-label={t("propdesigner_clear_all")}
              className="flex items-center gap-2 rounded-lg bg-red-600 px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-red-700 disabled:opacity-50"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </SheetSectionHeader>
        )}

        {/* CSV import and session tools (hidden) */}
        <div className="hidden items-center gap-4">
          {/* CSV Import Button */}
          <div>
            <input
              ref={csvInputRef}
              type="file"
              accept=".csv"
              onChange={handleCSVImport}
              className="hidden"
            />
            <button
              onClick={() => (isMockPipelineEnabled() ? void handleLoadMockCharacters() : csvInputRef.current?.click())}
              className="px-3 py-1.5 bg-white/[0.04] hover:bg-white/[0.08] text-white/70 hover:text-white border border-white/[0.14] hover:border-white/[0.24] rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
            >
              <svg
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
                className="w-4 h-4"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5"
                />
              </svg>
              {t("propdesigner_import_csv")}
            </button>
          </div>

          {/* Session Export/Import Buttons */}
          <div className="flex items-center gap-1 border-l border-white/[0.14] pl-4">
            <button
              onClick={handleExportSession}
              disabled={sessions.length === 0}
              className="px-2 py-1.5 bg-white/[0.04] hover:bg-white/[0.08] disabled:opacity-40 text-white/70 hover:text-white border border-white/[0.14] hover:border-white/[0.24] rounded-lg text-xs font-medium transition-colors flex items-center gap-1"
              title={t("propdesigner_export_session_title")}
            >
              <svg
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
                className="w-3.5 h-3.5"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5M16.5 12 12 16.5m0 0L7.5 12m4.5 4.5V3"
                />
              </svg>
              {t("propdesigner_export")}
            </button>
            <input
              ref={jsonInputRef}
              type="file"
              accept=".json"
              onChange={handleImportSession}
              className="hidden"
            />
            <button
              onClick={() => jsonInputRef.current?.click()}
              className="px-2 py-1.5 bg-white/[0.04] hover:bg-white/[0.08] text-white/70 hover:text-white border border-white/[0.14] hover:border-white/[0.24] rounded-lg text-xs font-medium transition-colors flex items-center gap-1"
              title={t("propdesigner_import_session_title")}
            >
              <svg
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
                className="w-3.5 h-3.5"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5"
                />
              </svg>
              {t("propdesigner_import")}
            </button>
          </div>
        </div>
      </div>

      {/* Advanced Settings — Character Labeling, Genre, Style Profile. Storyboard-based
          types only: for IP→영상 this used to end up double-nested (an outer "Advanced
          Settings" collapsible wrapping an inner one, StyleProfilePanel's own, with
          nothing else inside once labeling/genre/manual-ID were hidden per-type below) —
          render StyleProfilePanel directly instead, see the isIpToVideo branch below. */}
      {!isIpToVideo && (
      <Card className="bg-gray-800/50 border-gray-700 rounded-lg">
        <Button
          variant="ghost"
          onClick={() => setShowAdvancedSettings((v) => !v)}
          className="w-full h-auto flex items-center justify-between px-4 py-3 text-left"
          aria-expanded={showAdvancedSettings}
        >
          <span className="text-sm font-bold text-gray-200 flex items-center gap-2">
            <Settings2 className="w-4 h-4" />
            {t("propdesigner_style_settings")}
          </span>
          <ChevronDown
            className={`w-4 h-4 text-gray-400 transition-transform ${showAdvancedSettings ? "rotate-180" : ""}`}
          />
        </Button>
        {showAdvancedSettings && (
          <div className="px-4 pb-4 pt-4 border-t border-gray-700 space-y-4">
            {/* Style Profile Panel — moved above the other items (#1) so the style
                reference set at project start is the first thing seen here. */}
            {currentProjectId && (
              <StyleProfilePanel
                projectId={currentProjectId}
                profile={styleProfile}
                onSave={handleSaveStyleProfile}
              />
            )}

            {/* Character Labeling + Genre selector */}
            <div className="flex items-center gap-4 flex-wrap">
              {characterLabelingStageId !== undefined && (
                <button
                  onClick={() => setCurrentStage(characterLabelingStageId)}
                  className="min-h-[44px] px-3 py-1.5 bg-white/[0.04] hover:bg-white/[0.08] text-white/70 hover:text-white border border-white/[0.14] hover:border-white/[0.24] rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
                  title={t("propdesigner_character_labeling_hint")}
                >
                  <Tag className="w-4 h-4" />
                  {t("propdesigner_character_labeling")}
                </button>
              )}
              {storyboardStageId !== undefined && (
                <button
                  onClick={() => setCurrentStage(storyboardStageId)}
                  className="min-h-[44px] px-3 py-1.5 bg-white/[0.04] hover:bg-white/[0.08] text-white/70 hover:text-white border border-white/[0.14] hover:border-white/[0.24] rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
                  title={t("propdesigner_view_storyboard_hint")}
                >
                  <LayoutGrid className="w-4 h-4" />
                  {t("propdesigner_view_storyboard")}
                </button>
              )}

              <div className="flex items-center gap-2">
                <label className="text-xs font-bold text-gray-500 uppercase">{t("propdesigner_genre_prefix")}</label>
                <select
                  value={genre}
                  onChange={(e) => setGenre(e.target.value)}
                  className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm text-gray-300 focus:ring-1 focus:ring-teal-500 outline-none w-40"
                >
                  {/* A CSV import or auto-detect can set a value outside the preset
                      list — surface it instead of silently discarding it. */}
                  {!(GENRE_OPTIONS as readonly string[]).includes(genre) && genre && (
                    <option value={genre}>{genre}</option>
                  )}
                  {GENRE_OPTIONS.map((g) => (
                    <option key={g} value={g}>{g}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* Add manual ID */}
            <div>
              <label className="text-xs font-bold text-gray-500 uppercase block mb-1.5">{t("propdesigner_add_manual_id")}</label>
              <div className="flex items-center gap-2">
                <Input
                  type="text"
                  value={newIdInput}
                  onChange={(e) => setNewIdInput(e.target.value.toUpperCase())}
                  onKeyDown={(e) => {
                    if (e.key !== "Enter") return;
                    const trimmed = newIdInput.trim().toUpperCase().replace(/\s+/g, "_");
                    if (!trimmed) return;
                    handleAddManualId(trimmed, newIdCategory);
                    setNewIdInput("");
                  }}
                  placeholder="ADD_NEW_ID"
                  className="flex-1 max-w-xs h-auto bg-gray-900 border-gray-700 rounded px-2 py-1.5 !text-xs font-mono text-gray-300 placeholder-gray-600 focus-visible:ring-teal-500"
                />
                <Button
                  variant="outline"
                  onClick={() => setNewIdCategory((c) => (c === "character" ? "object" : "character"))}
                  className={`h-auto px-2 py-1.5 rounded-lg text-[10px] font-semibold ${
                    newIdCategory === "character"
                      ? "bg-[#619CD1]/15 border-[#619CD1]/50 text-[#619CD1] hover:bg-[#619CD1]/15"
                      : "bg-amber-500/15 border-amber-500/50 text-amber-400 hover:bg-amber-500/15"
                  }`}
                  title={t("propdesigner_toggle_category")}
                >
                  {newIdCategory === "character" ? t("propdesigner_characters") : t("propdesigner_items")}
                </Button>
                <Button
                  onClick={() => {
                    const trimmed = newIdInput.trim().toUpperCase().replace(/\s+/g, "_");
                    if (!trimmed) return;
                    handleAddManualId(trimmed, newIdCategory);
                    setNewIdInput("");
                  }}
                  disabled={!newIdInput.trim()}
                  className="h-auto px-2 py-1.5 rounded-lg text-xs font-semibold bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-40"
                >
                  {t("propdesigner_add")}
                </Button>
              </div>
              <p className="text-[9px] text-gray-600 mt-1">{t("propdesigner_add_manual_id_hint")}</p>
            </div>
          </div>
        )}
      </Card>
      )}

      {/* IP→영상: Style Profile is the only thing Advanced Settings ever held for this
          type, so skip the outer collapsible entirely and render its own header/toggle
          directly — no more expand-a-box-to-find-another-box. */}
      {isIpToVideo && currentProjectId && (
        <StyleProfilePanel
          projectId={currentProjectId}
          profile={styleProfile}
          onSave={handleSaveStyleProfile}
        />
      )}

      {/* Error display */}
      {error && (
        <Card className="bg-red-900/30 border-red-700 rounded-lg p-4 text-red-300 text-sm">
          {error}
          <Button
            variant="ghost"
            onClick={() => setError(null)}
            className="min-h-[44px] ml-4 px-2 inline-flex items-center text-red-400 hover:text-red-300 hover:bg-transparent"
          >
            {t("propdesigner_dismiss")}
          </Button>
        </Card>
      )}


      {/* IP→영상: 시리즈 캐릭터 불러오기 (스토리보드 CSV 불필요).
          캐릭터/아이템 프롬프트 카드는 더 이상 여기 없음 — 각 섹션 헤더의 "새 캐릭터/아이템 생성"
          버튼(간편 모드 토글이 있던 자리)을 누르면 리스트 맨 위에 빈 카드가 생기고 거기서
          바로 프롬프트를 입력하는 방식으로 옮겼다(사용자 요청, 목록 자체가 생성 UI가 됨). */}
      {isIpToVideo && (
        <div className="flex flex-col gap-4">
          {currentProject?.seriesId && (
            <Card className="bg-gray-800/50 border-white/10 rounded-xl p-5 space-y-3 shadow-sm">
              <p className="text-sm font-bold text-gray-200">{t("propdesigner_ip_load_master_title")}</p>
              {masterCharacters.length === 0 ? (
                <p className="text-xs text-gray-500">{t("propdesigner_ip_load_master_empty")}</p>
              ) : (
                <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 max-h-64 overflow-y-auto">
                  {masterCharacters.map((master) => (
                    <button
                      key={master.id}
                      onClick={() => void handleLoadMasterCharacterAsNewProp(master)}
                      className="group flex flex-col items-center gap-1 rounded-lg border border-gray-700 hover:border-teal-500 bg-gray-900 p-2 transition-colors min-h-[44px]"
                      title={master.name}
                    >
                      <div className="w-full aspect-square rounded-md overflow-hidden bg-gray-800 flex items-center justify-center">
                        {master.identitySheetRef ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={master.identitySheetRef} alt={master.name} className="w-full h-full object-cover" />
                        ) : (
                          <span className="text-gray-600 text-xs">—</span>
                        )}
                      </div>
                      <span className="text-[11px] text-gray-300 group-hover:text-white truncate w-full text-center">
                        {master.name}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {/* No storyboard warning with CSV import option */}
      {!isIpToVideo && !hasStoryboard && (
        <Card className="bg-gray-800/50 border-gray-700 rounded-lg p-8 text-center space-y-4">
          <div className="text-gray-400">
            <svg
              xmlns="http://www.w3.org/2000/svg"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={1}
              stroke="currentColor"
              className="w-16 h-16 mx-auto mb-4 text-gray-600"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z"
              />
            </svg>
            <p className="text-lg font-bold text-gray-300 mb-2">{t("propdesigner_no_storyboard_data")}</p>
            <p className="text-sm text-gray-500 mb-4">
              {t("propdesigner_no_storyboard_hint")}
            </p>
          </div>
          <Button
            onClick={() => (isMockPipelineEnabled() ? void handleLoadMockCharacters() : csvInputRef.current?.click())}
            className="h-auto rounded-full px-6 py-3 bg-[#619CD1] hover:bg-[#4A85BA] text-sm font-semibold inline-flex items-center gap-2"
          >
            <svg
              xmlns="http://www.w3.org/2000/svg"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={1.5}
              stroke="currentColor"
              className="w-5 h-5"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5"
              />
            </svg>
            {t("propdesigner_import_storyboard_csv")}
          </Button>
        </Card>
      )}

      {/* Data source indicator - show when using imported CSV */}
      {hasImportedScenes && (
        <Card className="bg-teal-900/30 border-teal-700 rounded-lg px-4 py-2 text-teal-300 text-sm flex items-center justify-between">
          <div className="flex items-center gap-4">
            <span>
              {t("propdesigner_using_imported_csv_prefix")}{totalClips}{t("propdesigner_using_imported_csv_suffix")}
            </span>
            {csvGenre && (
              <span className="text-xs text-teal-400">
                • {t("propdesigner_genre_prefix")}{csvGenre}
              </span>
            )}
          </div>
          <Button
            variant="ghost"
            onClick={() => {
              setImportedScenes([]);
              setCsvGenre(null);
              setImportVersion(0);
              if (csvInputRef.current) csvInputRef.current.value = "";
            }}
            className="h-auto p-0 text-[#619CD1] hover:text-[#7FB3E0] hover:bg-transparent text-xs font-semibold"
          >
            {t("propdesigner_clear_import")}
          </Button>
        </Card>
      )}

      {hasWorkableProps && (
        <>
          <style>{`
            @keyframes propdesigner-shimmer-text {
              0% { background-position: 200% 0; }
              100% { background-position: -200% 0; }
            }
            @keyframes propdesigner-label-fade-in {
              from { opacity: 0; transform: translateY(2px); }
              to { opacity: 1; transform: translateY(0); }
            }
          `}</style>
          {/* 아이템 시트 전체 생성 — lives in the app's left sidebar (portal), not in this
              panel. Runs object-category detection/sheet generation ONLY; characters are
              never touched (they have their own detect button in DetectionPanel).
              Storyboard-driven detection has no meaning for IP→영상. */}
          {!isIpToVideo && (
          <StageSidebarPortal>
            <div className="flex flex-col gap-1.5">
              <Button
                onClick={() => (isAnalyzingCharacters || isAnalyzingObjects ? handleCancelDetectAll() : void handleDetectObjects())}
                onMouseEnter={() => setIsHoveringDetectAll(true)}
                onMouseLeave={() => setIsHoveringDetectAll(false)}
                disabled={!(isAnalyzingCharacters || isAnalyzingObjects) && itemIdCount === 0}
                className={`h-auto w-full rounded-full px-3 py-2 disabled:opacity-40 text-xs font-semibold flex items-center justify-center gap-1.5 ${
                  isAnalyzingCharacters || isAnalyzingObjects
                    ? isHoveringDetectAll
                      ? "bg-red-500 hover:bg-red-400"
                      : "bg-[#619CD1] hover:bg-[#619CD1]"
                    : "bg-[#619CD1] hover:bg-[#4A85BA]"
                }`}
                title={isAnalyzingCharacters || isAnalyzingObjects ? t("propdesigner_stop_analyzing") : t("propdesigner_generate_item_sheets_hint")}
              >
                {isAnalyzingCharacters || isAnalyzingObjects ? (
                  isHoveringDetectAll ? (
                    <>
                      <svg xmlns="http://www.w3.org/2000/svg" className="w-3 h-3" viewBox="0 0 24 24" fill="currentColor">
                        <rect x="6" y="6" width="12" height="12" rx="1.5" />
                      </svg>
                      {t("propdesigner_stop_analyzing")}
                    </>
                  ) : (
                    <>
                      <svg className="animate-spin h-3 w-3" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                      <DetectAllStatusText
                        labels={[
                          t("propdesigner_analyzing"),
                          t("propdesigner_analyzing_alt1"),
                          t("propdesigner_analyzing_alt2"),
                        ]}
                      />
                    </>
                  )
                ) : (
                  <>
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3 h-3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9.813 15.904 9 18.75l-.813-2.846a4.5 4.5 0 0 0-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 0 0 3.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 0 0 3.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 0 0-3.09 3.09ZM18.259 8.715 18 9.75l-.259-1.035a3.375 3.375 0 0 0-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 0 0 2.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 0 0 2.456 2.456L21.75 6l-1.035.259a3.375 3.375 0 0 0-2.456 2.456Z" />
                    </svg>
                    {t("propdesigner_generate_item_sheets")} ({itemIdCount})
                  </>
                )}
              </Button>
              <p className="text-[10px] leading-snug text-white/45">{t("propdesigner_generate_item_sheets_hint")}</p>
            </div>
          </StageSidebarPortal>
          )}

          {/* Storyboard Table (hidden) */}
          {false && (
            <StoryboardTable
              scenes={activeScenes}
              totalClips={totalClips}
              onRequestImageSample={handleRequestImageSample}
              generatedImages={generatedClipImages}
            />
          )}

          {/* Sheet region: the expanded detected-ID sidebar overlays the sheet (#595),
              so the two share a positioning context. Collapsed, the rail must not cover
              the sheet, so the sheet reserves its width instead. */}
          <div className="relative">
          {/* Detected-ID overlay panel removed — character/item sheets are driven from the
              left sidebar and the character sheet stage. */}

          {/* Character & item sheet — inline in the page body (#732).
              IP→영상 (#11): split into "1. 캐릭터" / "2. 아이템" sections instead of one
              combined "Characters and Items" list, so the confirm flow reads as a
              sequence rather than a flat pile. Storyboard-based types keep the single
              combined view unchanged. */}
          <div>
          {isIpToVideo ? (
            <div className="flex flex-col gap-6">
              <PropListView
                props={ipCharacterProps}
                genre={genre}
                styleKeyword={styleKeyword}
                projectId={currentProjectId || undefined}
                customApiKey={customApiKey || undefined}
                onGenerateImage={(propId, prompt, refs) => handleGenerateImage(sessionIdByPropId.get(propId)!, propId, prompt, refs)}
                onSetReferenceImages={(propId, images) => handleSetReferenceImages(sessionIdByPropId.get(propId)!, propId, images)}
                onUpdateProp={(propId, updates) => handleUpdateProp(sessionIdByPropId.get(propId)!, propId, updates)}
                onSaveName={(propId, newName) => handleRenameProp(sessionIdByPropId.get(propId)!, propId, newName)}
                title={`${t("propdesigner_ip_section_characters")}${ipCharacterProps.some((p) => p.designSheetImageUrl) ? " ✓" : ""}`}
                accentColor="purple"
                isIpToVideo
                isEasyMode={isEasyMode}
                onToggleEasyMode={setIsEasyMode}
                customTemplates={customTemplates}
                onAddToTemplates={handleAddToTemplates}
                onDeleteCustomTemplate={handleDeleteCustomTemplate}
                onDeleteProp={(propId) => handleDeleteProp(sessionIdByPropId.get(propId)!, propId)}
                masterCharacters={masterCharacters}
                onLinkMasterCharacter={(propId, masterCharacterId) =>
                  handleLinkMasterCharacter(sessionIdByPropId.get(propId)!, propId, masterCharacterId)
                }
                onPromoteToSeriesMaster={(propId) =>
                  handlePromoteToSeriesMaster(sessionIdByPropId.get(propId)!, propId)
                }
                isPromoting={isPromoting}
                onTryResolveSeriesIdentitySheet={handleTryResolveSeriesIdentitySheet}
                onCreateFromPrompt={handleCreateCharacterFromPrompt}
                isCreatingFromPrompt={isCreatingIpCharacter}
                createDraftLabel={t("propdesigner_ip_new_character")}
                createDraftPlaceholder={t("propdesigner_ip_create_prompt_placeholder")}
              />
              {/* #4-issue-list item 7: nudge toward the next step once a character has
                  an image, instead of leaving the user to guess what to do next. */}
              {ipCharacterProps.some((p) => p.designSheetImageUrl) && (
                <p className="text-sm text-gray-400 -mt-3">
                  {t("propdesigner_ip_character_next_hint")}
                </p>
              )}
              <PropListView
                props={ipItemProps}
                genre={genre}
                styleKeyword={styleKeyword}
                projectId={currentProjectId || undefined}
                customApiKey={customApiKey || undefined}
                onGenerateImage={(propId, prompt, refs) => handleGenerateImage(sessionIdByPropId.get(propId)!, propId, prompt, refs)}
                onSetReferenceImages={(propId, images) => handleSetReferenceImages(sessionIdByPropId.get(propId)!, propId, images)}
                onUpdateProp={(propId, updates) => handleUpdateProp(sessionIdByPropId.get(propId)!, propId, updates)}
                onSaveName={(propId, newName) => handleRenameProp(sessionIdByPropId.get(propId)!, propId, newName)}
                title={`${t("propdesigner_ip_section_items")}${ipItemProps.some((p) => p.designSheetImageUrl) ? " ✓" : ""}`}
                accentColor="cyan"
                isIpToVideo
                isEasyMode={isEasyMode}
                onToggleEasyMode={setIsEasyMode}
                customTemplates={customTemplates}
                onAddToTemplates={handleAddToTemplates}
                onDeleteCustomTemplate={handleDeleteCustomTemplate}
                onDeleteProp={(propId) => handleDeleteProp(sessionIdByPropId.get(propId)!, propId)}
                masterCharacters={masterCharacters}
                onLinkMasterCharacter={(propId, masterCharacterId) =>
                  handleLinkMasterCharacter(sessionIdByPropId.get(propId)!, propId, masterCharacterId)
                }
                onPromoteToSeriesMaster={(propId) =>
                  handlePromoteToSeriesMaster(sessionIdByPropId.get(propId)!, propId)
                }
                isPromoting={isPromoting}
                onTryResolveSeriesIdentitySheet={handleTryResolveSeriesIdentitySheet}
                onCreateFromPrompt={handleCreateItemFromPrompt}
                isCreatingFromPrompt={isCreatingIpItem}
                createDraftLabel={t("propdesigner_ip_new_item")}
                createDraftPlaceholder={t("propdesigner_ip_create_item_placeholder")}
              />
            </div>
          ) : (
            <>
            {itemsView === "grid" && (
            <SheetGrid
              onSelect={(id) => {
                changeItemsView("list");
                focusOwnCard(`prop-card-${id}`);
              }}
              items={visibleProps
                .filter((p) => p.category === "object")
                .map((p) => ({
                  key: p.id,
                  name: shortDisplayName(p.name),
                  imageSrc: p.designSheetImageUrl || (p.designSheetImageBase64 ? `data:image/png;base64,${p.designSheetImageBase64}` : null),
                  prompt: p.designSheetPrompt || "",
                  details: p.description ? [["", p.description] as [string, string]] : [],
                }))}
            />
            )}
            <div className={itemsView === "grid" ? "hidden" : undefined}>
            <PropListView
              batchButtonSlot={batchSlot}
              props={visibleProps}
              genre={genre}
              styleKeyword={styleKeyword}
              projectId={currentProjectId || undefined}
              customApiKey={customApiKey || undefined}
              onGenerateImage={(propId, prompt, refs) => handleGenerateImage(sessionIdByPropId.get(propId)!, propId, prompt, refs)}
              onSetReferenceImages={(propId, images) => handleSetReferenceImages(sessionIdByPropId.get(propId)!, propId, images)}
              onUpdateProp={(propId, updates) => handleUpdateProp(sessionIdByPropId.get(propId)!, propId, updates)}
              onSaveName={(propId, newName) => handleRenameProp(sessionIdByPropId.get(propId)!, propId, newName)}
              title={t("propdesigner_characters_and_items")}
              accentColor="purple"
              isEasyMode={isEasyMode}
              onToggleEasyMode={setIsEasyMode}
              customTemplates={customTemplates}
              onAddToTemplates={handleAddToTemplates}
              onDeleteCustomTemplate={handleDeleteCustomTemplate}
              onDeleteProp={(propId) => handleDeleteProp(sessionIdByPropId.get(propId)!, propId)}
              masterCharacters={masterCharacters}
              onLinkMasterCharacter={(propId, masterCharacterId) =>
                handleLinkMasterCharacter(sessionIdByPropId.get(propId)!, propId, masterCharacterId)
              }
              onPromoteToSeriesMaster={(propId) =>
                handlePromoteToSeriesMaster(sessionIdByPropId.get(propId)!, propId)
              }
              isPromoting={isPromoting}
              onTryResolveSeriesIdentitySheet={handleTryResolveSeriesIdentitySheet}
            />
            </div>
            </>
          )}
          </div>
          </div>
        </>
      )}

      {/* IP→영상 (#11): "3. 배경" — moved below the character/item sections so the
          screen reads as a sequence (character → item → background) rather than
          having the background card float above everything else. */}
      {isIpToVideo && (
        <Card className="bg-gray-800/50 border-white/10 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-bold text-gray-200">{t("propdesigner_ip_background_title")}</span>
            <Button
              variant="ghost"
              size="sm"
              disabled={isGeneratingIpBackground}
              onClick={() => void generateIpBackground()}
              className="text-xs text-gray-300 hover:text-white"
            >
              {isGeneratingIpBackground ? (
                <span className="animate-pulse">…</span>
              ) : (
                t("propdesigner_ip_background_regenerate")
              )}
            </Button>
          </div>
          {ipBackground ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={ipBackground.imageUrl}
              alt={ipBackground.name}
              className="w-full max-h-64 object-cover rounded-md border border-gray-700 mb-3"
            />
          ) : (
            <div className="w-full h-32 flex items-center justify-center rounded-md border border-dashed border-gray-700 text-gray-500 text-sm mb-3">
              {isGeneratingIpBackground ? "…" : "—"}
            </div>
          )}
          <textarea
            value={ipBackgroundPrompt}
            onChange={(e) => setIpBackgroundPrompt(e.target.value)}
            placeholder={t("propdesigner_ip_background_prompt_placeholder")}
            rows={2}
            disabled={isGeneratingIpBackground}
            className="w-full bg-black/30 border border-white/10 rounded-lg px-3.5 py-2.5 text-sm text-gray-200 placeholder-gray-600 focus:ring-2 focus:ring-[#619CD1]/50 focus:border-[#619CD1]/50 outline-none resize-none transition-colors disabled:opacity-50"
          />
        </Card>
      )}
    </div>
  );
}
