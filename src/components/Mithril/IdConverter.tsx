"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Image from "next/image";
import { nanoid } from "nanoid";
import { Upload, Loader2, Save, FileUp, BookOpen, FileText, ChevronDown, CheckCircle2, Layers, Settings2 } from "lucide-react";
import { cn } from "@/ui";
import { WorkspaceTitle, WorkspaceToolbar, fieldClass } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { useProject } from "@/contexts/ProjectContext";
import { useMithril } from "./MithrilContext";
import {
  getIdConverter,
  saveIdConverter,
  updateIdConverter,
  updateIdConverterGlossary,
  deleteIdConverter,
  getChapter,
  saveChapter,
  getStorySplits,
  saveStorySplits,
  deleteStorySplits,
  getBackgrounds,
} from "./services/firestore";
import type {
  ChapterFile,
  ConvertedChapter,
  IdConverterEntity,
  IdConverterChunk,
  IdConverterStep,
  UpdateIdConverterInput,
  UploadType,
} from "./services/firestore/types";
import { ProcessingView, type BatchRecovery } from "./IdConverter/ProcessingView";
import { JobErrorDetails, type JobErrorDetail } from "./IdConverter/JobErrorDetails";
import { useIdConverterOrchestrator, IdConverterJobUpdate } from "./IdConverter/hooks/useIdConverterOrchestrator";
import { joinConvertedText, loadConvertedText } from "./IdConverter/idConverterChunks";
import {
  addFiles,
  addRow,
  chapterAnalysisState,
  fillRow,
  filledChapters,
  LEGACY_CHAPTER_ID,
  removeRow,
  reorderRows,
  rowsFromDoc,
  type ChapterRow,
} from "./IdConverter/chapterRows";
import { ChapterList } from "./IdConverter/ChapterList";
import { hasDownstreamOutput } from "./services/firestore/downstream";
import { getIdConverterChapterKey } from "./services/s3/types";
import { syncChapterOutputs, type ChapterSyncDeps } from "./IdConverter/chapterSync";
import { guidelinesForGenre } from "./StorySplitter/genrePresets";
import { WORK_GENRES, toWorkGenreId } from "./config/workGenres";
import { ConfirmDeleteDialog } from "./shared/ConfirmDeleteDialog";
import { ProjectSeriesNote } from "./shared/ProjectSeriesNote";
import { Button } from "@/features/studio/StudioButton";
import { isRc3ProjectType } from "./config/projectTypes";
import { takeStagedQuickstartText } from "@/lib/rc3/stagedText";

const MAX_FILE_SIZE = 10 * 1024 * 1024; // 10MB

// Sample files from UploadManager.
// The names are the Korean web novels' own titles — content, not UI chrome — and they have to
// match the filenames in public/samples. Translating them would break the lookup and mislabel
// the work. Same list, same reason, in UploadManager.tsx.
/* eslint-disable mithril/no-raw-hangul */
const SAMPLE_FILES = [
  {
    name: "내 딸이 검술천재",
    path: "/samples/내 딸이 검술천재.txt",
    thumbnail: "/samples/thumbnails/내 딸이 검술 천재.webp",
  },
  {
    name: "레벨업하는 무신님",
    path: "/samples/레벨업하는 무신님.txt",
    thumbnail: "/samples/thumbnails/레벨업하는 무신님.webp",
  },
  {
    name: "리더 -읽는 자-",
    path: "/samples/리더 -읽는 자-.txt",
    thumbnail: "/samples/thumbnails/리더-읽는 자.webp",
  },
  {
    name: "마성의 신입사원",
    path: "/samples/마성의 신입사원 1~50.txt",
    thumbnail: "/samples/thumbnails/마성의 신입사원.jpg",
  },
  {
    name: "맛있는 스캔들",
    path: "/samples/맛있는 스캔들 1~50.txt",
    thumbnail: "/samples/thumbnails/맛있는 스캔들.jpg",
  },
  {
    name: "손님(개정판)",
    path: "/samples/손님(개정판).txt",
    thumbnail: "/samples/thumbnails/손님.jpg",
  },
  {
    name: "언니의 인생을 연기중입니다.",
    path: "/samples/언니의 인생을 연기중입니다..txt",
    thumbnail: "/samples/thumbnails/언니의인생을연기중입니다.jpg",
  },
  {
    name: "이세계의 정령사가 되었다",
    path: "/samples/이세계의 정령사가 되었다.txt",
    thumbnail: "/samples/thumbnails/이세계의 정령사가 되었다.webp",
  },
  {
    name: "전생의 프로",
    path: "/samples/전생의 프로1-40.txt",
    thumbnail: "/samples/thumbnails/전생의 프로가 꿀 빠는 법.webp",
  },
  {
    name: "주인공들이 동물센터로 쳐들어왔다",
    path: "/samples/주인공들이 동물센터로 쳐들어왔다.txt",
    thumbnail: "/samples/thumbnails/주인공들이 동물센터로 쳐들어왔다.jpg",
  },
];
/* eslint-enable mithril/no-raw-hangul */

interface ProjectState {
  fileName: string;
  originalFullText: string;
  fileUri?: string;
  glossary: IdConverterEntity[];
  chunks: IdConverterChunk[];
  /** Joined converted text fetched from S3 (#895); empty for legacy inline-chunk docs. */
  convertedText?: string;
  currentStep: IdConverterStep;
  uploadType?: 'novel' | 'chapter';
  batchJobId?: string;
  batchRetryCount?: number;
  /** Single Chapter (#1035): the stored files in row order, and what the last analysis used. */
  chapters?: ChapterFile[];
  analyzedChapterIds?: string[];
  analyzedUploadType?: UploadType;
  convertedChapters?: ConvertedChapter[];
}

