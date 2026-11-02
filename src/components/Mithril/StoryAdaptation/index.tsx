"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { Sparkles, X, ChevronRight, Trash2, Loader2, Upload, Download, GitCompare, FileText, CheckCircle } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useEvalScores } from "../shared/useEvalScores";
import { EvalBadge } from "../shared/EvalBadge";
import { LlmProvenanceBadge } from "./components/LlmProvenanceBadge";
import { useProject } from "@/contexts/ProjectContext";
import {
  getChapter,
  getEpisodeOverrides,
  loadDetectedLocations,
  getMasterCharacters,
  resolveForModel,
} from "../services/firestore";
import { getCharacters } from "../services/firestore/characterSheet";
import { useToast } from "@/hooks/use-toast";
import { useStoryAdaptationOrchestrator } from "./hooks/useStoryAdaptationOrchestrator";
import { useAdaptationComparison } from "./hooks/useAdaptationComparison";
import { RagProvenancePanel } from "./components/RagProvenancePanel";
import { AdaptationComparisonView } from "./components/AdaptationComparisonView";
import { CollapsibleBar } from "./components/CollapsibleBar";
import { ScriptTable } from "./components/ScriptTable";
import { IdConversionChip } from "./components/IdConversionChip";
import { ReasonCodePrompt } from "./components/ReasonCodePrompt";
import { StoryboardPopup } from "./StoryboardPopup";
import { ReadingContext, ReadingText } from "./components/ReadingText";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { useMithrilAuth } from "../auth/MithrilAuthContext";
import { CharRefFormatControl } from "./CharRefFormatControl";
import {
  captureAdaptationPair,
  listUnlabeledAdaptationPairs,
  setAdaptationPairReason,
} from "../services/firestore/adaptationPairs";
import { getAdaptationSourceText, markAdaptationReviewed } from "../services/firestore/storyAdaptation";
import { remapValidationAfterDelete, remapOpenSceneAfterDelete } from "./utils/sceneDelete";
import { resolveCompletedJob } from "./utils/jobReplay";
import { scenesTouchingFirstSlot } from "./utils/hookLabels";
import { applyRederived, fetchRederivedHook } from "./utils/rederiveHook";
import { useLanguage } from "../../../contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { AdaptationCoverageNotice } from "./components/AdaptationCoverageNotice";
import { PartSeamSummary } from "./components/PartSeamSummary";
import { CarriedPlaceNote } from "./components/CarriedPlaceNote";
import { ALL_STYLE_IDS, resolveStyle } from "@/lib/ai/directing-style";
import { useDirectingStyle } from "../hooks/useDirectingStyle";
import { getClipCountLimits, getClipCountOptions, resolveClipCount } from "../config/clipCount";
import { WORK_GENRES, toWorkGenreId } from "../config/workGenres";
import {
  STORYBOARD_CONDITIONS,
  STORYBOARD_INSTRUCTIONS,
  STORYBOARD_IMAGE_GUIDE,
} from "../config/storyboardDefaults";
import { parseDurationToMMSS } from "../WebnovelStoryboardGenerator/components/WebnovelStoryboardGenerator";
import type {
  AdaptationPairDocument,
  AdaptationPairOp,
  AdaptedScene,
  AdaptedClip,
  ReasonCode,
  StoryAdaptationDocument,
  PipelineSettings,
} from "../services/firestore/types";
import { getStageIdByKey, isTrailerProjectType } from "../config/projectTypes";
import type { DirectionGoal } from "../config/directionGrammar";
import type { StoryAdaptationJobUpdate, StoryAdaptationJobStatus } from "./hooks/useStoryAdaptationOrchestrator";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { AdaptationOverview } from "./components/AdaptationOverview";
import { StoryboardViewer } from "./StoryboardViewerPopup";
import { isRc3Enabled } from "@/lib/rc3/rc3Enabled";

/** Seedance grid floor — mirrors SEEDANCE_DURATIONS[0] in mithril-backend/app/core/clip_duration.py. */
const MIN_CLIP_SECONDS = 5;