// Reads/writes the chapter artifacts for syncChapterOutputs (#1035).
const chapterSyncDeps: ChapterSyncDeps = {
  fetchText: async (url) => {
    const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(url)}`);
    if (!res.ok) throw new Error(`Failed to load chapter text (${res.status})`);
    return res.text();
  },
  getChapter,
  saveChapter,
  getStorySplits,
  saveStorySplits,
};

// Converted text lives in S3 for new conversions (#895); legacy docs keep it in
// inline chunks. A failed fetch must not break loading the stage.
const loadConvertedTextSafe = async (
  doc: Parameters<typeof loadConvertedText>[0],
): Promise<string> => {
  try {
    return await loadConvertedText(doc);
  } catch (err) {
    console.error("[IdConverter] Failed to load converted text:", err);
    return "";
  }
};

// How many times a dead batch job is silently resubmitted before the user is
// shown the retry surface instead. Each attempt costs LLM credits per chunk.
const MAX_BATCH_AUTO_RETRIES = 2;

// A batch job still sitting at "pending" this long was never claimed by a
// worker — the enqueue failed after the job doc was written (e.g. Redis
// unreachable), so no subscription update will ever arrive for it.
const STALE_PENDING_JOB_MS = 2 * 60 * 1000;

// 몇 화 (episode count) feeds StorySplitter's numParts. Mirrors the backend
// contract (`num_parts: Field(ge=2, le=50)`) and StorySplitter's own default.
const EPISODE_COUNT_MIN = 2;
const EPISODE_COUNT_MAX = 50;
const EPISODE_COUNT_DEFAULT = 8;

/** True when a job's last write is older than the stale threshold. */
const isJobStale = (job: { updatedAt?: string; createdAt?: string }): boolean => {
  const stamp = job.updatedAt || job.createdAt;
  if (!stamp) return false;
  const ts = new Date(stamp).getTime();
  if (!Number.isFinite(ts)) return false;
  return Date.now() - ts > STALE_PENDING_JOB_MS;
};

const INITIAL_STATE: ProjectState = {
  fileName: "",
  originalFullText: "",
  glossary: [],
  chunks: [],
  currentStep: "upload",
  uploadType: undefined,
  batchJobId: undefined,
};

export default function IdConverter() {
  const { t } = useLanguage();
  const { currentProjectId, currentProject } = useProject();
  const {
    customApiKey,
    uploadType,
    setUploadType,
    pipelineSettings,
    setPipelineSettings,
    setNextStageBlockedReason,
    startStorySplit,
    clearStorySplit,
    storySplitter,
    storyAdaptation,
    goToNextStage,
  } = useMithril();

  const [state, setState] = useState<ProjectState>(INITIAL_STATE);
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [loadingStatus, setLoadingStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  // Diagnostics behind the error banner's disclosure; see JobErrorDetails.
  const [errorDetail, setErrorDetail] = useState<JobErrorDetail | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState<string>("");
  const [glossaryJobId, setGlossaryJobId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // 영상 구성 (Video Configuration) panel — shared pipeline settings, #593
  const durationOptions = ["30s", "60s", "90s", "180s"];
  const [isVideoConfigOpen, setIsVideoConfigOpen] = useState(false);
  // Starts unselected (not durationOptions[0]) so the field has a genuine
  // "not chosen yet" state to gate on — see videoConfigComplete below.
  const [targetDuration, setTargetDuration] = useState("");
  // The work's genre (#920): required, one of WORK_GENRES, frozen for every part.
  // Starts unselected so the field has a genuine "not chosen yet" state to gate on.
  const [genreHint, setGenreHint] = useState("");
  // Once any part has been adapted under the work's genre, changing it here would
  // give later parts a different genre (and direction type) than earlier ones.
  const genreLocked =
    toWorkGenreId(pipelineSettings.genreHint) !== null &&
    (storyAdaptation.isGenerating || Object.keys(storyAdaptation.parts).length > 0);
  // 몇 화 -> StorySplitter's numParts. Same default (8) and same range the
  // backend accepts (num_parts: ge=2, le=50).
  const [episodeCount, setEpisodeCount] = useState(EPISODE_COUNT_DEFAULT);
  const [customInstruction, setCustomInstruction] = useState("");
  const [settingsSaved, setSettingsSaved] = useState(false);
  // Required-field gate (target duration / genre / episode count): "touched" is
  // tracked separately from value because episode count always has a numeric
  // default, so value-emptiness can't signal "unselected" the way it does for
  // duration/genre. Box-color feedback and the
  // Next-button gate both read off these flags — see videoConfigComplete below.
  const [durationTouched, setDurationTouched] = useState(false);
  const [genreTouched, setGenreTouched] = useState(false);
  const [episodeCountTouched, setEpisodeCountTouched] = useState(false);
  // Gate 2 (#679) is a deploy-wide mode selector, so all this component decides
  // is which controls are worth showing. Mirrors StorySplitter's own fetch —
  // with the flag off (every deploy today) this stays false and the classic
  // 몇 화 control renders.
  const [episodeModeEnabled, setEpisodeModeEnabled] = useState(false);

  // Episode count / series ID are alternate controls for the same slot (#679's
  // episode mode swaps one for the other) — required only while actually
  // rendered. Custom instruction stays optional per its own copy.
  const episodeCountRequired = uploadType !== 'chapter' && !episodeModeEnabled;
  const videoConfigComplete =
    durationTouched && genreTouched && (!episodeCountRequired || episodeCountTouched);

  // Prefill from previously saved pipeline settings, once loaded
  const pipelineSettingsAppliedRef = useRef(false);
  useEffect(() => {
    if (pipelineSettingsAppliedRef.current) return;
    if (!pipelineSettings || Object.keys(pipelineSettings).length === 0) return;
    pipelineSettingsAppliedRef.current = true;
    if (pipelineSettings.targetDuration) { setTargetDuration(pipelineSettings.targetDuration); setDurationTouched(true); }
    // Old spellings ("Sci-Fi") map onto the current ids; "Fantasy" — now split in
    // two — and unknown values leave the field unpicked so the user chooses again.
    const savedGenre = toWorkGenreId(pipelineSettings.genreHint);
    if (savedGenre) { setGenreHint(savedGenre); setGenreTouched(true); }
    if (pipelineSettings.episodeCount) { setEpisodeCount(pipelineSettings.episodeCount); setEpisodeCountTouched(true); }
    if (pipelineSettings.customInstruction) setCustomInstruction(pipelineSettings.customInstruction);
  }, [pipelineSettings]);

  // Which split mode this deploy runs (Gate 2, #679). On failure the proxy
  // returns episodeModeEnabled=false, i.e. the classic fixed-parts controls.
  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        const response = await fetch("/api/story-splitter/orchestrator/config");
        if (!response.ok) return;
        const config = await response.json();
        if (!cancelled) setEpisodeModeEnabled(Boolean(config.episodeModeEnabled));
      } catch (err) {
        console.error("[IdConverter] Error loading story splitter config:", err);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, []);

  // #699: the split runs from this page, so its input has to exist first.
  // Converted chunks only land once the batch conversion reports "completed";
  // submitting earlier posts an empty `text` and the job fails on the backend.
  const convertedText = state.convertedText || joinConvertedText(state.chunks);
  const canGenerateStoryAdaptation =
    !isInitialLoading &&
    !isLoading &&
    state.currentStep === "completed" &&
    convertedText.length > 0 &&
    !storySplitter.isLoading;

  const splitParts = storySplitter.result?.parts ?? [];

  const handleGenerateStoryAdaptation = useCallback(async () => {
    // Single-chapter uploads skip Stage 2 entirely, so episodeCount is
    // meaningless there — don't persist a value the user can't see.
    await setPipelineSettings({
      targetDuration,
      genreHint,
      customInstruction,
      ...(uploadType === 'chapter' ? {} : { episodeCount }),
    });
    setSettingsSaved(true);
    setTimeout(() => setSettingsSaved(false), 2000);

    // Chapter uploads already have their single-part storySplits written by
    // syncConversionOutputs, so there is nothing to split — just move on.
    if (uploadType === 'chapter') {
      goToNextStage();
      return;
    }

    if (!convertedText) return;

    // The panel's 장르 is not StorySplitter's genre picker; map it, never index
    // GENRE_PRESETS with it. See guidelinesForGenre.
    const guidelines = guidelinesForGenre(genreHint);

    // Regenerate path: drop the previous split (Firestore doc included) before
    // resubmitting, so a failed rerun can't leave the old parts on screen
    // looking like the new ones.
    if (storySplitter.result) await clearStorySplit();

    if (episodeModeEnabled) {
      // numParts is ignored by the backend here; the AI decides the count.
      // autoEpisodes mirrors the backend flag rather than driving it — the
      // backend ORs the two, so this stays correct if the flag flips mid-session.
      await startStorySplit(convertedText, guidelines, episodeCount, {
        autoEpisodes: true,
        seriesId: currentProject?.seriesId,
      });
      return;
    }

    // numParts === 1 is unreachable from here on purpose: the panel input clamps
    // to EPISODE_COUNT_MIN (2), and a genuinely single-part story is expressed
    // by the 단일 챕터 upload type, which takes the branch above.
    await startStorySplit(convertedText, guidelines, episodeCount);
  }, [
    setPipelineSettings,
    targetDuration,
    genreHint,
    episodeCount,
    customInstruction,
    uploadType,
    convertedText,
    episodeModeEnabled,
    currentProject?.seriesId,
    startStorySplit,
    clearStorySplit,
    storySplitter.result,
    goToNextStage,
  ]);

  // Reload data from Firestore with retry for eventual consistency
  const reloadData = useCallback(async (retryCount = 0, clearLoadingOnComplete = false, expectGlossary = false) => {
    if (!currentProjectId) return;

    try {
      const doc = await getIdConverter(currentProjectId);
      if (doc) {

        // If we expect glossary data but it's not there yet, retry
        if (expectGlossary && retryCount < 5 && (!doc.glossary || doc.glossary.length === 0 || doc.currentStep === "upload")) {
          const delay = Math.min(500 * Math.pow(2, retryCount), 3000);
          await new Promise(resolve => setTimeout(resolve, delay));
          await reloadData(retryCount + 1, clearLoadingOnComplete, expectGlossary);
          return;
        }

        // Fetch text from S3 if textFileUrl exists, otherwise use legacy originalFullText
        let originalFullText = doc.originalFullText || "";
        if (doc.textFileUrl) {
          try {
            // Use proxy to avoid CORS issues on Vercel deployment
            const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(doc.textFileUrl)}`;
            const textResponse = await fetch(proxyUrl);
            if (textResponse.ok) {
              originalFullText = await textResponse.text();
            }
          } catch (fetchErr) {
            console.error("[IdConverter] reloadData - Error fetching text from S3:", fetchErr);
          }
        }

        const loadedConvertedText = doc.currentStep === "completed" ? await loadConvertedTextSafe(doc) : "";
        setState({
          fileName: doc.fileName,
          originalFullText,
          fileUri: doc.fileUri,
          glossary: doc.glossary || [],
          chunks: doc.chunks || [],
          convertedText: loadedConvertedText,
          currentStep: doc.currentStep || "upload",
          uploadType: doc.uploadType,
          batchJobId: doc.batchJobId,
          batchRetryCount: doc.batchRetryCount,
          chapters: doc.chapters,
          analyzedChapterIds: doc.analyzedChapterIds,
          analyzedUploadType: doc.analyzedUploadType,
          convertedChapters: doc.convertedChapters,
        });

        // Sync uploadType with MithrilContext if it exists in the document
        if (doc.uploadType) {
          setUploadType(doc.uploadType);
        }

        // Clear loading state after data is loaded
        if (clearLoadingOnComplete) {
          setIsLoading(false);
          setLoadingStatus("");
        }
      } else if (retryCount < 3) {
        // Document not found, retry after a short delay
        await new Promise(resolve => setTimeout(resolve, 1000));
        await reloadData(retryCount + 1, clearLoadingOnComplete, expectGlossary);
      } else if (clearLoadingOnComplete) {
        // Max retries reached, still clear loading
        setIsLoading(false);
        setLoadingStatus("");
      }
    } catch (err) {
      console.error("Error reloading IdConverter from Firestore:", err);
      if (clearLoadingOnComplete) {
        setIsLoading(false);
        setLoadingStatus("");
      }
    }
  }, [currentProjectId]);

  // Ref to track glossary job ID synchronously (avoids race condition with state)
  const glossaryJobIdRef = useRef<string | null>(null);

  // Snapshot of the glossary in Firestore before a rerun overwrites it (#768 / B2-d).
  // Only set when the rerun starts from a non-empty glossary — a first upload has
  // nothing to lose.
  const prevGlossaryRef = useRef<IdConverterEntity[] | null>(null);

  const [glossaryWarning, setGlossaryWarning] = useState<{
    roomNames: string[];
    onKeepNew: () => void;
    onRevert: () => void;
  } | null>(null);

  // A glossary rerun completes by overwriting the IdConverter doc directly from
  // the worker — there is no pre-write hook to intercept. Instead, diff the
  // snapshot taken before submit against what landed, and if a LOCATION variant
  // an existing background resolves to (`matchedLocationId`) got dropped, warn
  // before adopting the change into the UI. Reverting is the explicit action:
  // dismissing the dialog (ESC / backdrop / cancel) keeps the new glossary, so
  // a stray click can never write to Firestore.
  const checkGlossaryRegressionAndReload = useCallback(async () => {
    if (!currentProjectId) return;
    const prevGlossary = prevGlossaryRef.current;
    prevGlossaryRef.current = null;

    if (prevGlossary && prevGlossary.length > 0) {
      try {
        const newDoc = await getIdConverter(currentProjectId);
        const newGlossary = newDoc?.glossary || [];

        const locationVariantIds = (glossary: IdConverterEntity[]) =>
          new Set(
            glossary
              .filter((e) => e.type === "LOCATION")
              .flatMap((e) => e.variants.map((v) => v.id))
          );

        const prevIds = locationVariantIds(prevGlossary);
        const newIds = locationVariantIds(newGlossary);
        const removedIds = [...prevIds].filter((id) => !newIds.has(id));

        if (removedIds.length > 0) {
          const backgrounds = await getBackgrounds(currentProjectId);
          const affected = backgrounds.filter(
            (bg) => bg.matchedLocationId && removedIds.includes(bg.matchedLocationId)
          );

          if (affected.length > 0) {
            setGlossaryWarning({
              roomNames: affected.map((bg) => bg.name),
              onKeepNew: () => {
                setGlossaryWarning(null);
                reloadData(0, true, true);
              },
              onRevert: async () => {
                setGlossaryWarning(null);
                setLoadingStatus("Restoring previous glossary...");
                await updateIdConverterGlossary(currentProjectId, prevGlossary);
                await reloadData(0, true, true);
              },
            });
            return;
          }
        }
      } catch (err) {
        console.error("[IdConverter] Glossary regression check failed:", err);
      }
    }

    reloadData(0, true, true);
  }, [currentProjectId, reloadData]);

  // Handle job updates from orchestrator
  const handleJobUpdate = useCallback((update: IdConverterJobUpdate) => {

    if (update.jobType === "id_converter_glossary") {
      // Only process updates for the current glossary job
      const currentJobId = glossaryJobIdRef.current;
      if (!currentJobId || update.jobId !== currentJobId) {
        return;
      }

      if (update.status === "completed") {
        // Glossary analysis complete - reload data from Firestore
        // Keep loading indicator until data is actually loaded
        glossaryJobIdRef.current = null;
        setGlossaryJobId(null);
        setError(null); // Clear any previous errors
        setLoadingStatus(t("id_converter_status_loading_results"));

        // Reload with expectGlossary=true to retry until data is ready, after
        // checking whether this rerun silently dropped a location a background
        // already resolves to.
        checkGlossaryRegressionAndReload();
      } else if (update.status === "failed") {
        // Generic copy for the user, full detail behind the disclosure + console.
        // A raw "AI output validation failed (slot_validation): ..." string is
        // noise to someone who only uploaded a novel.
        const detail: JobErrorDetail = {
          message: update.error,
          code: update.errorCode,
          stage: update.validationStage,
        };
        console.error("[IdConverter] Glossary analysis failed", {
          jobId: update.jobId,
          ...detail,
        });
        setError(t("id_converter_error"));
        setErrorDetail(detail);
        setIsLoading(false);
        setLoadingStatus("");
        glossaryJobIdRef.current = null;
        setGlossaryJobId(null);
      } else if (update.status === "generating") {
        setLoadingStatus(t("id_converter_status_analyzing"));
        setError(null); // Clear errors when job starts processing
        setErrorDetail(null);
      }
    }
    // Batch job updates are handled by ProcessingView
  }, [checkGlossaryRegressionAndReload, currentProjectId, t]);

  // Initialize orchestrator hook
  const { submitGlossaryJob, getJobStatus, cancelJob } = useIdConverterOrchestrator({
    projectId: currentProjectId || "",
    customApiKey,
    onJobUpdate: handleJobUpdate,
    enabled: !!currentProjectId,
  });

  // Load from Firestore on mount and check for active jobs
  useEffect(() => {
    const loadData = async () => {
      if (!currentProjectId) {
        setIsInitialLoading(false);
        return;
      }

      try {
        const doc = await getIdConverter(currentProjectId);

        if (doc) {
          // Fetch text from S3 if textFileUrl exists, otherwise use legacy originalFullText
          let originalFullText = doc.originalFullText || "";
          if (doc.textFileUrl) {
            try {
              // Use proxy to avoid CORS issues on Vercel deployment
              const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(doc.textFileUrl)}`;
              const textResponse = await fetch(proxyUrl);
              if (textResponse.ok) {
                originalFullText = await textResponse.text();
              } else {
                console.error("[IdConverter] Failed to fetch text from S3:", textResponse.status);
              }
            } catch (fetchErr) {
              console.error("[IdConverter] Error fetching text from S3:", fetchErr);
            }
          }

          const loadedConvertedText = doc.currentStep === "completed" ? await loadConvertedTextSafe(doc) : "";
          setState({
            fileName: doc.fileName,
            originalFullText,
            fileUri: doc.fileUri,
            glossary: doc.glossary || [],
            chunks: doc.chunks || [],
            convertedText: loadedConvertedText,
            currentStep: doc.currentStep || "upload",
            uploadType: doc.uploadType,
            batchJobId: doc.batchJobId,
            batchRetryCount: doc.batchRetryCount,
            chapters: doc.chapters,
            analyzedChapterIds: doc.analyzedChapterIds,
            analyzedUploadType: doc.analyzedUploadType,
            convertedChapters: doc.convertedChapters,
          });

          // Sync uploadType with MithrilContext if it exists in the document
          if (doc.uploadType) {
            setUploadType(doc.uploadType);
          }

          // Check if there's an active glossary job
          const hasText = !!originalFullText || !!doc.textFileUrl;
          const shouldRestoreJob = doc.glossaryJobId && doc.currentStep === "upload" && hasText;

          if (shouldRestoreJob && doc.glossaryJobId) {
            // There might be a glossary job in progress - restore tracking
            const jobId = doc.glossaryJobId;

            // Set the ref first so subscription can handle updates
            glossaryJobIdRef.current = jobId;
            setGlossaryJobId(jobId);
            setIsLoading(true);
            setLoadingStatus(t("id_converter_status_analyzing"));

            // Manually fetch job status to handle the race condition where
            // the Firestore subscription fired before we restored the jobId
            try {
              const jobStatus = await getJobStatus(jobId);

              if (jobStatus.status === "completed") {
                // Job completed while we were away - reload data
                glossaryJobIdRef.current = null;
                setGlossaryJobId(null);
                setError(null);
                reloadData(0, true, true);
              } else if (jobStatus.status === "failed") {
                // Job failed while we were away. jobStatus.error is a JobError
                // object ({code, message, retryable}) — rendering it directly
                // printed "[object Object]".
                console.error("[IdConverter] Glossary analysis failed while away", {
                  jobId,
                  ...(jobStatus.error ?? {}),
                });
                setError(t("id_converter_error"));
                setErrorDetail({
                  message: jobStatus.error?.message,
                  code: jobStatus.error?.code,
                });
                setIsLoading(false);
                setLoadingStatus("");
                glossaryJobIdRef.current = null;
                setGlossaryJobId(null);
              }
              // If status is pending/generating, keep loading state - subscription will handle updates
            } catch (statusErr) {
              console.error("[IdConverter] Error fetching job status:", statusErr);
              // Job might not exist anymore - clear loading state
              setIsLoading(false);
              setLoadingStatus("");
              glossaryJobIdRef.current = null;
              setGlossaryJobId(null);
            }
          }
        }
      } catch (err) {
        console.error("Error loading IdConverter from Firestore:", err);
      } finally {
        setIsInitialLoading(false);
      }
    };

    loadData();
  }, [currentProjectId, getJobStatus, reloadData, t]);

  /**
   * Tell the worker to stop before we throw away the doc it is writing into.
   * No user-facing Stop button — conversion is mandatory, so cancelling is only
   * ever a side effect of resetting or uploading a different file. Skipping it
   * is not harmless: the worker's chunk writes are merge-writes, so an orphan
   * job recreates the document a reset just deleted, and keeps spending credits
   * per chunk on output nobody reads. Glossary jobs count too — the backend
   * auto-chains a batch job off a completed glossary job.
   */
  const cancelInFlightJobs = useCallback(async () => {
    // Local state lags the doc: the worker writes the chained batchJobId before
    // the glossary completes, and state only picks it up on the next reload. A
    // batch missed here reads the NEW source.txt from S3 with the old glossary
    // (#895), so read the ids off the doc too.
    let docJobIds: Array<string | undefined> = [];
    if (currentProjectId) {
      try {
        const doc = await getIdConverter(currentProjectId);
        docJobIds = [doc?.glossaryJobId, doc?.batchJobId];
      } catch (err) {
        console.warn("[IdConverter] Failed to read job ids before cancelling:", err);
      }
    }

    const inFlight = [
      ...new Set(
        [glossaryJobIdRef.current, state.batchJobId, ...docJobIds].filter(
          (id): id is string => !!id
        )
      ),
    ];

    await Promise.all(
      inFlight.map(async (jobId) => {
        const result = await cancelJob(jobId);
        if (!result.success) {
          console.warn(`[IdConverter] Failed to cancel job ${jobId}:`, result.error);
        }
      })
    );
  }, [cancelJob, currentProjectId, state.batchJobId]);

  // Process uploaded file using async job orchestrator
  const processFile = useCallback(
    async (file: File) => {
      if (!currentProjectId) {
        setError(t("id_converter_no_project"));
        return;
      }

      // Validate file type
      if (!file.name.endsWith(".txt") && !file.name.endsWith(".json") && file.type !== "text/plain") {
        setError(t("id_converter_invalid_file_type"));
        return;
      }

      // Validate file size
      if (file.size > MAX_FILE_SIZE) {
        setError(t("id_converter_file_too_large"));
        return;
      }

      // Full Novel (#1035, D15): a file is already there — ask before replacing it.
      if (uploadType !== 'chapter' && state.fileName && !window.confirm(t("id_converter_chapter_novel_replace_confirm"))) {
        return;
      }

      // A conversion still running would keep writing into the doc this upload
      // is about to overwrite — stop it first.
      await cancelInFlightJobs();

      // Reset all states for new upload
      setIsLoading(true);
      setError(null);
      setErrorDetail(null);
      setLoadingStatus("");
      glossaryJobIdRef.current = null;
      setGlossaryJobId(null);
      setSelectedFile("");

      try {
        const text = await file.text();
        const name = file.name.replace(/\.(txt|json)$/i, "");

        // Check if it's a saved project JSON
        if (file.name.endsWith(".json")) {
          try {
            const loadedState = JSON.parse(text) as ProjectState;
            setState(loadedState);

            // Upload text to S3 first (to avoid Firestore 1MB limit)
            setLoadingStatus(t("id_converter_status_uploading"));
            const s3Response = await fetch("/api/mithril/s3/text", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ projectId: currentProjectId, text: loadedState.originalFullText }),
            });
            const s3Data = await s3Response.json();
            if (!s3Response.ok || !s3Data.success) {
              throw new Error(s3Data.error || "Failed to upload text to S3");
            }
            const textFileUrl = s3Data.url;

            // Save to Firestore (with S3 URL, not the actual text)
            await saveIdConverter(currentProjectId, {
              fileName: loadedState.fileName,
              textFileUrl,
              fileUri: loadedState.fileUri,
              glossary: loadedState.glossary,
              chunks: loadedState.chunks,
              currentStep: loadedState.currentStep,
              uploadType: loadedState.uploadType,
            });

            setIsLoading(false);
            setLoadingStatus("");
            return;
          } catch {
            setError(t("id_converter_invalid_json"));
            setIsLoading(false);
            return;
          }
        }

        // New text file - clear old state first, then submit async glossary analysis job
        setLoadingStatus(t("id_converter_status_uploading"));

        // Snapshot the glossary about to be overwritten so the completion handler
        // can diff and warn if this rerun drops a location a background uses.
        // Read from Firestore rather than local `state` — this callback isn't
        // recreated on every state change, so `state` here can be stale.
        const existingDoc = await getIdConverter(currentProjectId);
        prevGlossaryRef.current =
          existingDoc?.glossary && existingDoc.glossary.length > 0 ? existingDoc.glossary : null;

        // Immediately clear old state (keep text in local state for UI)
        setState({
          fileName: name,
          originalFullText: text,
          glossary: [],
          chunks: [],
          currentStep: "upload",
          uploadType,
          chapters: existingDoc?.chapters,
        });

        // Upload text to S3 first (to avoid Firestore 1MB limit)
        const s3Response = await fetch("/api/mithril/s3/text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId: currentProjectId, text }),
        });
        const s3Data = await s3Response.json();
        if (!s3Response.ok || !s3Data.success) {
          throw new Error(s3Data.error || "Failed to upload text to S3");
        }
        const textFileUrl = s3Data.url;

        // Save initial state to Firestore (with S3 URL, not the actual text)
        setLoadingStatus(t("id_converter_status_submitting"));
        await saveIdConverter(currentProjectId, {
          fileName: name,
          textFileUrl,
          glossary: [],
          chunks: [],
          currentStep: "upload", // Will be updated to "analysis" when job completes
          uploadType,
        });
        // saveIdConverter overwrites the doc; the Single Chapter files stay stored (D12).
        if (existingDoc?.chapters?.length) {
          await updateIdConverter(currentProjectId, { chapters: existingDoc.chapters });
        }

        // Submit glossary analysis job via orchestrator
        setLoadingStatus(t("id_converter_status_analyzing"));
        const result = await submitGlossaryJob({});

        if (!result.success) {
          throw new Error(result.error || "Failed to submit glossary job");
        }

        // Store job ID for tracking (both ref and state)
        glossaryJobIdRef.current = result.jobId || null;
        setGlossaryJobId(result.jobId || null);

        // Save jobId to Firestore so it persists across page navigations
        if (result.jobId) {
          await updateIdConverter(currentProjectId, { glossaryJobId: result.jobId });
        }

        // Job is now running in background - UI will update via Firestore subscription
        // The loading state will be cleared when the job completes (in handleJobUpdate)
      } catch (err) {
        console.error("Error processing file:", err);
        setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
        setIsLoading(false);
        setLoadingStatus("");
      }
    },
    [currentProjectId, t, submitGlossaryJob, cancelInFlightJobs, uploadType, state.fileName]
  );

  // Handle sample file selection using async job orchestrator
  const handleFileSelect = useCallback(
    async (file: (typeof SAMPLE_FILES)[0]) => {
      if (!currentProjectId) {
        setError(t("id_converter_no_project"));
        return;
      }

      // Same as processFile: stop any conversion still writing into this doc.
      await cancelInFlightJobs();

      // Sample files are always treated as 'novel' type
      setUploadType('novel');

      // Reset all states for new upload
      setSelectedFile(file.path);
      setError(null);
      setErrorDetail(null);
      setIsLoading(true);
      setLoadingStatus(t("id_converter_status_loading_file"));
      glossaryJobIdRef.current = null;
      setGlossaryJobId(null);

      try {
        const response = await fetch(file.path);
        if (!response.ok) {
          throw new Error("Failed to load file");
        }
        const text = await response.text();

        // Same snapshot as the upload path (#768 / B2-d): loading a sample also
        // reruns the glossary and can drop a location a background resolves to.
        const existingDoc = await getIdConverter(currentProjectId);
        prevGlossaryRef.current =
          existingDoc?.glossary && existingDoc.glossary.length > 0 ? existingDoc.glossary : null;

        // Immediately clear old state (keep text in local state for UI)
        setState({
          fileName: file.name,
          originalFullText: text,
          glossary: [],
          chunks: [],
          currentStep: "upload",
          uploadType: 'novel', // Sample files are always novels
          chapters: existingDoc?.chapters,
        });

        // Upload text to S3 first (to avoid Firestore 1MB limit)
        setLoadingStatus(t("id_converter_status_uploading"));
        const s3Response = await fetch("/api/mithril/s3/text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId: currentProjectId, text }),
        });
        const s3Data = await s3Response.json();
        if (!s3Response.ok || !s3Data.success) {
          throw new Error(s3Data.error || "Failed to upload text to S3");
        }
        const textFileUrl = s3Data.url;

        // Save initial state to Firestore (with S3 URL, not the actual text)
        setLoadingStatus(t("id_converter_status_submitting"));
        await saveIdConverter(currentProjectId, {
          fileName: file.name,
          textFileUrl,
          glossary: [],
          chunks: [],
          currentStep: "upload",
          uploadType: 'novel', // Sample files are always novels
        });
        if (existingDoc?.chapters?.length) {
          await updateIdConverter(currentProjectId, { chapters: existingDoc.chapters });
        }

        // Submit glossary analysis job via orchestrator
        setLoadingStatus(t("id_converter_status_analyzing"));
        const result = await submitGlossaryJob({});

        if (!result.success) {
          throw new Error(result.error || "Failed to submit glossary job");
        }

        // Store job ID for tracking (both ref and state)
        glossaryJobIdRef.current = result.jobId || null;
        setGlossaryJobId(result.jobId || null);

        // Save jobId to Firestore so it persists across page navigations
        if (result.jobId) {
          await updateIdConverter(currentProjectId, { glossaryJobId: result.jobId });
        }

        // Job is now running in background - UI will update via Firestore subscription
      } catch (err) {
        console.error("Error loading file:", err);
        setError(err instanceof Error ? err.message : t("id_converter_load_failed"));
        setSelectedFile("");
        setIsLoading(false);
        setLoadingStatus("");
      }
    },
    [currentProjectId, submitGlossaryJob, setUploadType, cancelInFlightJobs, t]
  );

  // Drag and drop handlers
  const handleDrag = useCallback((e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === "dragenter" || e.type === "dragover") {
      setDragActive(true);
    } else if (e.type === "dragleave") {
      setDragActive(false);
    }
  }, []);

  const handleDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      e.stopPropagation();
      setDragActive(false);

      if (e.dataTransfer.files && e.dataTransfer.files[0]) {
        processFile(e.dataTransfer.files[0]);
      }
    },
    [processFile]
  );

  const handleFileInputChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      if (e.target.files && e.target.files[0]) {
        processFile(e.target.files[0]);
      }
      e.target.value = "";
    },
    [processFile]
  );

  // ---------------------------------------------------------------------------
  // Single Chapter rows (#1035)
  // ---------------------------------------------------------------------------
  const [rows, setRows] = useState<ChapterRow[]>(() => [{ rowId: nanoid(), file: null }]);
  const [uploadingRowIds, setUploadingRowIds] = useState<ReadonlySet<string>>(new Set());
  const rowsRef = useRef(rows);
  rowsRef.current = rows;
  // The rows as last stored, so a declined confirm can put a drag back.
  const committedRowsRef = useRef<ChapterRow[]>(rows);

  const rowsLoadedProjectRef = useRef<string | null>(null);
  useEffect(() => {
    if (isInitialLoading || !currentProjectId) return;
    if (rowsLoadedProjectRef.current === currentProjectId) return;
    rowsLoadedProjectRef.current = currentProjectId;
    (async () => {
      try {
        const idDoc = await getIdConverter(currentProjectId);
        const loaded = rowsFromDoc(idDoc, nanoid);
        committedRowsRef.current = loaded;
        setRows(loaded);
      } catch (err) {
        console.error("[IdConverter] Failed to load chapter rows:", err);
      }
    })();
  }, [isInitialLoading, currentProjectId]);

  const putChapterText = useCallback(
    async (fileName: string, text: string): Promise<ChapterFile> => {
      if (!currentProjectId) throw new Error(t("id_converter_no_project"));
      const id = nanoid();
      const res = await fetch("/api/mithril/s3/text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId: currentProjectId,
          text,
          textType: "id-converter-chapter",
          fileId: id,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.success) throw new Error(data.error || "Failed to upload text to S3");
      return {
        id,
        fileName,
        key: getIdConverterChapterKey(currentProjectId, id),
        url: data.url,
        charCount: text.length,
      };
    },
    [currentProjectId, t],
  );

  const uploadChapterFile = useCallback(
    async (file: File): Promise<ChapterFile> => {
      if (!/\.txt$/i.test(file.name) || file.size > MAX_FILE_SIZE) {
        throw new Error(interpolate(t("id_converter_chapter_file_error"), { name: file.name }));
      }
      return putChapterText(file.name, await file.text());
    },
    [putChapterText, t],
  );

  /**
   * Stores the filled rows as `chapters` (D6). An old project's one legacy file is copied to
   * a `chapters/` object on the first change (D11). A pure reorder of an analyzed set
   * rewrites the parts with no job (D7). Returns the rows as stored (legacy ids replaced).
   */
  const persistRows = useCallback(
    async (next: ChapterRow[]): Promise<ChapterRow[]> => {
      if (!currentProjectId) return next;
      const idDoc = await getIdConverter(currentProjectId);

      let stored = next;
      const legacyRow = next.find((r) => r.file?.id === LEGACY_CHAPTER_ID);
      let legacyNewId: string | null = null;
      if (legacyRow?.file) {
        const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(legacyRow.file.url)}`);
        if (!res.ok) throw new Error(`Failed to load chapter text (${res.status})`);
        const copied = await putChapterText(legacyRow.file.fileName, await res.text());
        legacyNewId = copied.id;
        stored = next.map((r) => (r.rowId === legacyRow.rowId ? { ...r, file: copied } : r));
      }

      const chapters = filledChapters(stored);
      const update: UpdateIdConverterInput = { chapters, uploadType: "chapter" };
      if (!idDoc) {
        update.fileName = "";
        update.glossary = [];
        update.chunks = [];
        update.currentStep = "upload";
      }
      // The legacy file was what the old result analyzed: carry that over to its new id so
      // only a real change makes the result stale.
      if (legacyNewId && idDoc && idDoc.analyzedChapterIds === undefined && idDoc.currentStep === "completed") {
        update.analyzedChapterIds = [legacyNewId];
        update.analyzedUploadType = idDoc.analyzedUploadType ?? idDoc.uploadType ?? "novel";
      }
      await updateIdConverter(currentProjectId, update);
      setState((prev) => ({
        ...prev,
        chapters,
        uploadType: "chapter",
        analyzedChapterIds: update.analyzedChapterIds ?? prev.analyzedChapterIds,
        analyzedUploadType: update.analyzedUploadType ?? prev.analyzedUploadType,
      }));

      const merged = await getIdConverter(currentProjectId);
      if (merged?.convertedChapters?.length && merged.currentStep === "completed") {
        const analysis = chapterAnalysisState({
          mode: "chapter",
          hasResult: true,
          currentIds: chapters.map((c) => c.id),
          doc: merged,
        });
        if (analysis === "reorder-only") {
          await syncChapterOutputs(currentProjectId, merged, chapterSyncDeps);
        }
      }

      committedRowsRef.current = stored;
      return stored;
    },
    [currentProjectId, putChapterText],
  );

  // D8: later stages were built for the old episodes — ask before changing them.
  const confirmChapterChange = useCallback(async (): Promise<boolean> => {
    if (!currentProjectId || state.currentStep !== "completed") return true;
    if (!(await hasDownstreamOutput(currentProjectId))) return true;
    return window.confirm(t("id_converter_chapter_downstream_confirm"));
  }, [currentProjectId, state.currentStep, t]);

  const applyRowChange = useCallback(
    async (next: ChapterRow[]) => {
      setRows(next);
      try {
        const stored = await persistRows(next);
        setRows(stored);
      } catch (err) {
        console.error("[IdConverter] Failed to save chapters:", err);
        setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
        setRows(committedRowsRef.current);
      }
    },
    [persistRows, t],
  );

  const handleChapterReorder = useCallback((ordered: ChapterRow[]) => {
    setRows((prev) => reorderRows(prev, ordered));
  }, []);

  const handleChapterReorderCommit = useCallback(async () => {
    const now = rowsRef.current;
    const before = filledChapters(committedRowsRef.current).map((c) => c.id);
    const after = filledChapters(now).map((c) => c.id);
    if (before.length === after.length && before.every((id, i) => id === after[i])) {
      committedRowsRef.current = now; // empty rows moved: UI only
      return;
    }
    if (!(await confirmChapterChange())) {
      setRows(committedRowsRef.current);
      return;
    }
    await applyRowChange(now);
  }, [confirmChapterChange, applyRowChange]);

  const handleChapterAddRow = useCallback(() => {
    setRows((prev) => addRow(prev, nanoid()));
  }, []);

  const handleChapterRemoveRow = useCallback(
    async (rowId: string) => {
      const row = rowsRef.current.find((r) => r.rowId === rowId);
      if (!row) return;
      const next = removeRow(rowsRef.current, rowId, nanoid());
      if (!row.file) {
        setRows(next); // empty row: UI only
        return;
      }
      if (!(await confirmChapterChange())) return;
      await applyRowChange(next);
    },
    [confirmChapterChange, applyRowChange],
  );

  const handleChapterPickFile = useCallback(
    async (rowId: string, file: File) => {
      if (!(await confirmChapterChange())) return;
      setError(null);
      setUploadingRowIds(new Set([rowId]));
      try {
        const chapter = await uploadChapterFile(file);
        await applyRowChange(fillRow(rowsRef.current, rowId, chapter));
      } catch (err) {
        setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
      } finally {
        setUploadingRowIds(new Set());
      }
    },
    [confirmChapterChange, uploadChapterFile, applyRowChange, t],
  );

  const handleChapterDropFiles = useCallback(
    async (files: File[]) => {
      if (!(await confirmChapterChange())) return;
      setError(null);
      setUploadingRowIds(new Set(["__drop__"]));
      try {
        const chapters = await Promise.all(files.map(uploadChapterFile));
        await applyRowChange(addFiles(rowsRef.current, chapters, nanoid));
      } catch (err) {
        setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
      } finally {
        setUploadingRowIds(new Set());
      }
    },
    [confirmChapterChange, uploadChapterFile, applyRowChange, t],
  );

  /** 작품분석 over the stored chapter files: one glossary, then the chained batch (R4–R6). */
  const analyzeChapterRows = useCallback(
    async (inputRows: ChapterRow[]) => {
      if (!currentProjectId) {
        setError(t("id_converter_no_project"));
        return;
      }
      await cancelInFlightJobs();
      setIsLoading(true);
      setError(null);
      setErrorDetail(null);
      setLoadingStatus(t("id_converter_status_submitting"));
      glossaryJobIdRef.current = null;
      setGlossaryJobId(null);
      setSelectedFile("");

      try {
        const stored = await persistRows(inputRows);
        setRows(stored);
        const chapters = filledChapters(stored);
        if (chapters.length === 0) throw new Error(t("id_converter_chapter_no_files"));

        // Snapshot the glossary about to be replaced, as the single-file path does.
        const existingDoc = await getIdConverter(currentProjectId);
        prevGlossaryRef.current =
          existingDoc?.glossary && existingDoc.glossary.length > 0 ? existingDoc.glossary : null;

        const analyzedChapterIds = chapters.map((c) => c.id);
        await updateIdConverter(currentProjectId, {
          glossary: [],
          chunks: [],
          currentStep: "upload",
          uploadType: "chapter",
          analyzedChapterIds,
          analyzedUploadType: "chapter",
          convertedTextUrl: null,
          convertedTextKey: null,
          convertedChapters: null,
          batchJobId: "",
        });
        setState((prev) => ({
          ...prev,
          glossary: [],
          chunks: [],
          convertedText: "",
          currentStep: "upload",
          uploadType: "chapter",
          chapters,
          analyzedChapterIds,
          analyzedUploadType: "chapter",
          convertedChapters: undefined,
          batchJobId: "",
        }));

        setLoadingStatus(t("id_converter_status_analyzing"));
        const result = await submitGlossaryJob({
          chapterSources: chapters.map(({ id, key }) => ({ id, key })),
        });
        if (!result.success) throw new Error(result.error || "Failed to submit glossary job");

        glossaryJobIdRef.current = result.jobId || null;
        setGlossaryJobId(result.jobId || null);
        if (result.jobId) {
          await updateIdConverter(currentProjectId, { glossaryJobId: result.jobId });
        }
        // The job runs in the background; handleJobUpdate clears the loading state.
      } catch (err) {
        console.error("Error analyzing chapters:", err);
        setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
        setIsLoading(false);
        setLoadingStatus("");
      }
    },
    [currentProjectId, t, cancelInFlightJobs, persistRows, submitGlossaryJob],
  );

  const handleChapterAnalyze = useCallback(() => {
    void analyzeChapterRows(rowsRef.current);
  }, [analyzeChapterRows]);

  // Single Chapter (#1035, D7, D12): the result no longer matches the files or the mode.
  const chapterStale =
    state.currentStep === "completed" &&
    chapterAnalysisState({
      mode: uploadType === 'chapter' ? 'chapter' : 'novel',
      hasResult: true,
      currentIds:
        uploadType !== 'chapter'
          ? []
          : state.chapters
            ? state.chapters.map((c) => c.id)
            : state.fileName
              ? [LEGACY_CHAPTER_ID]
              : [],
      doc: {
        chapters: state.chapters,
        analyzedChapterIds: state.analyzedChapterIds,
        analyzedUploadType: state.analyzedUploadType,
      },
    }) === 'stale';

  /**
   * Write the downstream artifacts the converted text feeds: the chapter doc
   * (IdConverter is Stage 1, so it stands in for the old UploadManager) and, for
   * single-chapter uploads, the one-part storySplits that let Stage 2 be skipped.
   *
   * `destructive` separates the two callers:
   * - true  — a live conversion just finished, so splits left over from a
   *           *previous* conversion are cleared for novel uploads.
   * - false — reconcile on load (see the effect below). Never deletes: the user
   *           may have run Stage 2 for real since, and wiping that would lose
   *           work. Writes only what is missing or stale.
   *
   * `destructive` on its own is not licence to delete. This runs on every
   * completion, not only on a re-conversion, so it must also see that the text
   * actually moved — otherwise it destroys splits the user made after the last
   * conversion.
   */
  const syncConversionOutputs = useCallback(
    async (opts: { destructive: boolean; convertedText?: string }) => {
      if (!currentProjectId) return;

      const convertedText =
        opts.convertedText || state.convertedText || joinConvertedText(state.chunks);
      if (!convertedText) return;

      const effectiveUploadType = uploadType || 'novel';

      // Single Chapter (#1035, D9): one part per chapter from the per-chapter objects the batch
      // wrote, in the stored row order. Skipped while the files changed since the analysis, so
      // parts are never taken from a list that no longer matches. Old chapter projects have no
      // convertedChapters and fall through to the single-part path below.
      if (effectiveUploadType === 'chapter') {
        try {
          const idDoc = await getIdConverter(currentProjectId);
          if (idDoc?.convertedChapters?.length && idDoc.chapters?.length) {
            const analysis = chapterAnalysisState({
              mode: 'chapter',
              hasResult: true,
              currentIds: idDoc.chapters.map((c) => c.id),
              doc: idDoc,
            });
            if (analysis !== 'stale') {
              await syncChapterOutputs(currentProjectId, idDoc, chapterSyncDeps);
            }
            return;
          }
        } catch (err) {
          console.error("[IdConverter] Failed to sync chapter outputs:", err);
          return;
        }
      }

      try {
        const chapter = await getChapter(currentProjectId);
        const chapterStale =
          !chapter ||
          chapter.content !== convertedText ||
          (chapter.uploadType || 'novel') !== effectiveUploadType;

        if (chapterStale) {
          await saveChapter(currentProjectId, {
            content: convertedText,
            filename: state.fileName,
            uploadType: effectiveUploadType,
          });
        }

        // Existing splits were cut from the previous chapter content, so
        // `chapterStale` — already computed above — is exactly the signal for
        // whether they still describe the current text.
        const splitsStale = opts.destructive && chapterStale;
        const existingSplits = await getStorySplits(currentProjectId);
        const hasSplits = (existingSplits?.parts?.length ?? 0) > 0;

        if (effectiveUploadType === 'chapter') {
          // Auto-create single-part storySplits so Stage 2 can be skipped. Writing
          // unconditionally would flatten real multi-part splits down to one part.
          if (!hasSplits || splitsStale) {
            await saveStorySplits(currentProjectId, {
              guidelines: '',
              parts: [{ text: convertedText, cliffhangers: [] }],
            });
          }
        } else if (splitsStale) {
          // Clear splits left over from a previous conversion (novel type)
          await deleteStorySplits(currentProjectId);
        }
      } catch (err) {
        console.error("[IdConverter] Failed to sync conversion outputs:", err);
        // Non-fatal error - continue anyway
      }
    },
    [currentProjectId, state.chunks, state.convertedText, state.fileName, uploadType]
  );

  // Mark processing as complete
  const handleComplete = useCallback(async () => {
    if (!currentProjectId) return;

    // Fetch the converted text the worker stored in S3 (#895). The worker writes
    // convertedTextUrl before marking the job done; retry briefly for safety.
    let convertedText = "";
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        const doc = await getIdConverter(currentProjectId);
        if (doc && (doc.convertedTextUrl || (doc.chunks?.length ?? 0) > 0)) {
          convertedText = await loadConvertedText(doc);
          break;
        }
      } catch (err) {
        console.error("[IdConverter] handleComplete - failed to load converted text:", err);
      }
      await new Promise((resolve) => setTimeout(resolve, 750));
    }

    setState((prev) => ({ ...prev, currentStep: "completed", convertedText }));
    await updateIdConverter(currentProjectId, { currentStep: "completed" });

    await syncConversionOutputs({ destructive: true, convertedText });
  }, [currentProjectId, syncConversionOutputs]);

  /**
   * Reconcile on load. The worker sets `currentStep: "completed"` itself, so a
   * conversion that finishes while the user is on another stage never runs
   * handleComplete — leaving the chapter doc (and, for chapter uploads, the
   * one-part splits) missing, which starves every stage that reads getChapter().
   * Runs once per project; a no-op read when the artifacts are already correct.
   */
  /**
   * #991: an RC3 project never opens A's quick-start, so the story the homepage staged for it
   * is taken here instead, once, and only on a fresh project (nothing uploaded yet). It goes
   * through the normal upload path as a .txt file.
   */
  const stagedTextProjectRef = useRef<string | null>(null);
  useEffect(() => {
    if (isInitialLoading || !currentProjectId) return;
    if (!isRc3ProjectType(currentProject?.projectType)) return;
    if (stagedTextProjectRef.current === currentProjectId) return;
    stagedTextProjectRef.current = currentProjectId;
    if (state.currentStep !== "upload" || state.fileName) return;
    const staged = takeStagedQuickstartText(currentProjectId);
    if (!staged) return;
    const name = staged.fileName.endsWith(".txt") ? staged.fileName : `${staged.fileName}.txt`;
    const stagedFile = new File([staged.text], name, { type: "text/plain" });
    // Single Chapter (#1035, D14): the staged text becomes row 1 and 작품분석 runs at once.
    if (uploadType === 'chapter') {
      void (async () => {
        try {
          const chapter = await uploadChapterFile(stagedFile);
          await analyzeChapterRows(addFiles(rowsRef.current, [chapter], nanoid));
        } catch (err) {
          setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
        }
      })();
      return;
    }
    void processFile(stagedFile);
  }, [isInitialLoading, currentProjectId, currentProject?.projectType, state.currentStep, state.fileName, processFile, uploadType, uploadChapterFile, analyzeChapterRows, t]);

  const reconciledProjectRef = useRef<string | null>(null);
  useEffect(() => {
    if (isInitialLoading || !currentProjectId) return;
    if (state.currentStep !== "completed") return;
    if (state.chunks.length === 0 && !state.convertedText) return;
    if (reconciledProjectRef.current === currentProjectId) return;

    reconciledProjectRef.current = currentProjectId;
    syncConversionOutputs({ destructive: false });
  }, [isInitialLoading, currentProjectId, state.currentStep, state.chunks.length, state.convertedText, syncConversionOutputs]);

  /**
   * Recover a batch job that died while the user was elsewhere. The subscription
   * only reports on jobs that are still alive, so a worker restart / DLQ / cancel
   * leaves the step at "processing" with nothing left to deliver an update — the
   * spinner runs forever and the stage gate never releases. Check the job once on
   * load and decide: finish it, silently resubmit, or hand the user the retry
   * button that already exists.
   */
  const [batchRecovery, setBatchRecovery] = useState<BatchRecovery | null>(null);
  const batchReconciledRef = useRef<string | null>(null);

  useEffect(() => {
    if (isInitialLoading || !currentProjectId) return;
    if (state.currentStep !== "processing" && state.currentStep !== "analysis") return;
    if (!state.batchJobId) return;

    const reconcileKey = `${currentProjectId}:${state.batchJobId}`;
    if (batchReconciledRef.current === reconcileKey) return;
    batchReconciledRef.current = reconcileKey;

    const jobId = state.batchJobId;
    const attempts = state.batchRetryCount ?? 0;

    const recoverDeadJob = async (error?: JobErrorDetail) => {
      if (attempts >= MAX_BATCH_AUTO_RETRIES) {
        setBatchRecovery({ autoRestart: false, error });
        return;
      }
      const nextCount = attempts + 1;
      await updateIdConverter(currentProjectId, { batchRetryCount: nextCount });
      setState((prev) => ({ ...prev, batchRetryCount: nextCount }));
      setBatchRecovery({ autoRestart: true });
    };

    (async () => {
      try {
        const jobStatus = await getJobStatus(jobId);

        if (jobStatus.status === "completed") {
          // Chunks were written to Firestore as they finished, so the loaded
          // state is already final — just run the completion side effects.
          await handleComplete();
        } else if (jobStatus.status === "failed" || jobStatus.status === "cancelled") {
          await recoverDeadJob({
            message: jobStatus.error?.message,
            code: jobStatus.error?.code ?? jobStatus.status,
          });
        } else if (jobStatus.status === "pending" && isJobStale(jobStatus)) {
          // Never picked up by a worker: the enqueue failed after the job doc
          // was written, so waiting on the subscription would hang forever.
          await recoverDeadJob({ code: "never_queued" });
        }
        // otherwise still alive — the subscription takes it from here
      } catch (err) {
        // Job doc unreachable (cleaned up, expired) — treat as dead
        console.warn("[IdConverter] Batch job status check failed:", err);
        await recoverDeadJob({ code: "status_unavailable" });
      }
    })();
  }, [
    isInitialLoading,
    currentProjectId,
    state.currentStep,
    state.batchJobId,
    state.batchRetryCount,
    getJobStatus,
    handleComplete,
  ]);

  // Block stage advance until the conversion has produced its downstream
  // artifacts. Leaving early lands on a stage with no chapter/splits to read.
  useEffect(() => {
    if (isInitialLoading) {
      setNextStageBlockedReason(null);
      return;
    }

    // #699: Stage 2 is gone from the stepper, so "Next" out of here now lands on
    // StoryAdaptation, which reads split parts. For novel uploads those parts
    // only exist once 스토리 각색 생성 has run, so an unsplit (or mid-split)
    // project has to stay blocked. Chapter uploads keep the old rule: their
    // single-part splits are written by syncConversionOutputs, not by a job.
    const splitPending =
      uploadType !== 'chapter' &&
      state.currentStep === "completed" &&
      (storySplitter.isLoading || !storySplitter.result?.parts?.length);

    // Single Chapter (#1035, D7, D12): files changed since 작품분석 ran, or it ran in the other
    // mode. The result no longer describes what is on screen, so Next stays blocked until it
    // is analyzed again. A pure reorder is not stale: the parts are rewritten without a job.
    const analysisStale = chapterStale;

    const blocked =
      isLoading ||
      splitPending ||
      analysisStale ||
      (state.currentStep !== "upload" && state.currentStep !== "completed") ||
      (state.currentStep === "completed" && !videoConfigComplete);

    setNextStageBlockedReason(
      blocked
        ? (state.currentStep === "completed" && !videoConfigComplete
            ? t("id_converter_video_config_required")
            : t("id_converter_next_blocked"))
        : null
    );
  }, [
    isInitialLoading,
    isLoading,
    state.currentStep,
    chapterStale,
    state.fileName,
    uploadType,
    storySplitter.isLoading,
    storySplitter.result,
    videoConfigComplete,
    setNextStageBlockedReason,
    t,
  ]);

  // Guide the user to the required fields instead of leaving them to guess why
  // Next is disabled — auto-expand the panel once there's something to configure.
  const autoOpenedConfigRef = useRef(false);
  useEffect(() => {
    if (autoOpenedConfigRef.current) return;
    if (state.currentStep !== "completed") return;
    autoOpenedConfigRef.current = true;
    if (!videoConfigComplete) setIsVideoConfigOpen(true);
  }, [state.currentStep, videoConfigComplete]);

  // Release the gate on unmount so it can't outlive this stage
  useEffect(() => {
    return () => setNextStageBlockedReason(null);
  }, [setNextStageBlockedReason]);

  // Save batch job ID to Firestore for resume after page refresh
  const handleBatchJobStarted = useCallback(
    async (jobId: string) => {
      if (!currentProjectId) return;

      // A new conversion is starting: drop the previous result so the old
      // converted text is never served for the new run (#895).
      setState((prev) => ({ ...prev, batchJobId: jobId, convertedText: "", convertedChapters: undefined }));
      await updateIdConverter(currentProjectId, {
        batchJobId: jobId,
        convertedTextUrl: null,
        convertedTextKey: null,
        convertedChapters: null,
      });
    },
    [currentProjectId]
  );

  // Save project as JSON
  const saveProject = useCallback(() => {
    const element = document.createElement("a");
    const file = new Blob([JSON.stringify(state, null, 2)], {
      type: "application/json",
    });
    element.href = URL.createObjectURL(file);
    element.download = `${state.fileName.replace(".txt", "")}_project.json`;
    document.body.appendChild(element);
    element.click();
    document.body.removeChild(element);
  }, [state]);

  // Upload type change handler - save to Firestore
  const handleUploadTypeChange = useCallback(async (type: 'novel' | 'chapter') => {
    setUploadType(type);

    // Save to Firestore if we have a file loaded
    if (currentProjectId && state.fileName) {
      try {
        await updateIdConverter(currentProjectId, { uploadType: type });
        setState(prev => ({ ...prev, uploadType: type }));
      } catch (err) {
        console.error("Error saving uploadType to Firestore:", err);
      }
    }
  }, [currentProjectId, state.fileName, setUploadType]);

  // Reset handler
  const handleReset = useCallback(async () => {
    if (!confirm(t("id_converter_reset_confirm"))) return;

    // Stop the worker before deleting the doc: its chunk writes are merge-writes
    // and would recreate what deleteIdConverter removes.
    await cancelInFlightJobs();

    // Reset all states
    setState(INITIAL_STATE);
    {
      const empty = [{ rowId: nanoid(), file: null }];
      committedRowsRef.current = empty;
      setRows(empty);
    }
    setSelectedFile("");
    setError(null);
    setErrorDetail(null);
    setIsLoading(false);
    setLoadingStatus("");
    glossaryJobIdRef.current = null;
    setGlossaryJobId(null);

    if (currentProjectId) {
      await deleteIdConverter(currentProjectId);
    }
  }, [currentProjectId, cancelInFlightJobs, t]);

  // Show loading state while fetching initial data
  if (isInitialLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="animate-spin rounded-full h-8 w-8 border-t-2 border-b-2 border-brand-strong"></div>
      </div>
    );
  }

  // Check if we have content loaded
  // Content is considered loaded if:
  // 1. We're past the upload step AND have text in memory, OR
  // 2. We're past the upload step AND have a text file URL (text may still be loading from S3)
  const hasContent =
    state.currentStep !== "upload" &&
    (state.originalFullText || state.fileUri || (uploadType === 'chapter' && !!state.chapters?.length));

  const fieldTone = (touched: boolean) =>
    touched ? "border-line-strong" : "border-status-draft/60 ring-1 ring-status-draft/20";
  const typeTile = (selected: boolean) =>
    cn(
      "h-auto w-full justify-start gap-3 rounded-2xl border px-4 py-3 text-left transition-[background-color,border-color,box-shadow] duration-200",
      selected
        ? "border-brand-strong/60 bg-[linear-gradient(135deg,rgb(var(--m-brand)/0.22),rgb(var(--m-brand-deep)/0.08))] text-ink shadow-[0_12px_30px_-18px_rgb(var(--m-brand)/0.95)] hover:bg-brand/20"
        : "border-line-strong bg-white/[0.02] text-ink-muted hover:border-white/20 hover:bg-white/[0.05]"
    );

  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar
        actions={
          state.currentStep === "completed" && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-status-completed/30 bg-status-completed/10 px-3 py-1.5 text-xs font-semibold text-status-completed">
              <CheckCircle2 className="size-3.5" />
              {t("id_converter_ready")}
            </span>
          )
        }
      >
        <WorkspaceTitle icon={BookOpen} title={t("id_converter_title")} />
      </WorkspaceToolbar>

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 xl:grid-cols-[24rem_minmax(0,1fr)]">
        {/* The original story */}
        <div className="min-w-0 space-y-5">
          <section className="space-y-3 rounded-3xl border border-line bg-surface-raised/40 p-5 shadow-card">
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("upload_type_label")}</div>
            <div className="grid gap-2">
              <Button variant="outline" onClick={() => handleUploadTypeChange('novel')} className={typeTile(uploadType === 'novel')}>
                <span className={cn("flex size-10 shrink-0 items-center justify-center rounded-xl", uploadType === 'novel' ? "bg-brand-gradient text-white" : "bg-white/[0.06]")}>
                  <BookOpen className="w-5 h-5" />
                </span>
                <div className="min-w-0 whitespace-normal">
                  <div className="font-semibold">{t("upload_type_novel")}</div>
                  <div className="text-xs font-normal opacity-70">{t("upload_type_novel_desc")}</div>
                </div>
              </Button>
              <Button variant="outline" onClick={() => handleUploadTypeChange('chapter')} className={typeTile(uploadType === 'chapter')}>
                <span className={cn("flex size-10 shrink-0 items-center justify-center rounded-xl", uploadType === 'chapter' ? "bg-brand-gradient text-white" : "bg-white/[0.06]")}>
                  <FileText className="w-5 h-5" />
                </span>
                <div className="min-w-0 whitespace-normal">
                  <div className="font-semibold">{t("upload_type_chapter")}</div>
                  <div className="text-xs font-normal opacity-70">{t("upload_type_chapter_desc")}</div>
                </div>
              </Button>
            </div>
          </section>

          {uploadType === 'chapter' && (
            <>
              <ChapterList
                rows={rows}
                uploadingRowIds={uploadingRowIds}
                jobRunning={isLoading}
                stale={chapterStale}
                onReorder={handleChapterReorder}
                onReorderCommit={handleChapterReorderCommit}
                onAddRow={handleChapterAddRow}
                onRemoveRow={handleChapterRemoveRow}
                onPickFile={handleChapterPickFile}
                onDropFiles={handleChapterDropFiles}
                onAnalyze={handleChapterAnalyze}
              />
              {isLoading && (
                <div className="flex items-center justify-center gap-2 py-2">
                  <Loader2 className="w-5 h-5 text-brand-strong animate-spin" />
                  <p className="text-sm text-brand-strong animate-pulse">{loadingStatus}</p>
                </div>
              )}
            </>
          )}

          {/* Drag and Drop Zone */}
          {uploadType !== 'chapter' && (
          <div
            onDragEnter={handleDrag}
            onDragLeave={handleDrag}
            onDragOver={handleDrag}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            className={cn(
              "group cursor-pointer rounded-3xl border-2 border-dashed px-6 py-10 text-center transition-all duration-200",
              dragActive
                ? "border-brand-strong bg-brand/10 shadow-[0_0_0_4px_rgb(var(--m-brand)/0.12)]"
                : "border-line-strong bg-white/[0.015] hover:border-brand-strong/60 hover:bg-brand/[0.05]"
            )}
          >
            {isLoading ? (
              <div className="flex flex-col items-center justify-center space-y-4 py-4">
                <Loader2 className="w-10 h-10 animate-spin text-brand-strong" />
                <p className="animate-pulse text-brand-strong">{loadingStatus}</p>
              </div>
            ) : (
              <>
                <span
                  className={cn(
                    "mx-auto mb-4 flex size-14 items-center justify-center rounded-2xl transition-colors",
                    dragActive ? "bg-brand-gradient text-white" : "bg-brand/15 text-brand-strong group-hover:bg-brand/25"
                  )}
                >
                  <Upload className="w-6 h-6" />
                </span>
                <p className={cn("mb-2 text-sm font-semibold transition-colors", dragActive ? "text-brand-strong" : "text-ink")}>
                  {t("id_converter_dropzone_text")}
                </p>
                <p className="text-xs text-ink-subtle">{t("id_converter_dropzone_hint")}</p>
                {state.fileName && (
                  <p className="mx-auto mt-4 inline-flex max-w-full items-center gap-2 truncate rounded-full border border-brand-strong/30 bg-brand/10 px-3 py-1.5 text-xs font-medium text-brand-strong">
                    <FileText className="size-3.5 shrink-0" />
                    {t("id_converter_current_file")}: {state.fileName}
                  </p>
                )}
              </>
            )}
            <input
              ref={fileInputRef}
              type="file"
              accept=".txt,.json,text/plain"
              onChange={handleFileInputChange}
              className="hidden"
            />
          </div>
          )}

          {/* Error Display */}
          {error && (
            <div className="space-y-2 rounded-2xl border border-status-failed/30 bg-status-failed/10 p-4">
              <p className="text-sm text-status-failed">{error}</p>
              <JobErrorDetails error={errorDetail} />
            </div>
          )}
        </div>

        {/* What happens to it: video settings, the split into parts, the conversion */}
        <div className="min-w-0 space-y-5">
          {/* Behind-the-scenes conversion (#593): only a progress view while it runs. */}
          {hasContent && currentProjectId && (state.currentStep === "analysis" || state.currentStep === "processing") && (
            <ProcessingView
              key={`${currentProjectId}-${state.fileName}-${state.analyzedChapterIds?.join(",") ?? ""}`}
              projectId={currentProjectId}
              fileName={state.fileName}
              originalText={state.originalFullText}
              glossary={state.glossary}
              initialChunks={state.chunks}
              existingBatchJobId={state.batchJobId}
              recovery={batchRecovery}
              onBatchJobStarted={handleBatchJobStarted}
              onComplete={handleComplete}
              apiKey={customApiKey}
              chapterSources={
                uploadType === 'chapter' && state.chapters?.length
                  ? state.chapters.map(({ id, key }) => ({ id, key }))
                  : undefined
              }
            />
          )}

          {/* Video Configuration (영상 구성) — collapsible, #593 */}
          <section className="overflow-hidden rounded-3xl border border-line bg-surface-raised/40 shadow-card">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setIsVideoConfigOpen((prev) => !prev)}
              className="h-auto w-full justify-between rounded-none px-5 py-4 hover:bg-white/[0.03]"
            >
              <span className="flex items-center gap-2 text-small font-semibold text-ink">
                <Settings2 className="size-4 text-brand-strong" />
                {t("id_converter_video_config")}
                {state.currentStep === "completed" && (
                  videoConfigComplete ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-status-completed/10 px-2 py-0.5 text-[11px] font-semibold text-status-completed">
                      <CheckCircle2 className="w-3 h-3" />
                      {t("id_converter_video_config_selected")}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-status-draft/15 px-2 py-0.5 text-[11px] font-semibold text-status-draft">
                      {t("id_converter_video_config_required_short")}
                    </span>
                  )
                )}
              </span>
              <ChevronDown className={cn("w-4 h-4 text-ink-subtle transition-transform", isVideoConfigOpen && "rotate-180")} />
            </Button>

            {isVideoConfigOpen && (
              <div className="space-y-5 border-t border-line p-5">
                <div className="flex flex-wrap items-start gap-4">
                  <div>
                    <label className="mb-1.5 block text-[12px] font-medium uppercase tracking-[0.08em] text-ink-subtle">
                      {t("id_converter_target_duration")}
                      {!durationTouched && <span className="ml-0.5 text-status-draft">*</span>}
                    </label>
                    <select
                      value={targetDuration}
                      onChange={(e) => { setTargetDuration(e.target.value); setDurationTouched(true); }}
                      className={cn(fieldClass, "h-10 min-w-[8rem]", fieldTone(durationTouched))}
                    >
                      {!targetDuration && (
                        <option value="" disabled>{t("id_converter_select_placeholder")}</option>
                      )}
                      {durationOptions.map((opt) => (
                        <option key={opt} value={opt}>{opt}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="mb-1.5 block text-[12px] font-medium uppercase tracking-[0.08em] text-ink-subtle">
                      {t("id_converter_genre")}
                      {!genreTouched && <span className="ml-0.5 text-status-draft">*</span>}
                    </label>
                    <select
                      value={genreHint}
                      onChange={(e) => { setGenreHint(e.target.value); setGenreTouched(true); }}
                      disabled={genreLocked}
                      className={cn(fieldClass, "h-10 min-w-[10rem]", fieldTone(genreTouched))}
                    >
                      {!genreTouched && (
                        <option value="" disabled>{t("id_converter_select_placeholder")}</option>
                      )}
                      {WORK_GENRES.map((opt) => (
                        <option key={opt.id} value={opt.id}>{t(opt.labelKey)}</option>
                      ))}
                    </select>
                    {genreLocked && (
                      <p className="mt-1 text-xs text-ink-subtle">{t("genre_locked_hint")}</p>
                    )}
                  </div>

                  {/* 몇 화 -> StorySplitter numParts. Hidden for single-chapter
                      uploads: Stage 2 is skipped there, so the field is inert.
                      Also hidden in episode mode (#679), where the backend
                      decides the count and numParts is ignored. */}
                  {episodeCountRequired && (
                    <div>
                      <label className="mb-1.5 block text-[12px] font-medium uppercase tracking-[0.08em] text-ink-subtle">
                        {t("id_converter_episode_count")}
                        {!episodeCountTouched && <span className="ml-0.5 text-status-draft">*</span>}
                      </label>
                      <input
                        type="number"
                        min={EPISODE_COUNT_MIN}
                        max={EPISODE_COUNT_MAX}
                        value={episodeCount}
                        onChange={(e) => {
                          setEpisodeCount(
                            Math.max(
                              EPISODE_COUNT_MIN,
                              Math.min(EPISODE_COUNT_MAX, parseInt(e.target.value) || EPISODE_COUNT_DEFAULT)
                            )
                          );
                          setEpisodeCountTouched(true);
                        }}
                        className={cn(fieldClass, "h-10 w-24 tabular-nums", fieldTone(episodeCountTouched))}
                      />
                    </div>
                  )}

                  {/* Episode mode only: the project's series keeps episode
                      numbering running across jobs. Read-only here (#986). */}
                  {uploadType !== 'chapter' && episodeModeEnabled && <ProjectSeriesNote />}
                </div>

                <div>
                  <label className="mb-1.5 block text-[12px] font-medium uppercase tracking-[0.08em] text-ink-subtle">
                    {t("id_converter_custom_instruction")}
                  </label>
                  <textarea
                    rows={2}
                    value={customInstruction}
                    onChange={(e) => setCustomInstruction(e.target.value)}
                    className={cn(fieldClass, "block resize-none py-2.5 leading-relaxed scrollbar-hide")}
                  />
                </div>

                {storySplitter.error && (
                  <p className="text-xs text-status-failed">{storySplitter.error}</p>
                )}

                <div className="flex flex-wrap items-center justify-end gap-3">
                  {!videoConfigComplete && !storySplitter.isLoading && (
                    <span className="text-xs text-status-draft">{t("id_converter_video_config_required")}</span>
                  )}
                  {videoConfigComplete && !canGenerateStoryAdaptation && !storySplitter.isLoading && (
                    <span className="text-xs text-ink-subtle">{t("id_converter_next_blocked")}</span>
                  )}
                  {settingsSaved && (
                    <span className="text-xs text-status-completed">{t("id_converter_settings_saved")}</span>
                  )}
                  <Button
                    type="button"
                    onClick={handleGenerateStoryAdaptation}
                    disabled={!canGenerateStoryAdaptation || !videoConfigComplete}
                    variant={splitParts.length > 0 ? "outline" : "default"}
                    className="gap-2"
                  >
                    {storySplitter.isLoading && <Loader2 className="w-4 h-4 animate-spin" />}
                    {storySplitter.isLoading
                      ? t("id_converter_splitting")
                      : splitParts.length > 0
                        ? t("id_converter_regenerate_split")
                        : t("id_converter_generate_story_adaptation")}
                  </Button>
                </div>
              </div>
            )}
          </section>

          {/* Split result review (#699). Deliberately does not auto-advance:
              the episode count and its cliffhangers are the thing the user is
              most likely to want to reroll, and once StoryAdaptation runs on
              them a reroll is far more expensive to undo. */}
          {splitParts.length > 0 && (
            <section className="overflow-hidden rounded-3xl border border-line bg-surface-raised/40 shadow-card">
              <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                <span className="flex items-center gap-2 text-small font-semibold text-ink">
                  <Layers className="size-4 text-brand-strong" />
                  {t("id_converter_split_result")}
                  <span className="rounded-full bg-white/[0.06] px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                    {splitParts.length}
                    {t("id_converter_parts_suffix")}
                  </span>
                </span>
                <Button
                  type="button"
                  onClick={goToNextStage}
                  disabled={!videoConfigComplete}
                  title={videoConfigComplete ? undefined : t("id_converter_video_config_required")}
                  className="gap-2"
                >
                  {t("id_converter_continue")}
                </Button>
              </div>

              {/* A quick-glance summary of the split: a long part list reads as a structure at once. */}
              <div className="flex gap-0.5 border-t border-line px-5 py-3">
                {splitParts.map((part, idx) => (
                  <div
                    key={idx}
                    title={part.episodeNumber ? `EP ${part.episodeNumber}` : `${t("id_converter_part")} ${idx + 1}`}
                    className="h-1.5 min-w-[3px] flex-1 rounded-full bg-brand-gradient"
                  />
                ))}
              </div>

              <div className="grid gap-3 border-t border-line p-4 lg:grid-cols-2">
                {splitParts.map((part, idx) => (
                  <div key={idx} className="space-y-2 rounded-2xl border border-line bg-white/[0.02] p-4">
                    <div className="flex items-center justify-between">
                      <span className="rounded-md bg-brand/15 px-2 py-0.5 font-label text-[11px] uppercase tracking-[0.12em] text-brand-strong">
                        {part.episodeNumber
                          ? `EP ${part.episodeNumber}`
                          : `${t("id_converter_part")} ${idx + 1}`}
                      </span>
                      <span className="text-xs text-ink-subtle">
                        {(part.charCount ?? part.text.length).toLocaleString()}{" "}
                        {t("chars")}
                      </span>
                    </div>

                    {/* Episode mode reports one sentence; the classic path returns
                        the full cliffhanger objects. Render whichever exists. */}
                    {part.cliffhangerSentence && (
                      <p className="border-l-2 border-brand-strong/50 pl-3 text-sm italic leading-relaxed text-ink">
                        &ldquo;{part.cliffhangerSentence}&rdquo;
                      </p>
                    )}
                    {!part.cliffhangerSentence &&
                      part.cliffhangers.slice(0, 1).map((cliff, cIdx) => (
                        <p key={cIdx} className="border-l-2 border-brand-strong/50 pl-3 text-sm italic leading-relaxed text-ink">
                          &ldquo;{cliff.sentence}&rdquo;
                        </p>
                      ))}

                    <details className="group">
                      <summary className="cursor-pointer text-xs font-medium text-ink-subtle hover:text-ink">
                        {t("storysplitter_view_text")}
                      </summary>
                      <pre className="mt-2 max-h-64 overflow-y-auto whitespace-pre-wrap break-words font-ui text-xs leading-relaxed text-ink-muted scrollbar-hide">
                        {part.text}
                      </pre>
                    </details>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>

      {/* Divider (kept hidden, as before) */}
      <div className="relative" hidden>
        <div className="absolute inset-0 flex items-center">
          <div className="w-full border-t border-line-strong"></div>
        </div>
        <div className="relative flex justify-center text-sm">
          <span className="px-3 bg-surface-raised text-ink-subtle">{t("upload_or_select_sample")}</span>
        </div>
      </div>

      {/* Thumbnail Grid Selection (kept hidden, as before) */}
      <div hidden>
        <label className="mb-3 block text-sm font-medium text-ink-muted">{t("upload_select_label")}</label>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
          {SAMPLE_FILES.map((file) => (
            <button
              key={file.path}
              onClick={() => handleFileSelect(file)}
              disabled={isLoading}
              className={cn(
                "group relative overflow-hidden rounded-lg border-2 transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-50",
                selectedFile === file.path ? "border-brand-strong ring-2 ring-brand-strong/50" : "border-line hover:border-brand-strong"
              )}
            >
              <div className="relative aspect-[3/4]">
                <Image
                  src={file.thumbnail}
                  alt={file.name}
                  fill
                  className="object-cover"
                  sizes="(max-width: 640px) 50vw, (max-width: 768px) 33vw, (max-width: 1024px) 25vw, 20vw"
                />
                {selectedFile === file.path && (
                  <div className="absolute inset-0 flex items-center justify-center bg-brand/20">
                    <div className="rounded-full bg-brand p-2">
                      <CheckCircle2 className="size-6 text-white" />
                    </div>
                  </div>
                )}
              </div>
              <div className="bg-surface-raised p-2">
                <p className="truncate text-center text-xs font-medium text-ink">{file.name}</p>
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Floating actions: save and start over. They sit above the Prev/Next stage footer. */}
      {hasContent && currentProjectId && (
        <div className="fixed bottom-24 right-6 z-50 flex gap-2">
          <Button
            size="icon"
            onClick={saveProject}
            className="size-12 rounded-full border border-line-strong bg-surface-overlay/90 text-brand-strong shadow-overlay backdrop-blur-xl hover:bg-surface-overlay"
            title={t("id_converter_save_project")}
            aria-label={t("id_converter_save_project")}
          >
            <Save size={22} />
          </Button>
          <Button
            size="icon"
            onClick={handleReset}
            className="size-12 rounded-full border border-line-strong bg-surface-overlay/90 text-ink-muted shadow-overlay backdrop-blur-xl hover:bg-status-failed/20 hover:text-status-failed"
            title={t("id_converter_reset")}
            aria-label={t("id_converter_reset")}
          >
            <FileUp size={22} />
          </Button>
        </div>
      )}

      <ConfirmDeleteDialog
        open={!!glossaryWarning}
        title={t("id_converter_glossary_dropped_title")}
        message={
          glossaryWarning
            ? interpolate(t("id_converter_glossary_dropped_body"), {
                rooms: glossaryWarning.roomNames.join("\n"),
              })
            : undefined
        }
        confirmLabel={t("id_converter_glossary_revert_confirm")}
        onConfirm={() => glossaryWarning?.onRevert()}
        onCancel={() => glossaryWarning?.onKeepNew()}
      />
    </div>
  );
}