export default function StoryAdaptation() {
  const {
    storySplitter,
    storyAdaptation,
    saveStoryAdaptationResult,
    adoptStoryAdaptationPart,
    clearStoryAdaptation,
    setStoryAdaptationGenerating,
    setStoryAdaptationActivePartIndex,
    getStoryPartIndices,
    goToNextStage,
    isStageSkipped,
    customApiKey,
    projectType,
    uiMode,
    pipelineSettings,
    setPipelineSettings,
    setCurrentStage,
    storyboardGenerator,
    startStoryboardGeneration,
    getScenesForPart,
  } = useMithril();

  // #709: the Video Script reader is a `visibility: 'tool'` stage, so it is absent
  // from the stepper and only reachable from here — the stage that produces the
  // document it renders. Undefined on project types without a story-adaptation stage.
  const videoScriptStageId = getStageIdByKey(projectType, 'video-script');
  // #980: RC3 test lane, admin only. Undefined on project types without the stage.
  const rc3ScriptStageId = getStageIdByKey(projectType, 'rc3-script');

  const adaptationMode: "animation" | "trailer" = isTrailerProjectType(projectType)
    ? "trailer"
    : "animation";

  const { currentProjectId, currentProject } = useProject();
  const reading = usePromptReadingTranslation(currentProjectId);
  const { user, isAdmin } = useMithrilAuth();
  const { toast } = useToast();
  const { t } = useLanguage();

  const [splitParts, setSplitParts] = useState<string[]>([]);
  const [selectedPartIndex, setSelectedPartIndex] = useState(storyAdaptation.activePartIndex);
  /** Scene whose detail panel is open in the 스크립트 table, or null. */
  const [openSceneIndex, setOpenSceneIndex] = useState<number | null>(null);
  // #945: scenes a move put at, or took from, position 1; each gets a one-line hook hint.
  const [hintSceneUids, setHintSceneUids] = useState<ReadonlySet<string>>(new Set());
  /** Storyboard view/edit popup opened from the header 비디오 스크립트 button. */
  const [storyboardPopupOpen, setStoryboardPopupOpen] = useState(false);
  // Default: a readable scene/clip overview; the editable script table is one click away.
  const [showEditTable, setShowEditTable] = useState(false);
  // Expert mode works from the storyboard (prompts, backgrounds) once it exists; the readable script
  // overview stays one click away. Simple mode keeps the overview.
  const [expertView, setExpertView] = useState<"storyboard" | "script">("storyboard");
  /** #736: captured corrections still missing a reason code. Reloaded per project, so a
   *  dismissed prompt comes back on the next visit. */
  const [pendingPairs, setPendingPairs] = useState<AdaptationPairDocument[]>([]);

  const durationOptions = ["30s", "90s", "180s"];
  const [targetDuration, setTargetDuration] = useState(durationOptions[1]);
  // The work's genre (#920), shared with stage 1 through pipeline settings. "" only
  // while unpicked (or a legacy "Fantasy"); the backend then uses the default rules.
  const [genreHint, setGenreHint] = useState("");
  // Once the work has a genre it is frozen for every part: the picker here is
  // read-only, so one part can't be adapted under a different genre than the rest.
  // It stays editable only for a work saved without one, and locks on first save.
  const workGenre = toWorkGenreId(pipelineSettings?.genreHint);
  useEffect(() => {
    if (workGenre) setGenreHint(workGenre);
  }, [workGenre]);
  const [customInstruction, setCustomInstruction] = useState("");
  const [skipRag, setSkipRag] = useState(false);
  // 생성 구성 (#594). Both controls are shared with the Storyboard stage that
  // consumes them — 총 컷 갯수 through PipelineSettings, the directing style
  // through the project root — so neither keeps stage-local state here.
  const clipCountLimits = getClipCountLimits(projectType);
  const clipCountOptions = getClipCountOptions(clipCountLimits.max);
  const totalCutCount = resolveClipCount(pipelineSettings?.totalCutCount, projectType);
  // #861: persisted alongside 총 컷 갯수 so the choice survives navigation and
  // reload. "" means the deploy-wide default provider.
  const llmProvider = pipelineSettings?.llmProvider ?? "";
  const { styleId: directingStyleId, setStyleId: setDirectingStyleId, styleLabel } = useDirectingStyle();

  // 생성 조건 / 생성 구성 / 추가 설정 bars (#594).
  const [showConditions, setShowConditions] = useState(false);
  const [showComposition, setShowComposition] = useState(true);
  const [showAdvancedSettings, setShowAdvancedSettings] = useState(false);
  /** Set by 스크립트 재생성 so the config bars come back over an existing result. */
  const [configRevealed, setConfigRevealed] = useState(false);

  // Prefill from Stage 1 (IdConverter) pipeline-wide settings once, on load.
  // Later user edits here stay local-only and don't get overwritten.
  const pipelineSettingsAppliedRef = useRef(false);
  useEffect(() => {
    if (pipelineSettingsAppliedRef.current) return;
    if (!pipelineSettings || Object.keys(pipelineSettings).length === 0) return;
    pipelineSettingsAppliedRef.current = true;
    if (pipelineSettings.targetDuration) setTargetDuration(pipelineSettings.targetDuration);
    setGenreHint(toWorkGenreId(pipelineSettings.genreHint) ?? "");
    if (pipelineSettings.customInstruction) setCustomInstruction(pipelineSettings.customInstruction);
  }, [pipelineSettings]);

  const activeJobIdRef = useRef<string | null>(null);
  // Parts this screen regenerated: their existing storyboard was built from the previous plan,
  // so the next approval rebuilds it. Any other part with a storyboard keeps it on approval.
  const regeneratedPartsRef = useRef<Set<number>>(new Set());
  /** Part the running job adapts, or null when it is the selected one (single-part runs). */
  const [runningPartIndex, setRunningPartIndex] = useState<number | null>(null);
  /** "Generate all parts": parts still queued behind the running one. */
  const [chainRemaining, setChainRemaining] = useState(0);
  /** Last job the part chips jumped to, so a run moves the view once per part
   *  instead of on every status update — the user can still go read a finished part. */
  const followedJobIdRef = useRef<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { isGenerating, error, result } = storyAdaptation;

  const latestJobId = storyAdaptation.parts[selectedPartIndex]?.jobId ?? null;

  // The split text is often absent here (StorySplitter is a tool stage, and its text sits
  // in S3 behind a splitter job this session may not be able to read). A saved part still
  // has the exact text its last adaptation ran on, so preview and regenerate fall back to it.
  // Keyed by job id; "" records a miss so a failed lookup is not retried on every render.
  const [savedSourceTexts, setSavedSourceTexts] = useState<Record<string, string>>({});
  const splitSourceText = splitParts[selectedPartIndex] ?? "";
  const savedSourceJobId = splitSourceText.trim() ? null : latestJobId;
  useEffect(() => {
    if (!savedSourceJobId || savedSourceTexts[savedSourceJobId] !== undefined) return;
    let cancelled = false;
    getAdaptationSourceText(savedSourceJobId)
      .catch((err) => {
        console.warn("[StoryAdaptation] Failed to load saved source text:", err);
        return null;
      })
      .then((text) => {
        if (!cancelled) setSavedSourceTexts((prev) => ({ ...prev, [savedSourceJobId]: text ?? "" }));
      });
    return () => {
      cancelled = true;
    };
  }, [savedSourceJobId, savedSourceTexts]);
  const savedSourceText = savedSourceJobId ? savedSourceTexts[savedSourceJobId] ?? "" : "";
  const usingSavedSource = !splitSourceText.trim() && Boolean(savedSourceText.trim());
  const selectedSourceText = usingSavedSource ? savedSourceText : splitSourceText;
  const { schemaScore } = useEvalScores(latestJobId);

  useEffect(() => {
    setSelectedPartIndex(storyAdaptation.activePartIndex);
  }, [storyAdaptation.activePartIndex]);

  const storyPartIndices = getStoryPartIndices();

  useEffect(() => {
    const loadParts = async () => {
      if (isStageSkipped(2)) {
        if (!currentProjectId) {
          setSplitParts([]);
          return;
        }
        try {
          const chapter = await getChapter(currentProjectId);
          setSplitParts(chapter?.content ? [chapter.content] : []);
        } catch (err) {
          console.error("Failed to load chapter:", err);
          setSplitParts([]);
        }
      } else {
        const parts = storySplitter.result?.parts;
        if (parts && parts.length > 0) {
          setSplitParts(parts.map((part) => part.text));
        } else {
          setSplitParts([]);
        }
      }
    };

    loadParts();
  }, [storySplitter.result, isStageSkipped, currentProjectId]);

  const handleJobUpdate = useCallback(async (update: StoryAdaptationJobUpdate) => {
    const isRunning =
      update.status === "generating" || update.status === "pending" || update.status === "retrying";
    if (isRunning) {
      // Chained parts are submitted by the worker, so this is the first place their
      // job id is known — keep it current for 생성 취소.
      activeJobIdRef.current = update.jobId;
      setChainRemaining(update.chainRemaining ?? 0);
      if (update.partIndex !== undefined) {
        setRunningPartIndex(update.partIndex);
        if (followedJobIdRef.current !== update.jobId) {
          followedJobIdRef.current = update.jobId;
          setSelectedPartIndex(update.partIndex);
          setStoryAdaptationActivePartIndex(update.partIndex);
          setOpenSceneIndex(null);
        }
      }
    } else if (update.status === "failed" || update.status === "cancelled") {
      // A failed or cancelled part ends a "generate all parts" run (the worker only
      // chains from a completed part).
      setChainRemaining(0);
    }

    if (update.status === "completed" && update.result) {
      // Every mount replays the latest completed job (the hook's processed-id set is
      // in-memory), and this save is a setDoc without merge. Without the guard a refresh
      // after a scene delete restores the AI original. See utils/jobReplay.ts.
      const { apply, persisted, partIndex } = await resolveCompletedJob(
        currentProjectId,
        update,
        selectedPartIndex,
      );
      if (!apply) {
        // Not a no-op: the backend writes the part document before flipping the job to
        // `completed`, so the live completion lands here. Adopt what it wrote — skipping
        // this leaves the stage spinning on a finished job.
        if (persisted) {
          adoptStoryAdaptationPart(partIndex, persisted);
        } else {
          setStoryAdaptationGenerating(false);
        }
        return;
      }
      saveStoryAdaptationResult({
        partIndex,
        adaptedScenes: update.result.adaptedScenes as AdaptedScene[],
        genre: update.result.genre,
        adaptationNotes: update.result.adaptationNotes,
        estimatedTotalDuration: update.result.estimatedTotalDuration,
        characterSummary: update.result.characterSummary,
        ragReferences: update.result.ragReferences,
        ragSkipped: update.result.ragSkipped,
        directionValidation: update.result.directionValidation,
        targetDurationSeconds: update.result.targetDurationSeconds,
        totalDurationSeconds: update.result.totalDurationSeconds,
        budgetOvershoot: update.result.budgetOvershoot,
        coverage: update.result.coverage,
        actionLint: update.result.actionLint,
        orderLint: update.result.orderLint,
        hookCheck: update.result.hookCheck,
        placeContext: update.result.placeContext,
        llmProvider: update.result.llmProvider,
        llmModel: update.result.llmModel,
        jobId: update.jobId,
      });
    } else if (update.status === "failed") {
      setStoryAdaptationGenerating(false, update.error || t("story_adaptation_failed"));
    } else if (update.status === "generating" || update.status === "pending" || update.status === "retrying") {
      setStoryAdaptationGenerating(true);
    }
  }, [currentProjectId, saveStoryAdaptationResult, adoptStoryAdaptationPart, selectedPartIndex, setStoryAdaptationGenerating, setStoryAdaptationActivePartIndex, t]);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } =
    useStoryAdaptationOrchestrator({
      projectId: currentProjectId,
      seriesId: currentProject?.seriesId,
      customApiKey,
      onJobUpdate: handleJobUpdate,
      enabled: true,
    });

  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach((update) => void handleJobUpdate(update));
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  // Comparison (with vs without context)
  const {
    startComparison,
    cancelComparison,
    comparisonRun,
    withUpdate,
    skipUpdate,
    pendingUpdates: comparisonPendingUpdates,
    clearPendingUpdates: clearComparisonPendingUpdates,
  } = useAdaptationComparison({
    projectId: currentProjectId,
    seriesId: currentProject?.seriesId,
    customApiKey,
    enabled: true,
  });

  // Tracks the with-context job id we've already saved canonically, so the
  // save runs exactly once per comparison run (not on every snapshot).
  const savedComparisonWithIdRef = useRef<string | null>(null);

  // Initial-snapshot terminal jobs are surfaced both as pendingUpdates (for
  // one-time side-effect awareness) and into withUpdate/skipUpdate (consumed
  // directly below). The canonical save watches withUpdate, so here we only
  // drain the pending queue once it's been observed.
  useEffect(() => {
    if (comparisonPendingUpdates.length === 0) return;
    clearComparisonPendingUpdates();
  }, [comparisonPendingUpdates, clearComparisonPendingUpdates]);

  // Canonical save for the WITH-context side only — once per completion.
  useEffect(() => {
    if (!comparisonRun) return;
    if (!withUpdate || withUpdate.status !== "completed" || !withUpdate.result) return;
    if (savedComparisonWithIdRef.current === comparisonRun.withId) return;

    savedComparisonWithIdRef.current = comparisonRun.withId;
    saveStoryAdaptationResult({
      partIndex: comparisonRun.partIndex,
      adaptedScenes: withUpdate.result.adaptedScenes as AdaptedScene[],
      genre: withUpdate.result.genre,
      adaptationNotes: withUpdate.result.adaptationNotes,
      estimatedTotalDuration: withUpdate.result.estimatedTotalDuration,
      characterSummary: withUpdate.result.characterSummary,
      ragReferences: withUpdate.result.ragReferences,
      ragSkipped: withUpdate.result.ragSkipped,
      directionValidation: withUpdate.result.directionValidation,
      targetDurationSeconds: withUpdate.result.targetDurationSeconds,
      totalDurationSeconds: withUpdate.result.totalDurationSeconds,
      budgetOvershoot: withUpdate.result.budgetOvershoot,
      coverage: withUpdate.result.coverage,
      actionLint: withUpdate.result.actionLint,
      orderLint: withUpdate.result.orderLint,
      hookCheck: withUpdate.result.hookCheck,
      placeContext: withUpdate.result.placeContext,
      llmProvider: withUpdate.result.llmProvider,
      llmModel: withUpdate.result.llmModel,
      jobId: comparisonRun.withId,
    });
  }, [comparisonRun, withUpdate, saveStoryAdaptationResult]);

  // Reset the save guard whenever a new comparison run begins.
  useEffect(() => {
    if (!comparisonRun) {
      savedComparisonWithIdRef.current = null;
      return;
    }
    if (savedComparisonWithIdRef.current !== comparisonRun.withId) {
      savedComparisonWithIdRef.current = null;
    }
  }, [comparisonRun]);

  const handleCompare = useCallback(async () => {
    const sourceText = selectedSourceText;
    if (!sourceText?.trim()) {
      toast({
        title: t("story_adaptation_no_source_title"),
        description: t("story_adaptation_no_source_desc"),
        variant: "destructive",
      });
      return;
    }
    if (!currentProjectId) return;

    const response = await startComparison({
      text: sourceText,
      partIndex: selectedPartIndex,
      targetDuration,
      genreHint: genreHint.trim() || undefined,
      customInstruction: customInstruction.trim() || undefined,
      adaptationMode,
    });

    if (!response.success) {
      setStoryAdaptationGenerating(
        false,
        response.error || t("story_adaptation_comparison_failed")
      );
      toast({
        title: t("story_adaptation_comparison_failed_title"),
        description: response.error,
        variant: "destructive",
      });
    }
  }, [
    selectedSourceText,
    selectedPartIndex,
    currentProjectId,
    targetDuration,
    genreHint,
    customInstruction,
    adaptationMode,
    startComparison,
    setStoryAdaptationGenerating,
    toast,
    t,
  ]);

  const comparisonActive = comparisonRun !== null;
  const withStatus = withUpdate?.status ?? "pending";
  const skipStatus = skipUpdate?.status ?? "pending";
  const isTerminalStatus = (s: StoryAdaptationJobStatus) =>
    s === "completed" || s === "failed" || s === "cancelled";
  // The comparison view stays open after the jobs finish, but the button should
  // only show loading / stay disabled while at least one side is still running.
  const comparisonInFlight =
    comparisonActive && !(isTerminalStatus(withStatus) && isTerminalStatus(skipStatus));

  const handleGenerate = useCallback(async () => {
    const sourceText = selectedSourceText;

    if (!sourceText?.trim()) {
      toast({
        title: t("story_adaptation_no_source_title"),
        description: t("story_adaptation_no_source_desc"),
        variant: "destructive",
      });
      return;
    }

    if (!currentProjectId) return;

    // Keep the 생성 조건 values across navigation/reload. Merge-write, so the
    // Stage 1 fields this stage doesn't own are left alone. 총 컷 갯수 and the
    // directing style are already persisted on change, not here.
    // An unpicked genre is not written, so a legacy value isn't wiped before it is re-picked.
    await setPipelineSettings({ targetDuration, customInstruction, ...(genreHint ? { genreHint } : {}) });

    setStoryAdaptationGenerating(true);
    // The config bar closes for the run; the loading screen takes its place.
    setConfigRevealed(false);
    setOpenSceneIndex(null);

    const response = await submitJob({
      text: sourceText,
      partIndex: selectedPartIndex,
      targetDuration,
      genreHint: genreHint.trim() || undefined,
      customInstruction: customInstruction.trim() || undefined,
      adaptationMode,
      skipRag,
      projectType,
      llmProvider: llmProvider || undefined,
    });

    if (!response.success) {
      setStoryAdaptationGenerating(false, response.error || t("story_adaptation_submit_failed"));
      toast({
        title: t("story_adaptation_submit_failed_title"),
        description: response.error,
        variant: "destructive",
      });
      // Nothing is running — put the config back so the user can retry.
      setConfigRevealed(true);
      return;
    }

    activeJobIdRef.current = response.jobId ?? null;
    regeneratedPartsRef.current.add(selectedPartIndex);
    followedJobIdRef.current = response.jobId ?? null;
    setRunningPartIndex(selectedPartIndex);
    setChainRemaining(0);
  }, [
    latestJobId,
    splitParts,
    selectedSourceText,
    selectedPartIndex,
    currentProjectId,
    targetDuration,
    genreHint,
    customInstruction,
    adaptationMode,
    skipRag,
    llmProvider,
    setPipelineSettings,
    setStoryAdaptationGenerating,
    submitJob,
    toast,
    t,
  ]);

  /**
   * Parts with source text and no saved script yet, in order. "Generate all" only
   * fills these in — a part that already has a script (possibly edited or signed
   * off) is regenerated one at a time, never in bulk.
   */
  const missingPartIndices = splitParts
    .map((text, index) => index)
    .filter((index) => splitParts[index]?.trim() && !storyAdaptation.parts[index]);

  /**
   * Adapts every missing part, one after another, from a single click. Only the first
   * part is submitted from here; the rest ride along on its job and the worker submits
   * each next part when the previous one completes — so the run keeps going after the
   * user leaves this stage. Same 생성 조건 for every part.
   */
  const handleGenerateAll = useCallback(async () => {
    const [firstIndex, ...restIndices] = missingPartIndices;
    if (firstIndex === undefined || !currentProjectId) return;
    if (!window.confirm(interpolate(t("story_adaptation_generate_all_confirm"), { count: missingPartIndices.length }))) {
      return;
    }

    // An unpicked genre is not written, so a legacy value isn't wiped before it is re-picked.
    await setPipelineSettings({ targetDuration, customInstruction, ...(genreHint ? { genreHint } : {}) });

    setSelectedPartIndex(firstIndex);
    setStoryAdaptationActivePartIndex(firstIndex);
    setRunningPartIndex(firstIndex);
    setChainRemaining(restIndices.length);
    setStoryAdaptationGenerating(true);
    setConfigRevealed(false);
    setOpenSceneIndex(null);

    const response = await submitJob({
      text: splitParts[firstIndex],
      partIndex: firstIndex,
      targetDuration,
      genreHint: genreHint.trim() || undefined,
      customInstruction: customInstruction.trim() || undefined,
      adaptationMode,
      skipRag,
      projectType,
      llmProvider: llmProvider || undefined,
      chainParts: restIndices.map((index) => ({ partIndex: index, text: splitParts[index] })),
    });

    if (!response.success) {
      setChainRemaining(0);
      setStoryAdaptationGenerating(false, response.error || t("story_adaptation_submit_failed"));
      toast({
        title: t("story_adaptation_submit_failed_title"),
        description: response.error,
        variant: "destructive",
      });
      setConfigRevealed(true);
      return;
    }

    activeJobIdRef.current = response.jobId ?? null;
    [firstIndex, ...restIndices].forEach((index) => regeneratedPartsRef.current.add(index));
    followedJobIdRef.current = response.jobId ?? null;
  }, [
    missingPartIndices,
    splitParts,
    currentProjectId,
    targetDuration,
    genreHint,
    customInstruction,
    adaptationMode,
    skipRag,
    projectType,
    llmProvider,
    setPipelineSettings,
    setStoryAdaptationActivePartIndex,
    setStoryAdaptationGenerating,
    submitJob,
    toast,
    t,
  ]);

  const handleCancel = useCallback(async () => {
    if (!activeJobIdRef.current) return;
    // Cancelling the running part also ends a "generate all parts" run: the worker
    // only chains the next part from a completed one.
    await cancelJob(activeJobIdRef.current);
    activeJobIdRef.current = null;
    setChainRemaining(0);
    setRunningPartIndex(null);
    setStoryAdaptationGenerating(false);
    setConfigRevealed(true);
  }, [cancelJob, setStoryAdaptationGenerating]);

  const handleClear = useCallback(async () => {
    await clearStoryAdaptation(selectedPartIndex);
    activeJobIdRef.current = null;
    setOpenSceneIndex(null);
    setConfigRevealed(false);
  }, [clearStoryAdaptation, selectedPartIndex]);

  const handleExportJSON = useCallback(() => {
    if (!result) return;
    const exportData = {
      adaptedScenes: result.adaptedScenes,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      metadata: {
        exportedAt: new Date().toISOString(),
        partIndex: result.partIndex ?? selectedPartIndex,
      },
    };
    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: "application/json;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `story_adaptation_part${(result.partIndex ?? selectedPartIndex) + 1}.json`;
    link.click();
  }, [result, selectedPartIndex]);

  const handleFileChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const text = ev.target?.result as string;
      if (!text) return;
      setSplitParts((prev) =>
        prev.length === 0
          ? [text]
          : prev.map((p, i) => (i === selectedPartIndex ? text : p))
      );
    };
    reader.readAsText(file);
    e.target.value = "";
  }, [selectedPartIndex]);

  /**
   * #736: record one director correction as an adaptation pair.
   *
   * Runs *after* the save has resolved and takes the persisted document, because that is
   * the only version carrying the backfilled `sceneUid`s and the frozen `originalScenes`
   * the pair joins on. Never throws — capture is observational, and the edit is already
   * on disk by the time we get here.
   */
  const capturePair = useCallback(
    async (
      saved: StoryAdaptationDocument | null,
      op: AdaptationPairOp,
      sceneUid: string | undefined,
      edited: AdaptedScene | null,
      /** Reorder only — a pure move leaves original and edited identical, so the
       *  positions are the only record of what the director actually did. */
      positions?: { fromIndex: number; toIndex: number }
    ) => {
      // Legacy document with no frozen original, an unsaved scene, or no session:
      // nothing to pair against, so skip silently.
      if (!saved || !sceneUid || !currentProjectId || !user) return;

      const pair = await captureAdaptationPair({
        projectId: currentProjectId,
        partIndex: saved.partIndex ?? selectedPartIndex,
        sceneUid,
        op,
        edited,
        fromIndex: positions?.fromIndex ?? null,
        toIndex: positions?.toIndex ?? null,
        originalScenes: saved.originalScenes,
        genre: saved.genre,
        targetDurationSeconds: saved.targetDurationSeconds ?? null,
        originalJobId: saved.originalJobId,
        directorId: user.id,
        directorName: user.displayName || user.email,
      });

      if (pair && !pair.reasonCode) {
        setPendingPairs((prev) => [
          ...prev.filter((entry) => entry.pairId !== pair.pairId),
          pair,
        ]);
      }
    },
    [currentProjectId, selectedPartIndex, user]
  );

  const handleSubmitReason = useCallback(
    async (pairId: string, reasonCode: ReasonCode, reasonNote: string) => {
      await setAdaptationPairReason(pairId, reasonCode, reasonNote);
      setPendingPairs((prev) => prev.filter((pair) => pair.pairId !== pairId));
    },
    []
  );

  const handleUpdateScene = useCallback(async (sceneIndex: number, patch: Partial<AdaptedScene>) => {
    if (!result) return;
    const updatedScenes = result.adaptedScenes.map((scene, si) =>
      si !== sceneIndex ? scene : { ...scene, ...patch }
    );
    const saved = await saveStoryAdaptationResult({
      partIndex: result.partIndex ?? selectedPartIndex,
      adaptedScenes: updatedScenes,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      ragReferences: result.ragReferences,
      ragSkipped: result.ragSkipped,
      directionValidation: result.directionValidation,
      jobId: result.jobId,
    });
    const editedScene = saved?.adaptedScenes?.[sceneIndex];
    await capturePair(saved, 'patch', editedScene?.sceneUid, editedScene ?? null);
  }, [result, selectedPartIndex, saveStoryAdaptationResult, capturePair]);

  /**
   * 저장 in the storyboard popup — one write for every edited scene, through the same
   * `saveStoryAdaptationResult` the scene-detail panel uses (which also syncs context state).
   * Looping `handleUpdateScene` would race on the stale `result` closure, so the full
   * scene list is committed once and an adaptation pair is captured per changed scene.
   */
  const handleSaveStoryboardScenes = useCallback(
    async (
      scenes: AdaptedScene[],
      changedIndices: number[],
      totals?: Pick<StoryAdaptationDocument, 'totalDurationSeconds' | 'budgetOvershoot'>,
    ) => {
      if (!result) return;
      const saved = await saveStoryAdaptationResult({
        ...totals,
        partIndex: result.partIndex ?? selectedPartIndex,
        adaptedScenes: scenes,
        genre: result.genre,
        adaptationNotes: result.adaptationNotes,
        estimatedTotalDuration: result.estimatedTotalDuration,
        characterSummary: result.characterSummary,
        ragReferences: result.ragReferences,
        ragSkipped: result.ragSkipped,
        directionValidation: result.directionValidation,
        jobId: result.jobId,
      });
      if (!saved) throw new Error("story adaptation save failed");
      for (const index of changedIndices) {
        const editedScene = saved.adaptedScenes?.[index];
        await capturePair(saved, 'patch', editedScene?.sceneUid, editedScene ?? null);
      }
    },
    [result, selectedPartIndex, saveStoryAdaptationResult, capturePair]
  );

  /** 저장 in the scene-detail panel — commits the whole scene's clip drafts. */
  const handleSaveSceneClips = useCallback(
    (sceneIndex: number, clips: AdaptedClip[]) => handleUpdateScene(sceneIndex, { clips }),
    [handleUpdateScene]
  );

  const handleReorderScene = useCallback(async (fromIndex: number, toIndex: number) => {
    if (!result) return;
    const scenes = result.adaptedScenes;
    if (
      fromIndex === toIndex ||
      fromIndex < 0 ||
      toIndex < 0 ||
      fromIndex >= scenes.length ||
      toIndex >= scenes.length
    ) {
      return;
    }

    // Reorder the scenes array.
    const reordered = [...scenes];
    const [moved] = reordered.splice(fromIndex, 1);
    reordered.splice(toIndex, 0, moved);

    // Apply the same move to an index array to get a deterministic
    // old-index → new-index map for index-based side data.
    const indexOrder = scenes.map((_, i) => i);
    const [movedIdx] = indexOrder.splice(fromIndex, 1);
    indexOrder.splice(toIndex, 0, movedIdx);
    const oldToNew = new Array<number>(scenes.length);
    indexOrder.forEach((oldIdx, newIdx) => {
      oldToNew[oldIdx] = newIdx;
    });

    // directionValidation messages reference scenes by array index — remap them.
    const remappedValidation = result.directionValidation?.map((msg) => ({
      ...msg,
      sceneIndex: oldToNew[msg.sceneIndex] ?? msg.sceneIndex,
    }));

    // The open detail panel follows its scene rather than its row position.
    setOpenSceneIndex((prev) => (prev === null ? null : oldToNew[prev] ?? prev));

    const touched = scenesTouchingFirstSlot(scenes, fromIndex, toIndex);
    if (touched.length > 0) {
      setHintSceneUids((prev) => new Set([...prev, ...touched]));
    }

    const saved = await saveStoryAdaptationResult({
      partIndex: result.partIndex ?? selectedPartIndex,
      adaptedScenes: reordered,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      ragReferences: result.ragReferences,
      ragSkipped: result.ragSkipped,
      directionValidation: remappedValidation,
      jobId: result.jobId,
    });
    // The moved scene is the correction — it lands at `toIndex`.
    const movedScene = saved?.adaptedScenes?.[toIndex];
    await capturePair(saved, 'reorder', movedScene?.sceneUid, movedScene ?? null, {
      fromIndex,
      toIndex,
    });
  }, [result, selectedPartIndex, saveStoryAdaptationResult, capturePair]);

  /**
   * #945: relabel a scene's hook. `sceneTier` and the clip lengths depend on it (core floor,
   * the one-clip opening-hook pin), so they are re-derived by the backend and saved in the
   * same write. If that call fails the label is still saved, and the PD is told the lengths
   * are stale rather than losing the edit.
   */
  const handleChangeHookType = useCallback(async (sceneIndex: number, hookType: AdaptedScene["hookType"]) => {
    if (!result) return;
    const scenes = result.adaptedScenes;
    if (!scenes[sceneIndex] || scenes[sceneIndex].hookType === hookType) return;

    let next = scenes.map((scene, si) => (si === sceneIndex ? { ...scene, hookType } : scene));
    let totals: Pick<StoryAdaptationDocument, 'totalDurationSeconds' | 'budgetOvershoot'> | undefined;
    try {
      const derived = await fetchRederivedHook(next, result.targetDurationSeconds, [sceneIndex]);
      next = applyRederived(next, derived);
      if (derived.budget) {
        totals = {
          totalDurationSeconds: derived.budget.totalDurationSeconds,
          budgetOvershoot: derived.budget.budgetOvershoot,
        };
      }
    } catch (error) {
      console.warn("[StoryAdaptation] hook re-derive failed", error);
      toast({ title: t("story_adaptation_hook_save_failed"), variant: "destructive" });
    }

    const uid = scenes[sceneIndex].sceneUid;
    if (uid) {
      setHintSceneUids((prev) => {
        const rest = new Set(prev);
        rest.delete(uid);
        return rest;
      });
    }
    await handleSaveStoryboardScenes(next, [sceneIndex], totals);
  }, [result, toast, t, handleSaveStoryboardScenes]);

  const handleDismissHint = useCallback((sceneUid: string) => {
    setHintSceneUids((prev) => {
      const rest = new Set(prev);
      rest.delete(sceneUid);
      return rest;
    });
  }, []);

  const handleDeleteScene = useCallback(async (sceneIndex: number) => {
    if (!result) return;
    const scenes = result.adaptedScenes;
    if (sceneIndex < 0 || sceneIndex >= scenes.length) return;

    const title =
      scenes[sceneIndex]?.sceneTitle || `${t("story_adaptation_scene")} ${sceneIndex + 1}`;
    if (!confirm(`"${title}"
${t("story_adaptation_delete_scene_confirm")}`)) {
      return;
    }

    // Read before the filter — the deleted scene is the only place its uid survives.
    const deletedSceneUid = scenes[sceneIndex]?.sceneUid;
    const remaining = scenes.filter((_, i) => i !== sceneIndex);

    // directionValidation messages reference scenes by array index — remap them.
    const remappedValidation = remapValidationAfterDelete(result.directionValidation, sceneIndex);

    // The open detail panel follows its scene, and closes if that scene was deleted.
    setOpenSceneIndex((prev) => remapOpenSceneAfterDelete(prev, sceneIndex));

    const saved = await saveStoryAdaptationResult({
      partIndex: result.partIndex ?? selectedPartIndex,
      adaptedScenes: remaining,
      genre: result.genre,
      adaptationNotes: result.adaptationNotes,
      estimatedTotalDuration: result.estimatedTotalDuration,
      characterSummary: result.characterSummary,
      ragReferences: result.ragReferences,
      ragSkipped: result.ragSkipped,
      directionValidation: remappedValidation,
      jobId: result.jobId,
    });
    await capturePair(saved, 'delete', deletedSceneUid, null);
  }, [result, selectedPartIndex, saveStoryAdaptationResult, t, capturePair]);

  const totalClips = result?.adaptedScenes.reduce((sum, scene) => sum + (scene.clips?.length ?? 0), 0) ?? 0;
  const estimatedTotalDurationSeconds = result?.adaptedScenes.reduce(
    (sum, scene) => sum + (scene.clips?.reduce((s, clip) => s + (clip.estimatedDurationSeconds ?? 0), 0) ?? 0), 0
  ) ?? 0;
  const formatDuration = (seconds: number): string => {
    if (seconds < 60) return `~${seconds}s`;
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return s > 0 ? `~${m}m ${s}s` : `~${m}m`;
  };
  const savedPartIndices = Object.keys(storyAdaptation.parts)
    .map(Number)
    .sort((a, b) => a - b);
  const availablePartIndices =
    storyPartIndices.length > 0
      ? storyPartIndices
      : savedPartIndices.length > 0
        ? savedPartIndices
        : splitParts.map((_, index) => index);
  const hasSourceText = Boolean(selectedSourceText.trim());

  // #736: unlabeled pairs for this project, loaded once per project. A read failure is
  // not worth surfacing — the prompt is optional and the corrections are already stored.
  useEffect(() => {
    if (!currentProjectId) {
      setPendingPairs([]);
      return;
    }
    let cancelled = false;
    listUnlabeledAdaptationPairs(currentProjectId)
      .then((pairs) => {
        if (!cancelled) setPendingPairs(pairs);
      })
      .catch((error) => console.error('Error loading adaptation pairs:', error));
    return () => {
      cancelled = true;
    };
  }, [currentProjectId]);

  useEffect(() => {
    if (availablePartIndices.length === 0) return;
    if (!availablePartIndices.includes(selectedPartIndex)) {
      const nextPartIndex = availablePartIndices[0] ?? 0;
      setSelectedPartIndex(nextPartIndex);
      setStoryAdaptationActivePartIndex(nextPartIndex);
    }
  }, [availablePartIndices, selectedPartIndex, setStoryAdaptationActivePartIndex]);

  const resultForPart = result && (result.partIndex ?? 0) === selectedPartIndex ? result : null;

  /**
   * #733: record that a director actually read this draft.
   *
   * The first-pass rate counts scenes passed through untouched, which only means something
   * if someone looked — without this signal an unopened case and an approved one are the
   * same document, and 153 of 157 cases scored 100% for never having been opened.
   *
   * Pinned to `jobId`: regenerating the adaptation writes a new one, which clears the
   * sign-off server-side (`resolveReview`) instead of carrying approval onto scenes nobody
   * has seen. `justReviewed` is local echo so the button settles immediately — the document
   * itself only refreshes on the next load.
   */
  const [justReviewed, setJustReviewed] = useState<string | null>(null);
  const isReviewed = Boolean(
    resultForPart?.jobId &&
      (resultForPart.reviewedJobId === resultForPart.jobId ||
        justReviewed === resultForPart.jobId)
  );

  const handleMarkReviewed = useCallback(async (): Promise<boolean> => {
    if (!resultForPart?.jobId || !currentProjectId || !user) return false;

    await markAdaptationReviewed(
      currentProjectId,
      resultForPart.partIndex ?? selectedPartIndex,
      resultForPart.jobId,
      { id: user.id, name: user.displayName || user.email }
    );
    setJustReviewed(resultForPart.jobId);
    return true;
  }, [resultForPart, currentProjectId, selectedPartIndex, user]);
  // The config bars own the screen until there is a script to show; after that
  // they only come back via 스크립트 재생성. While a job runs they collapse and
  // the loading screen replaces the primary button (#594).
  // `isGenerating` keeps the (collapsed) bars mounted during a regeneration so
  // 생성 취소 stays reachable even when a previous result is on screen.
  // During a "generate all parts" run the job adapts one part while the user may be
  // reading another, already finished one — that part shows its script, not the spinner.
  const isGeneratingHere =
    isGenerating && (runningPartIndex === null || runningPartIndex === selectedPartIndex);
  const showConfig = isGeneratingHere || !resultForPart || configRevealed;

  // A part with no script yet starts with 생성 조건 open: that is where the .txt import lives, and a
  // collapsed bar left new projects with nothing to click. Opened once per part, so a later collapse sticks.
  const conditionsAutoOpenedRef = useRef<Set<number>>(new Set());
  useEffect(() => {
    if (resultForPart || isGenerating) return;
    if (conditionsAutoOpenedRef.current.has(selectedPartIndex)) return;
    conditionsAutoOpenedRef.current.add(selectedPartIndex);
    setShowConditions(true);
  }, [resultForPart, isGenerating, selectedPartIndex]);

  /**
   * Second, independent trigger for storyboard generation (#729) — reuses the
   * same background `startStoryboardGeneration` fire-and-forget flow the
   * (soon-to-be-retired) Storyboard stage screen calls. Payload assembly is
   * ported from `WebnovelStoryboardGenerator.tsx`'s `handleGenerate`.
   */
  const handleGenerateStoryboard = useCallback(async () => {
    if (!resultForPart) return;

    // `splitParts` is session state — an adaptation loaded back from Firestore can
    // be on screen while nothing ever filled it (StorySplitter is a tool stage
    // since #699, so its result is often absent). Without this the job dies on
    // MithrilContext's empty-sourceText guard. Chapter text is only a safe stand-in
    // when no parts loaded at all; with parts present, a missing index is a real
    // mismatch and must not silently take the whole chapter.
    let sourceText = selectedSourceText;
    if (!sourceText?.trim() && splitParts.length === 0 && currentProjectId) {
      try {
        const chapter = await getChapter(currentProjectId);
        if (chapter?.content?.trim()) sourceText = chapter.content;
      } catch {
        // Non-fatal — handled by the guard below.
      }
    }

    if (!sourceText?.trim()) {
      toast({
        variant: "destructive",
        title: t("story_adaptation_no_source_title"),
        description: t("story_adaptation_no_source_desc"),
      });
      return;
    }

    // Reuse canonical location entities from ID Converter so the backend can
    // keep the same physical place under a stable background ID.
    let detectedLocations: Array<{ id: string; name: string; description: string }> | undefined;
    let locationsSource: "glossary" | "empty" | "unavailable" | undefined;
    if (currentProjectId) {
      const load = await loadDetectedLocations(currentProjectId);
      if (load.status === "ok") {
        detectedLocations = load.locations;
        locationsSource = "glossary";
      } else {
        locationsSource = load.status;
      }
    }

    // Detect V2: any scene has a non-empty clips array
    const isV2 = resultForPart.adaptedScenes?.some((scene) => scene.clips && scene.clips.length > 0) ?? false;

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
      } catch (err) {
        console.warn("Failed to load character master prompts for storyboard generation:", err);
      }
    }

    // Resolve directing-style hint from project-root styleId (non-fatal, additive only)
    let styleHint: string | undefined;
    if (directingStyleId) {
      const resolved = resolveStyle(directingStyleId, { projectFormat: "landscape" });
      if (resolved.storyboardHint) styleHint = resolved.storyboardHint;
    }

    await startStoryboardGeneration({
      sourceText,
      storyCondition: STORYBOARD_CONDITIONS.story,
      imageCondition: STORYBOARD_CONDITIONS.image,
      videoCondition: STORYBOARD_CONDITIONS.video,
      soundCondition: STORYBOARD_CONDITIONS.sound,
      imageGuide: STORYBOARD_IMAGE_GUIDE,
      customInstruction,
      backgroundInstruction: STORYBOARD_INSTRUCTIONS.background,
      negativeInstruction: STORYBOARD_INSTRUCTIONS.negative,
      videoInstruction: STORYBOARD_INSTRUCTIONS.video,
      imageInstruction: STORYBOARD_INSTRUCTIONS.image,
      clipCount: String(totalCutCount),
      imagePromptQA: STORYBOARD_INSTRUCTIONS.imagePromptQA,
      selectedTrailerScript: "",
      isTrailerMode: false,
      detectedLocations,
      locationsSource,
      adaptedScenes: resultForPart.adaptedScenes ?? undefined,
      genre: resultForPart.genre ?? undefined,
      targetTime: resultForPart.estimatedTotalDuration
        ? parseDurationToMMSS(resultForPart.estimatedTotalDuration)
        : undefined,
      skipRag,
      adaptationVersion: isV2 ? 'v2' : undefined,
      characterAppearances,
      styleHint,
      // #861: this screen's picker drives both stages — the adaptation job above
      // and this chained storyboard job. The Storyboard stage is visibility:'tool'
      // (projectTypes.ts), so this is the only reachable place to pick a provider
      // for a storyboard run.
      llmProvider: llmProvider || undefined,
    }, selectedPartIndex);
  }, [
    resultForPart,
    splitParts,
    selectedSourceText,
    selectedPartIndex,
    currentProjectId,
    currentProject,
    directingStyleId,
    customInstruction,
    totalCutCount,
    skipRag,
    llmProvider,
    startStoryboardGeneration,
    toast,
    t,
  ]);

  /**
   * Storyboard job feedback for the part on screen (#731 follow-up). The Storyboard
   * stage is `visibility: 'tool'` now, so this page is the only surface a normal
   * user sees — without this a failed job is silent and a finished one invisible.
   * Scenes are read per part, not from the convenience accessor, because the
   * accessor tracks `activePartIndex` which the Storyboard screen also moves.
   */
  const storyboardScenesForPart = getScenesForPart(selectedPartIndex);

  // #902: the storyboard is built only from an approved plan, so approving is what starts it —
  // saving a freshly generated script no longer does. Regenerating writes a new jobId, which
  // clears the approval and waits for the next one. ContinueAutomationBanner holds its own
  // storyboard step to the same approval in expert mode, so the two never both start one.
  // A part that already has a storyboard (e.g. built before approval existed) is only rebuilt
  // when this screen regenerated its plan; otherwise approving would silently overwrite it.
  const handleApprovePlan = useCallback(async () => {
    const partIndex = selectedPartIndex;
    if (!(await handleMarkReviewed())) return;
    const stale = regeneratedPartsRef.current.has(partIndex);
    if (storyboardScenesForPart.length > 0 && !stale) return;
    regeneratedPartsRef.current.delete(partIndex);
    void handleGenerateStoryboard();
  }, [handleMarkReviewed, handleGenerateStoryboard, selectedPartIndex, storyboardScenesForPart.length]);

  return (
    <ReadingContext.Provider value={reading}>
    <div className="space-y-6">
      {/* Simple mode: Story Adaptation is the first step, so ID conversion (already run
          headlessly by the guided ingest) is just a small status/re-run chip here. It
          never gates adaptation. Expert mode keeps the full ID Converter as step 1. */}
      {uiMode === "simple" && <IdConversionChip />}

      {/* Shortcut tip — expert mode only. In simple mode adaptation is already the first step and
          the source is loaded, so "start here without a previous step / import a .txt" is misleading. */}
      {uiMode !== "simple" && (
        <div className="flex items-start gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2.5 text-sm text-sky-800 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-300">
          <ChevronRight className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            <strong>{t("story_adaptation_tip_title")}</strong> {t("story_adaptation_tip_body")}
          </span>
        </div>
      )}

      {/* Part switcher — deliberately outside the 생성 조건 bar. That bar unmounts
          once a part has a saved script (`showConfig`), so keeping the chips in
          there made switching parts to *review* another script require going
          through 스크립트 재생성 first. */}
      {availablePartIndices.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {availablePartIndices.map((index) => (
            <Button
              key={index}
              variant="ghost"
              className={`h-auto px-4 py-2 rounded-lg text-sm font-medium ${
                selectedPartIndex === index
                  ? "bg-[#619CD1] text-white hover:bg-[#619CD1]"
                  : "bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600"
              }`}
              onClick={() => {
                setSelectedPartIndex(index);
                setStoryAdaptationActivePartIndex(index);
                setOpenSceneIndex(null);
              }}
            >
              {t("story_adaptation_part")} {index + 1}
            </Button>
          ))}
        </div>
      )}

      {showConfig && (
        <div className="space-y-3">
          {/* ── 생성 조건 ── source part + the Stage 1 pipeline settings ── */}
          <CollapsibleBar
            title={t("story_adaptation_conditions")}
            open={showConditions && !isGenerating}
            onToggle={() => setShowConditions((prev) => !prev)}
          >
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                  {t("story_adaptation_source_text")}
                </label>
                <Button
                  variant="outline"
                  className="h-auto gap-1.5 rounded-md border-sky-400 bg-sky-50 px-3 py-1.5 text-xs font-medium text-sky-700 hover:bg-sky-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-sky-700 dark:bg-sky-950 dark:text-sky-300 dark:hover:bg-sky-900"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isGenerating}
                >
                  <Upload className="h-3.5 w-3.5" />
                  {t("story_adaptation_import_txt")}
                </Button>
                <input
                  type="file"
                  accept=".txt,text/plain"
                  ref={fileInputRef}
                  className="hidden"
                  onChange={handleFileChange}
                />
              </div>

              {availablePartIndices.length > 0 ? (
                hasSourceText ? (
                  <div className="p-4 bg-gray-100 dark:bg-gray-700 rounded-lg">
                    <div className="flex justify-between items-center mb-2">
                      <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
                        {t("story_adaptation_part")} {selectedPartIndex + 1}{" "}
                        {t("story_adaptation_preview")}
                      </span>
                      <span className="text-xs text-gray-500 dark:text-gray-400">
                        {selectedSourceText.length.toLocaleString()}{" "}
                        {t("story_adaptation_chars")}
                      </span>
                    </div>
                    {usingSavedSource && (
                      <p className="mb-2 text-xs text-gray-500 dark:text-gray-400">
                        {t("story_adaptation_source_from_last_run")}
                      </p>
                    )}
                    <div className="max-h-24 overflow-y-auto scrollbar-hide">
                      <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
                        {selectedSourceText.slice(0, 300)}
                        {selectedSourceText.length > 300 && "..."}
                      </pre>
                    </div>
                  </div>
                ) : (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
                    {t("story_adaptation_source_missing")}
                  </div>
                )
              ) : (
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  {t("story_adaptation_no_parts_hint")}
                </p>
              )}

              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                    {t("story_adaptation_target_duration")}
                  </label>
                  <div className="flex flex-wrap gap-2">
                    {durationOptions.map((option) => (
                      <Button
                        key={option}
                        type="button"
                        variant="ghost"
                        className={`h-auto px-4 py-2 rounded-full text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${
                          targetDuration === option
                            ? "bg-[#619CD1] text-white hover:bg-[#619CD1]"
                            : "bg-gray-100 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-600"
                        }`}
                        onClick={() => setTargetDuration(option)}
                        disabled={isGenerating}
                      >
                        {option}
                      </Button>
                    ))}
                  </div>
                </div>

                <div>
                  <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                    {t("story_adaptation_genre")}
                  </label>
                  <select
                    className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
                    value={genreHint}
                    onChange={(e) => setGenreHint(e.target.value)}
                    disabled={isGenerating || workGenre !== null}
                  >
                    {!genreHint && <option value="" disabled>{t("genre_select_required")}</option>}
                    {WORK_GENRES.map((opt) => (
                      <option key={opt.id} value={opt.id}>{t(opt.labelKey)}</option>
                    ))}
                  </select>
                  {workGenre !== null && (
                    <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{t("genre_locked_hint")}</p>
                  )}
                </div>
              </div>
            </div>
          </CollapsibleBar>

          {/* ── 생성 구성 ── */}
          <CollapsibleBar
            title={t("story_adaptation_composition")}
            open={showComposition && !isGenerating}
            onToggle={() => setShowComposition((prev) => !prev)}
          >
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-6">
                <div>
                  <label className="block mb-1.5 text-sm font-medium text-gray-700 dark:text-gray-300">
                    {t("story_adaptation_cut_count")}
                  </label>
                  <select
                    value={totalCutCount}
                    onChange={(e) => setPipelineSettings({ totalCutCount: parseInt(e.target.value, 10) })}
                    disabled={isGenerating}
                    title={t("story_adaptation_cut_count_hint")}
                    className="w-28 rounded-lg border border-gray-300 bg-white p-2 text-sm text-gray-900 focus:border-[#619CD1] focus:outline-none focus:ring-[#619CD1] dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200"
                  >
                    {clipCountOptions.map((option) => (
                      <option key={option} value={option}>{option}</option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block mb-1.5 text-sm font-medium text-gray-700 dark:text-gray-300">
                    {t("llm_provider_label")}
                  </label>
                  <select
                    value={llmProvider}
                    onChange={(e) => setPipelineSettings({ llmProvider: e.target.value as PipelineSettings["llmProvider"] })}
                    disabled={isGenerating}
                    title={t("llm_provider_hint")}
                    className="w-40 rounded-lg border border-gray-300 bg-white p-2 text-sm text-gray-900 focus:border-[#619CD1] focus:outline-none focus:ring-[#619CD1] dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200"
                  >
                    <option value="">{t("llm_provider_default")}</option>
                    <option value="gemini">{t("llm_provider_gemini")}</option>
                    <option value="openai">{t("llm_provider_openai")}</option>
                    <option value="anthropic">{t("llm_provider_anthropic")}</option>
                  </select>
                </div>

                <div className="min-w-[16rem] flex-1">
                  <label className="block mb-1.5 text-sm font-medium text-gray-700 dark:text-gray-300">
                    {t("story_adaptation_directing_style")}
                  </label>
                  <select
                    className="block w-full rounded-lg border border-gray-300 bg-white p-2.5 text-sm text-gray-900 focus:border-[#619CD1] focus:outline-none focus:ring-[#619CD1] dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200"
                    value={directingStyleId ?? ""}
                    onChange={(e) => setDirectingStyleId(e.target.value || undefined)}
                    disabled={isGenerating}
                  >
                    <option value="">{t("story_adaptation_directing_style_none")}</option>
                    {ALL_STYLE_IDS.map((styleId) => (
                      <option key={styleId} value={styleId}>{styleLabel(styleId)}</option>
                    ))}
                  </select>
                </div>
              </div>

              {/* ── 추가 설정 ── unchanged from the previous Advanced Settings ── */}
              <CollapsibleBar
                title={t("story_adaptation_additional_settings")}
                open={showAdvancedSettings}
                onToggle={() => setShowAdvancedSettings((prev) => !prev)}
                headerAside={
                  (customInstruction.trim() || skipRag) ? (
                    <span className="text-xs font-normal text-sky-600 dark:text-sky-400">
                      {t("story_adaptation_active")}
                    </span>
                  ) : null
                }
              >
                <div className="space-y-4">
                  <div>
                    <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                      {t("story_adaptation_custom_instructions")}
                    </label>
                    <Textarea
                      rows={3}
                      className="block w-full p-2.5 !text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border-gray-300 dark:border-gray-600 focus-visible:ring-[#619CD1] resize-none"
                      placeholder={t("story_adaptation_custom_instructions_placeholder")}
                      value={customInstruction}
                      onChange={(e) => setCustomInstruction(e.target.value)}
                      disabled={isGenerating}
                    />
                  </div>

                  <div>
                    <label className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300">
                      {t("story_adaptation_evaluation")}
                    </label>
                    <label className="flex items-center gap-2.5 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={skipRag}
                        onChange={(e) => setSkipRag(e.target.checked)}
                        disabled={isGenerating}
                        className="h-4 w-4 rounded border-gray-300 text-[#619CD1] focus:ring-[#619CD1]"
                      />
                      <span className="text-sm text-gray-600 dark:text-gray-400">
                        {t("story_adaptation_skip_rag")}{" "}
                        <span className="text-xs text-gray-400 dark:text-gray-500">
                          {t("story_adaptation_skip_rag_hint")}
                        </span>
                      </span>
                    </label>
                  </div>

                </div>
              </CollapsibleBar>
            </div>
          </CollapsibleBar>

          {/* Primary action / cancel */}
          <div className="flex items-center justify-center gap-3 pt-1">
            {isGenerating ? (
              <Button
                className="h-auto gap-1.5 rounded-md bg-[#B4514F] px-5 py-2 text-sm font-medium hover:bg-[#9C4341]"
                onClick={handleCancel}
              >
                <X className="h-4 w-4" />
                {t("story_adaptation_cancel")}
              </Button>
            ) : (
              <Button
                className="h-auto gap-2 rounded-full bg-[#619CD1] px-10 py-2.5 text-sm font-semibold hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:opacity-50"
                onClick={handleGenerate}
                disabled={!hasSourceText}
              >
                <Sparkles className="h-4 w-4" />
                {resultForPart
                  ? t("story_adaptation_regenerate_adaptation")
                  : t("story_adaptation_generate_script")}
              </Button>
            )}

            {!isGenerating && missingPartIndices.length > 1 && (
              <button
                className="inline-flex items-center gap-2 rounded-full border border-[#619CD1] bg-white px-6 py-2.5 text-sm font-semibold text-[#619CD1] transition-colors hover:bg-sky-50 dark:bg-gray-900 dark:hover:bg-gray-800"
                onClick={handleGenerateAll}
              >
                <Sparkles className="h-4 w-4" />
                {interpolate(t("story_adaptation_generate_all"), { count: missingPartIndices.length })}
              </button>
            )}

            {false && (
              <button
                className="inline-flex items-center gap-2 rounded-md border border-[#619CD1] bg-white px-4 py-2 text-sm font-medium text-[#619CD1] transition-colors hover:bg-sky-50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-gray-900 dark:hover:bg-gray-800"
                onClick={handleCompare}
                disabled={isGenerating || comparisonInFlight || !hasSourceText}
                title={t("story_adaptation_compare_hint")}
              >
                {comparisonInFlight ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <GitCompare className="h-4 w-4" />
                )}
                {t("story_adaptation_compare")}
              </button>
            )}
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <span>{error}</span>
        </div>
      )}

      {/* Script-generating loading screen (#594) */}
      {isGeneratingHere && (
        <div className="flex flex-col items-center justify-center gap-5 py-16">
          <Loader2 className="h-20 w-20 animate-spin text-[#619CD1]" strokeWidth={1.5} />
          <p className="text-sm text-gray-600 dark:text-gray-300">
            {chainRemaining > 0
              ? interpolate(t("story_adaptation_chain_progress"), {
                  part: selectedPartIndex + 1,
                  remaining: chainRemaining,
                })
              : t("story_adaptation_generating")}
          </p>
        </div>
      )}

      {/* Comparison view */}
      {comparisonActive && (
        <AdaptationComparisonView
          withResult={withUpdate?.result}
          skipResult={skipUpdate?.result}
          withStatus={withStatus}
          skipStatus={skipStatus}
          withError={withUpdate?.error}
          skipError={skipUpdate?.error}
          onClose={cancelComparison}
        />
      )}

      {/* Result */}
      {resultForPart && !isGeneratingHere && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <h3 className="text-xl font-bold text-gray-900 dark:text-gray-100">
                {t("story_adaptation_script")}
                <span className="ml-2 text-sm font-normal text-gray-500 dark:text-gray-400">
                  ({resultForPart.adaptedScenes.length} {t("story_adaptation_scenes_suffix")}, {totalClips} {t("story_adaptation_clips_suffix")})
                </span>
              </h3>
              <EvalBadge schemaScore={schemaScore} />
              <LlmProvenanceBadge
                llmProvider={resultForPart.llmProvider}
                llmModel={resultForPart.llmModel}
              />
              {videoScriptStageId !== undefined && (
                <Button
                  variant="outline"
                  onClick={() => setStoryboardPopupOpen(true)}
                  className="h-auto gap-2 px-3 py-1.5 bg-gray-100 hover:bg-gray-200 text-gray-700 border-gray-300 rounded text-sm font-bold dark:bg-gray-700 dark:hover:bg-gray-600 dark:text-gray-300 dark:border-gray-600"
                  title={t("story_adaptation_video_script_hint")}
                >
                  <FileText className="w-4 h-4" />
                  {t("story_adaptation_video_script")}
                </Button>
              )}
              {isAdmin && isRc3Enabled() && rc3ScriptStageId !== undefined && (
                <Button
                  variant="outline"
                  onClick={() => setCurrentStage(rc3ScriptStageId)}
                  className="h-auto gap-2 px-3 py-1.5 bg-gray-100 hover:bg-gray-200 text-gray-700 border-gray-300 rounded text-sm font-bold dark:bg-gray-700 dark:hover:bg-gray-600 dark:text-gray-300 dark:border-gray-600"
                  title={t("story_adaptation_rc3_link_hint")}
                >
                  <GitCompare className="w-4 h-4" />
                  {t("story_adaptation_rc3_link")}
                </Button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <Button
                className="h-auto rounded-md bg-[#619CD1] px-4 py-1.5 text-sm font-medium hover:bg-[#4A84BA]"
                onClick={() => setConfigRevealed((prev) => !prev)}
              >
                {t("story_adaptation_regenerate_script")}
              </Button>
              <Button
                variant="outline"
                className="h-auto gap-1 rounded-md border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
                onClick={handleExportJSON}
              >
                <Download className="h-4 w-4" />
                {t("story_adaptation_download")}
              </Button>
              <Button
                className="h-auto gap-1 rounded-md bg-[#B4514F] px-3 py-1.5 text-sm font-medium hover:bg-[#9C4341]"
                onClick={handleClear}
              >
                <Trash2 className="h-4 w-4" />
                {t("story_adaptation_delete")}
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-sm text-gray-600 dark:text-gray-400">
            <span>{t("story_adaptation_meta_genre")}<strong className="text-gray-900 dark:text-gray-100">{resultForPart.genre}</strong></span>
            <span>·</span>
            <span>{t("story_adaptation_meta_total_duration")}<strong className="text-gray-900 dark:text-gray-100">{resultForPart.estimatedTotalDuration}</strong></span>
            <span>·</span>
            <span>{t("story_adaptation_meta_est_clip_duration")}<strong className="text-gray-900 dark:text-gray-100">{formatDuration(estimatedTotalDurationSeconds)}</strong></span>
          </div>

          {!!resultForPart.budgetOvershoot && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-300">
              {t("story_adaptation_budget_over")} {formatDuration(resultForPart.budgetOvershoot ?? 0)} —{" "}
              {t("story_adaptation_budget_actual")} {formatDuration(resultForPart.totalDurationSeconds ?? 0)} /{" "}
              {t("story_adaptation_budget_target")} {formatDuration(resultForPart.targetDurationSeconds ?? 0)}.{" "}
              {/* Rebalancing only shortens clips, never drops them: once every clip is
                  at the 5s floor, the clip count alone decides whether the target fits. */}
              {totalClips * MIN_CLIP_SECONDS > (resultForPart.targetDurationSeconds ?? 0)
                ? interpolate(t("story_adaptation_budget_too_many_clips"), {
                    clips: totalClips,
                    min: formatDuration(totalClips * MIN_CLIP_SECONDS),
                    target: formatDuration(resultForPart.targetDurationSeconds ?? 0),
                    max: Math.floor((resultForPart.targetDurationSeconds ?? 0) / MIN_CLIP_SECONDS),
                  })
                : t("story_adaptation_budget_note")}
            </p>
          )}

          <AdaptationCoverageNotice
            coverage={resultForPart.coverage}
            projectType={projectType}
            adaptedScenes={resultForPart.adaptedScenes}
            originalScenes={resultForPart.originalScenes}
          />
          <PartSeamSummary parts={storyAdaptation.parts} partIndex={selectedPartIndex} />
          <CarriedPlaceNote placeContext={resultForPart.placeContext} partIndex={selectedPartIndex} />

          {resultForPart.adaptationNotes && (
            <p className="rounded-lg bg-gray-100 px-3 py-2 text-sm text-gray-700 dark:bg-gray-800 dark:text-gray-300">
              <ReadingText text={resultForPart.adaptationNotes} />
            </p>
          )}

          {resultForPart.directionValidation && resultForPart.directionValidation.length > 0 && (() => {
            const counts = { HARD: 0, WARNING: 0, INFO: 0 };
            for (const m of resultForPart.directionValidation!) counts[m.severity]++;
            return (
              <div className="flex flex-wrap gap-2 items-center text-xs">
                <span className="text-gray-500 dark:text-gray-400">{t("story_adaptation_direction_validation")}</span>
                {counts.HARD > 0 && <span className="rounded-full bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300 px-2 py-0.5 font-semibold">{counts.HARD} {t("story_adaptation_severity_hard")}</span>}
                {counts.WARNING > 0 && <span className="rounded-full bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300 px-2 py-0.5 font-semibold">{counts.WARNING} {t("story_adaptation_severity_warn")}</span>}
                {counts.INFO > 0 && <span className="rounded-full bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400 px-2 py-0.5">{counts.INFO} {t("story_adaptation_severity_info")}</span>}
              </div>
            );
          })()}

          <RagProvenancePanel references={resultForPart.ragReferences} skipped={resultForPart.ragSkipped} />

          {uiMode === "expert" && storyboardScenesForPart.length > 0 && (
            <div role="tablist" className="inline-flex gap-1 rounded-lg border border-gray-200 p-1 dark:border-gray-700">
              {(["storyboard", "script"] as const).map((view) => (
                <button
                  key={view}
                  type="button"
                  role="tab"
                  aria-selected={expertView === view}
                  onClick={() => setExpertView(view)}
                  className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
                    expertView === view
                      ? "bg-[#619CD1] text-white"
                      : "text-gray-500 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-gray-800"
                  }`}
                >
                  {view === "storyboard" ? t("sbv_view_storyboard") : t("sbv_view_script")}
                </button>
              ))}
            </div>
          )}

          {uiMode === "expert" && storyboardScenesForPart.length > 0 && expertView === "storyboard" ? (
            <StoryboardViewer
              projectId={currentProjectId}
              partIndex={selectedPartIndex}
              adaptedScenes={resultForPart.adaptedScenes}
              editable
              refreshKey={storyboardScenesForPart}
              className="h-[70vh]"
            />
          ) : (
            <AdaptationOverview
              scenes={resultForPart.adaptedScenes}
              projectId={currentProjectId}
              partIndex={selectedPartIndex}
              hasStoryboard={storyboardScenesForPart.length > 0}
              orderLint={resultForPart.orderLint}
              hookCheck={resultForPart.hookCheck}
              placeContext={resultForPart.placeContext}
              onChangeHookType={handleChangeHookType}
              onUpdateScene={handleUpdateScene}
              hintSceneUids={hintSceneUids}
              onDismissHint={handleDismissHint}
            />
          )}

          <div className="flex justify-end">
            <Button
              type="button"
              variant="outline"
              onClick={() => setShowEditTable((open) => !open)}
              aria-expanded={showEditTable}
              className="h-auto gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium"
            >
              {showEditTable ? t("ov_edit_table_hide") : t("ov_edit_table_show")}
            </Button>
          </div>

          {showEditTable && (
          <ScriptTable
            scenes={resultForPart.adaptedScenes}
            openSceneIndex={openSceneIndex}
            onToggleScene={(index) => setOpenSceneIndex((prev) => (prev === index ? null : index))}
            onSaveSceneClips={handleSaveSceneClips}
            onUpdateScene={handleUpdateScene}
            onReorderScene={handleReorderScene}
            onDeleteScene={handleDeleteScene}
            references={resultForPart.ragReferences}
            directionValidation={resultForPart.directionValidation}
            orderLint={resultForPart.orderLint}
            hookCheck={resultForPart.hookCheck}
            placeContext={resultForPart.placeContext}
            onChangeHookType={handleChangeHookType}
            hintSceneUids={hintSceneUids}
            onDismissHint={handleDismissHint}
          />
          )}

          {/* #736 — asks why, after the fact. Never gates the edit. */}
          <ReasonCodePrompt pairs={pendingPairs} onSubmit={handleSubmitReason} />

          <StoryboardPopup
            open={storyboardPopupOpen}
            scenes={resultForPart.adaptedScenes}
            onSave={handleSaveStoryboardScenes}
            onClose={() => setStoryboardPopupOpen(false)}
            projectName={currentProject?.name}
            partNumber={(resultForPart.partIndex ?? selectedPartIndex) + 1}
            storyboardScenes={storyboardScenesForPart}
            onGoToVideoScript={
              videoScriptStageId !== undefined ? () => setCurrentStage(videoScriptStageId) : undefined
            }
          />
        </div>
      )}

      {/* The storyboard is generated automatically once the plan is approved (handleApprovePlan) and says
          nothing about it unless it fails, in which case 다시 시도 is offered below. */}
      {/* #978 — admin-only character reference format switch (temporary A/B). */}
      <CharRefFormatControl
        isAdmin={isAdmin}
        value={pipelineSettings.characterRefFormat}
        madeWith={storyboardScenesForPart[0]?.characterRefFormat}
        hasStoryboard={storyboardScenesForPart.length > 0}
        disabled={isGenerating || storyboardGenerator.isGenerating}
        onChange={(next) => setPipelineSettings({ characterRefFormat: next })}
      />
      <div className="flex items-center justify-center gap-3">
        {/* #733 / #902 — approving the plan is the storyboard trigger: read the script, approve,
            and the storyboard job starts. Editing a scene keeps the approval; regenerating the
            plan clears it. */}
        <Button
          variant="outline"
          className="h-auto gap-2 rounded-full border-gray-300 px-5 py-2.5 text-sm font-medium text-gray-600 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
          onClick={handleApprovePlan}
          disabled={!resultForPart?.jobId || isReviewed || isGenerating}
          title={t("story_adaptation_review_hint")}
        >
          <CheckCircle className="h-4 w-4" />
          {isReviewed ? t("story_adaptation_review_done") : t("story_adaptation_review_mark")}
        </Button>

      </div>

      {/* Storyboard job status — running / failed / done for the selected part. */}
      {!storyboardGenerator.isGenerating && storyboardGenerator.error && (
        <div className="flex flex-wrap items-center rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <strong className="font-semibold">
            {t("story_adaptation_storyboard_failed")}:{" "}
          </strong>
          <span>{storyboardGenerator.error}</span>
          <Button
            variant="outline"
            className="ml-3 h-auto gap-1.5 rounded-md px-3 py-1 text-xs"
            onClick={handleGenerateStoryboard}
            disabled={!resultForPart || isGenerating || !isReviewed}
            title={!isReviewed ? t("story_adaptation_storyboard_needs_approval") : undefined}
          >
            <Sparkles className="h-3.5 w-3.5" />
            {t("story_adaptation_regenerate_storyboard")}
          </Button>
        </div>
      )}

    </div>
    </ReadingContext.Provider>
  );
}
