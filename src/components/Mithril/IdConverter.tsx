"use client";

import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import Image from "next/image";
import { nanoid } from "nanoid";
import { Upload, Loader2, Download, RotateCcw, BookOpen, FileText, Check, CheckCircle2, Settings2, Replace, ArrowRight, Sparkles, Type, FileUp } from "lucide-react";
import { Button, ConfirmDialog, Field, NumberStepper, SegmentedControl, Select, Spinner, Textarea, cn } from "@/ui";
import { Panel, SegmentTabs, StatusPill, WorkspaceTitle, WorkspaceToolbar } from "@/features/studio/Workspace";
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
  deleteChapter,
  getChapter,
  saveChapter,
  getStorySplits,
  saveStorySplits,
  getBackgrounds,
  getPendingStory,
  savePendingStory,
  deletePendingStory,
  type PendingStoryDocument,
} from "./services/firestore";
import type {
  ChapterFile,
  ConvertedChapter,
  IdConverterEntity,
  IdConverterChunk,
  IdConverterStep,
  PipelineSettings,
  UpdateIdConverterInput,
  UploadType,
} from "./services/firestore/types";
import { ProcessingView, type BatchRecovery } from "./IdConverter/ProcessingView";
import { JobErrorDetails, type JobErrorDetail } from "./IdConverter/JobErrorDetails";
import { useIdConverterOrchestrator, IdConverterJobUpdate } from "./IdConverter/hooks/useIdConverterOrchestrator";
import { joinConvertedText, loadConvertedText } from "./IdConverter/idConverterChunks";
import { fetchNoStore } from "./IdConverter/fetchNoStore";
import { syncConversionOutputs as writeConversionOutputs } from "./storySetup/conversionOutputs";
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
import { isRc3ProjectType } from "./config/projectTypes";
import { takeStagedQuickstartText } from "@/lib/rc3/stagedText";
import { sha256Hex } from "@/lib/digest";
import { STORY_SETUP_BLOCK_KEYS } from "./storySetup/gate";
import { StoryReader, type ReaderPart } from "./IdConverter/StoryReader";
import { StoryAnalysis } from "./IdConverter/StoryAnalysis";
import {
  PendingStoryNotice,
  PlacesRemovedDialog,
  ResetSetupDialog,
  SaveStatus,
  SaveUndoneStatus,
  type ResetChoice,
} from "./IdConverter/StorySetupParts";
import { useAutosave } from "./IdConverter/useAutosave";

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
  fetchImpl?: typeof fetch,
): Promise<string> => {
  try {
    return await loadConvertedText(doc, fetchImpl);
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

// Extra requests read best short; past this the field turns amber (nothing is cut).
const EXTRA_REQUESTS_SOFT_LIMIT = 500;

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

function IdConverterStage() {
  const { t } = useLanguage();
  const { currentProjectId, currentProject } = useProject();
  const {
    customApiKey,
    uploadType,
    setUploadType,
    pipelineSettings,
    pipelineSettingsLoaded,
    setPipelineSettings,
    startStorySplit,
    clearStorySplit,
    cancelStorySplit,
    refreshStorySplit,
    storySplitter,
    storyAdaptation,
    goToNextStage,
    storySetupBlock,
    setStorySetupSaveState,
  } = useMithril();
  // RC3-only behaviour below (audits D, F1, F8, F10) reads this through a ref, so no load or save callback is
  // rebuilt when the project type arrives. The old workflow keeps its behaviour.
  const isRc3 = isRc3ProjectType(currentProject?.projectType);
  const isRc3Ref = useRef(isRc3);
  isRc3Ref.current = isRc3;
  /** Audit D: a stored story text (through the proxy); read as stored now for RC3. */
  const readStoredText = useCallback(
    (proxyUrl: string) => (isRc3Ref.current ? fetchNoStore(proxyUrl) : fetch(proxyUrl)),
    []
  );
  /** Audit D: the reader for the prepared text; undefined keeps loadConvertedText's own (the old workflow). */
  const preparedTextFetch = useCallback(() => (isRc3Ref.current ? fetchNoStore : undefined), []);

  // Audit P1.7 (UX-01, SCR-001): processFile is a callback built once per project; read the upload
  // type through a ref, or the file is saved with the type it had when the callback was built.
  const uploadTypeRef = useRef(uploadType);
  uploadTypeRef.current = uploadType;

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

  // Video settings (#593): video length, genre, episodes, extra requests. Saved to
  // settings/pipeline a moment after each change (useAutosave) and restored on every mount, so
  // leaving the stage, coming back or reloading never loses or hides them. They used to be saved
  // only by the split button, and the panel came back folded.
  const durationOptions = ["30s", "60s", "90s", "180s"];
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
  // Required-field gate (target duration / genre / episode count): "touched" is
  // tracked separately from value because episode count always has a numeric
  // default, so value-emptiness can't signal "unselected" the way it does for
  // duration/genre.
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

  // Restore the saved settings once they are loaded, once per mount. Waiting for the loaded flag,
  // not for a non-empty object: a partial doc (only a migrated genre, say) used to consume the
  // prefill before the rest was applied.
  const [settingsRestored, setSettingsRestored] = useState(false);
  useEffect(() => {
    if (settingsRestored || !pipelineSettingsLoaded) return;
    if (pipelineSettings.targetDuration) { setTargetDuration(pipelineSettings.targetDuration); setDurationTouched(true); }
    // Old spellings ("Sci-Fi") map onto the current ids; "Fantasy" — now split in
    // two — and unknown values leave the field unpicked so the user chooses again.
    const savedGenre = toWorkGenreId(pipelineSettings.genreHint);
    if (savedGenre) { setGenreHint(savedGenre); setGenreTouched(true); }
    if (pipelineSettings.episodeCount) { setEpisodeCount(pipelineSettings.episodeCount); setEpisodeCountTouched(true); }
    if (pipelineSettings.customInstruction) setCustomInstruction(pipelineSettings.customInstruction);
    setSettingsRestored(true);
  }, [settingsRestored, pipelineSettingsLoaded, pipelineSettings]);

  // What is written: only fields the user has chosen, so an untouched default never overwrites a
  // value. Single-chapter uploads never split, so their episode count is not stored.
  const settingsPatch = useMemo(
    () => ({
      ...(durationTouched && targetDuration ? { targetDuration } : {}),
      ...(genreTouched && genreHint ? { genreHint } : {}),
      ...(uploadType !== 'chapter' && episodeCountTouched ? { episodeCount } : {}),
      customInstruction,
    }),
    [durationTouched, targetDuration, genreTouched, genreHint, uploadType, episodeCountTouched, episodeCount, customInstruction]
  );
  // Audit F8 (RC3): a change whose save failed is undone (the fields go back to the saved values, which are all
  // the project state holds for RC3) and kept here until the producer tries again or keeps the saved value. The
  // gate keeps Next disabled meanwhile, and while a change is waiting to be saved. The old workflow keeps its
  // "Couldn't save, Try again" status with the typed value on screen.
  const [failedSettings, setFailedSettings] = useState<PipelineSettings | null>(null);
  const pipelineSettingsRef = useRef(pipelineSettings);
  pipelineSettingsRef.current = pipelineSettings;
  const showSettings = useCallback((settings: PipelineSettings, { clearMissing }: { clearMissing: boolean }) => {
    if (settings.targetDuration || clearMissing) {
      setTargetDuration(settings.targetDuration ?? "");
      setDurationTouched(!!settings.targetDuration);
    }
    const genre = toWorkGenreId(settings.genreHint);
    if (genre || clearMissing) {
      setGenreHint(genre ?? "");
      setGenreTouched(!!genre);
    }
    if (settings.episodeCount || clearMissing) {
      setEpisodeCount(settings.episodeCount ?? EPISODE_COUNT_DEFAULT);
      setEpisodeCountTouched(!!settings.episodeCount);
    }
    if (settings.customInstruction !== undefined || clearMissing) setCustomInstruction(settings.customInstruction ?? "");
  }, []);
  const undoFailedSave = useCallback(
    (failed: PipelineSettings) => {
      setFailedSettings(failed);
      showSettings(pipelineSettingsRef.current, { clearMissing: true });
    },
    [showSettings]
  );
  const settingsAutosave = useAutosave(settingsPatch, (patch) => setPipelineSettings(patch), {
    enabled: settingsRestored && !!currentProjectId,
    onError: isRc3 ? undoFailedSave : undefined,
  });
  const { clearError: clearSettingsError } = settingsAutosave;
  const tryFailedSaveAgain = useCallback(() => {
    if (failedSettings) showSettings(failedSettings, { clearMissing: false });
    setFailedSettings(null);
    clearSettingsError();
  }, [failedSettings, showSettings, clearSettingsError]);
  const keepSavedSettings = useCallback(() => {
    setFailedSettings(null);
    clearSettingsError();
  }, [clearSettingsError]);
  const settingsSaveState: "idle" | "saving" | "failed" = failedSettings
    ? "failed"
    : settingsAutosave.state === "saving" || settingsAutosave.pending
      ? "saving"
      : "idle";
  useEffect(() => {
    if (isRc3) setStorySetupSaveState?.(settingsSaveState);
  }, [isRc3, settingsSaveState, setStorySetupSaveState]);
  const setStorySetupSaveStateRef = useRef(setStorySetupSaveState);
  setStorySetupSaveStateRef.current = setStorySetupSaveState;
  useEffect(
    () => () => {
      // Leaving Story setup: nothing here is waiting on the producer any more.
      if (isRc3Ref.current) setStorySetupSaveStateRef.current?.("idle");
    },
    []
  );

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

  // "Create episodes" (novels only). Settings are autosaved; flush a pending save so the split and
  // the saved settings never disagree. Chapter uploads have their single-part split written by
  // syncConversionOutputs and never show this action.
  const handleGenerateStoryAdaptation = useCallback(async () => {
    if (uploadType === 'chapter' || !convertedText || storySplitter.isLoading) return;
    const saved = await settingsAutosave.flush();
    // Audit N5 (RC3): the split is cut with the genre and episode count on screen, so it waits for them to be saved.
    // A failed save is undone on screen (audit F8) and nothing is split: the episodes never disagree with the saved
    // settings the later steps read. The old workflow keeps its typed values and splits with them, as before.
    if (isRc3Ref.current && !saved) return;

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
    settingsAutosave,
    genreHint,
    episodeCount,
    uploadType,
    convertedText,
    episodeModeEnabled,
    currentProject?.seriesId,
    startStorySplit,
    clearStorySplit,
    storySplitter.result,
    storySplitter.isLoading,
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
            const textResponse = await readStoredText(proxyUrl);
            if (textResponse.ok) {
              originalFullText = await textResponse.text();
            }
          } catch (fetchErr) {
            console.error("[IdConverter] reloadData - Error fetching text from S3:", fetchErr);
          }
        }

        const loadedConvertedText = doc.currentStep === "completed" ? await loadConvertedTextSafe(doc, preparedTextFetch()) : "";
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
  }, [currentProjectId, readStoredText, preparedTextFetch]);

  // Ref to track glossary job ID synchronously (avoids race condition with state)
  const glossaryJobIdRef = useRef<string | null>(null);

  // Snapshot of the glossary in Firestore before a rerun overwrites it (#768 / B2-d).
  // Only set when the rerun starts from a non-empty glossary — a first upload has
  // nothing to lose. `sameStory`: the rerun is of the story the glossary was made from (audit F1).
  const prevGlossaryRef = useRef<{ glossary: IdConverterEntity[]; sameStory: boolean } | null>(null);

  const [glossaryWarning, setGlossaryWarning] = useState<{
    roomNames: string[];
    /** Audit F1: false when the old glossary belongs to another story (RC3); then only a notice is shown. */
    canRevert: boolean;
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
    const snapshot = prevGlossaryRef.current;
    const prevGlossary = snapshot?.glossary ?? null;
    prevGlossaryRef.current = null;
    // Audit F1 (RC3): after a new story the old glossary is not offered back. It was made from the old story, so
    // restoring it would pair the new story's text with the old story's glossary (and hide that from the version
    // checks). The warning about the backgrounds stays. The old workflow keeps the revert.
    const canRevert = !isRc3Ref.current || !!snapshot?.sameStory;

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
              canRevert,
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
              const textResponse = await readStoredText(proxyUrl);
              if (textResponse.ok) {
                originalFullText = await textResponse.text();
              } else {
                console.error("[IdConverter] Failed to fetch text from S3:", textResponse.status);
              }
            } catch (fetchErr) {
              console.error("[IdConverter] Error fetching text from S3:", fetchErr);
            }
          }

          const loadedConvertedText = doc.currentStep === "completed" ? await loadConvertedTextSafe(doc, preparedTextFetch()) : "";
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
  }, [currentProjectId, getJobStatus, reloadData, t, readStoredText, preparedTextFetch]);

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

  /** Text in S3, read through the proxy (CORS on Vercel). */
  const fetchStoredText = useCallback(async (url: string): Promise<string> => {
    const response = await readStoredText(`/api/mithril/s3/proxy?url=${encodeURIComponent(url)}`);
    if (!response.ok) throw new Error(`Failed to load the story text (${response.status})`);
    return response.text();
  }, [readStoredText]);

  const storeText = useCallback(
    async (
      text: string,
      textType: "id-converter" | "id-converter-pending" | "id-converter-prepared"
    ): Promise<{ url: string; key: string | null }> => {
      const s3Response = await fetch("/api/mithril/s3/text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ projectId: currentProjectId, text, textType }),
      });
      const s3Data = await s3Response.json();
      if (!s3Response.ok || !s3Data.success) {
        throw new Error(s3Data.error || "Failed to upload text to S3");
      }
      return { url: s3Data.url as string, key: typeof s3Data.key === "string" ? s3Data.key : null };
    },
    [currentProjectId]
  );
  const uploadStoryText = useCallback(
    async (text: string, textType: "id-converter" | "id-converter-pending"): Promise<string> =>
      (await storeText(text, textType)).url,
    [storeText]
  );

  /**
   * Apply a story: from now on it is the source the script and every later step are built from.
   * (This is the old ".txt" branch of processFile.) It stamps the IdConverter doc with the text's
   * digest (`sourceRevision`, the same SHA-256 RC3 runs record) and the revision it replaces, keeps
   * the glossary version counter running instead of restarting it, and clears the old story's split
   * at once, since those episodes were cut from the old text. Nothing made by later steps is
   * deleted: each RC3 script carries the digest of the text it was written from, so it shows as
   * outdated rather than being used for the new story.
   */
  const applyStoryText = useCallback(
    async (text: string, name: string): Promise<boolean> => {
      if (!currentProjectId) {
        setError(t("id_converter_no_project"));
        return false;
      }

      // A conversion still running would keep writing into the doc this upload
      // is about to overwrite — stop it first.
      await cancelInFlightJobs();

      setIsLoading(true);
      setError(null);
      setErrorDetail(null);
      setLoadingStatus(t("id_converter_status_uploading"));
      glossaryJobIdRef.current = null;
      setGlossaryJobId(null);
      setSelectedFile("");

      try {
        // Snapshot the glossary about to be overwritten so the completion handler
        // can diff and warn if this rerun drops a location a background uses.
        const existingDoc = await getIdConverter(currentProjectId);
        const sourceRevision = await sha256Hex(text);
        prevGlossaryRef.current =
          existingDoc?.glossary && existingDoc.glossary.length > 0
            ? {
                glossary: existingDoc.glossary,
                sameStory: !!existingDoc.sourceRevision && existingDoc.sourceRevision === sourceRevision,
              }
            : null;

        // Immediately clear old state (keep text in local state for UI)
        setState({
          fileName: name,
          originalFullText: text,
          glossary: [],
          chunks: [],
          currentStep: "upload",
          uploadType: uploadTypeRef.current,
        });
        await clearStorySplit();
        // Audit F10a (RC3): the chapter text was prepared from the story being replaced. Removing it now means the
        // Script step reads nothing until the new story is prepared, never the old story's text.
        if (isRc3Ref.current) await deleteChapter(currentProjectId);

        // Upload text to S3 first (to avoid Firestore 1MB limit)
        const textFileUrl = await uploadStoryText(text, "id-converter");

        // Save initial state to Firestore (with S3 URL, not the actual text)
        setLoadingStatus(t("id_converter_status_submitting"));
        await saveIdConverter(currentProjectId, {
          fileName: name,
          textFileUrl,
          glossary: [],
          chunks: [],
          currentStep: "upload", // Will be updated to "analysis" when job completes
          uploadType: uploadTypeRef.current,
          sourceRevision,
          previousSourceRevision: existingDoc?.sourceRevision ?? null,
          ...(existingDoc?.glossaryVersion !== undefined ? { glossaryVersion: existingDoc.glossaryVersion } : {}),
        });
        // #1035 D12: saveIdConverter overwrites the doc; the Single Chapter files stay stored.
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
        return true;
      } catch (err) {
        console.error("Error processing file:", err);
        setError(err instanceof Error ? err.message : t("id_converter_process_failed"));
        setIsLoading(false);
        setLoadingStatus("");
        return false;
      }
    },
    [currentProjectId, t, submitGlossaryJob, cancelInFlightJobs, clearStorySplit, uploadStoryText]
  );

  // ── Pending story (a new story chosen but not applied) ────────────────────────────────────────
  // The applied story stays the source of the script and every later step until "Apply changes".
  // The draft is saved (settings/storyDraft + id-converter/pending.txt), so it survives a reload.
  type PendingStory = Omit<PendingStoryDocument, "createdAt">;
  const [pending, setPending] = useState<PendingStory | null>(null);
  const [pendingText, setPendingText] = useState<string | null>(null);
  const [pendingBusy, setPendingBusy] = useState(false);
  const [readerKey, setReaderKey] = useState<"applied" | "pending">("applied");
  const [notice, setNotice] = useState<string | null>(null);
  const [jsonToConfirm, setJsonToConfirm] = useState<File | null>(null);

  const hasAppliedStory = state.currentStep !== "upload" || !!state.fileName || !!state.originalFullText;
  const hasAppliedStoryRef = useRef(hasAppliedStory);
  hasAppliedStoryRef.current = hasAppliedStory;
  const appliedTextRef = useRef(state.originalFullText);
  appliedTextRef.current = state.originalFullText;

  useEffect(() => {
    if (!currentProjectId) return;
    let cancelled = false;
    getPendingStory(currentProjectId)
      .then((doc) => {
        if (cancelled || !doc) return;
        const { createdAt: _createdAt, ...rest } = doc;
        void _createdAt;
        setPending(rest);
      })
      .catch((err) => console.error("[IdConverter] Failed to load the pending story:", err));
    return () => {
      cancelled = true;
    };
  }, [currentProjectId]);

  useEffect(() => {
    if (!pending || pendingText !== null) return;
    let cancelled = false;
    fetchStoredText(pending.textFileUrl)
      .then((text) => {
        if (!cancelled) setPendingText(text);
      })
      .catch((err) => console.error("[IdConverter] Failed to load the pending story text:", err));
    return () => {
      cancelled = true;
    };
  }, [pending, pendingText, fetchStoredText]);

  /** A story from a file or the text box: applied at once on a fresh project, else kept as a draft. */
  const submitStoryText = useCallback(
    async (text: string, name: string, source: "file" | "paste"): Promise<boolean> => {
      if (!currentProjectId) {
        setError(t("id_converter_no_project"));
        return false;
      }
      setNotice(null);
      if (!text.trim()) {
        setError(t("story_setup_empty_text"));
        return false;
      }
      if (!hasAppliedStoryRef.current) return applyStoryText(text, name);

      setPendingBusy(true);
      setError(null);
      setErrorDetail(null);
      try {
        const digest = await sha256Hex(text);
        if (appliedTextRef.current && digest === (await sha256Hex(appliedTextRef.current))) {
          setNotice(t("story_setup_same_story"));
          return false;
        }
        const textFileUrl = await uploadStoryText(text, "id-converter-pending");
        const draft: PendingStory = { fileName: name, textFileUrl, charCount: text.length, textDigest: digest, source };
        await savePendingStory(currentProjectId, draft);
        setPending(draft);
        setPendingText(text);
        setReaderKey("pending");
        return true;
      } catch (err) {
        console.error("[IdConverter] Failed to keep the new story as a draft:", err);
        setError(t("story_setup_draft_failed"));
        return false;
      } finally {
        setPendingBusy(false);
      }
    },
    [currentProjectId, t, applyStoryText, uploadStoryText]
  );

  const applyPending = useCallback(async () => {
    if (!pending || !currentProjectId || pendingBusy) return;
    setPendingBusy(true);
    try {
      const text = pendingText ?? (await fetchStoredText(pending.textFileUrl));
      const applied = await applyStoryText(text, pending.fileName);
      if (!applied) return;
      await deletePendingStory(currentProjectId);
      setPending(null);
      setPendingText(null);
      setReaderKey("applied");
    } catch (err) {
      console.error("[IdConverter] Failed to apply the new story:", err);
      setError(t("story_setup_apply_failed"));
    } finally {
      setPendingBusy(false);
    }
  }, [pending, pendingText, pendingBusy, currentProjectId, applyStoryText, fetchStoredText, t]);

  const discardPending = useCallback(async () => {
    if (!currentProjectId) return;
    setPendingBusy(true);
    try {
      await deletePendingStory(currentProjectId);
      setPending(null);
      setPendingText(null);
      setReaderKey("applied");
    } catch (err) {
      console.error("[IdConverter] Failed to discard the new story:", err);
      setError(t("story_setup_discard_failed"));
    } finally {
      setPendingBusy(false);
    }
  }, [currentProjectId, t]);

  // Set once syncConversionOutputs exists (it is declared further down).
  const syncConversionOutputsRef = useRef<
    ((opts: { destructive: boolean; convertedText?: string; uploadType?: "novel" | "chapter" }) => Promise<void>) | null
  >(null);

  /** A saved project file (.json): restores a whole Story setup at once. */
  const loadProjectFile = useCallback(
    async (file: File) => {
      if (!currentProjectId) return;
      await cancelInFlightJobs();
      setIsLoading(true);
      setError(null);
      setErrorDetail(null);
      setLoadingStatus(t("id_converter_status_uploading"));
      glossaryJobIdRef.current = null;
      setGlossaryJobId(null);
      const rc3 = isRc3Ref.current;
      try {
        const loadedState = JSON.parse(await file.text()) as ProjectState;
        if (rc3) {
          // Audit F10b (RC3): the split and the chapter text were cut from the story this file replaces. They are
          // rebuilt from the loaded story below (or, for a novel, by "Create episodes"), not by the on-load check.
          reconciledProjectRef.current = currentProjectId;
          await clearStorySplit();
          await deleteChapter(currentProjectId);
        }
        setState(loadedState);
        // Upload text to S3 first (to avoid Firestore 1MB limit)
        const textFileUrl = await uploadStoryText(loadedState.originalFullText, "id-converter");
        const loadedConverted = loadedState.convertedText || joinConvertedText(loadedState.chunks ?? []);
        const preparedLoad = rc3 && loadedState.currentStep === "completed" && !!loadedConverted;
        // Audit N6 (RC3): the prepared text is stored too, at its own new address, as a prepared story's is (#895).
        // The doc alone (chunks without their text) reads back as no prepared text after a reload. Stored before the
        // doc, so a failed upload never leaves a story marked prepared without its text.
        const prepared = preparedLoad ? await storeText(loadedConverted, "id-converter-prepared") : null;
        // Save to Firestore (with S3 URL, not the actual text)
        await saveIdConverter(currentProjectId, {
          fileName: loadedState.fileName,
          textFileUrl,
          fileUri: loadedState.fileUri,
          glossary: loadedState.glossary,
          chunks: loadedState.chunks,
          currentStep: loadedState.currentStep,
          uploadType: loadedState.uploadType,
          sourceRevision: await sha256Hex(loadedState.originalFullText || ""),
          ...(prepared ? { convertedTextUrl: prepared.url, convertedTextKey: prepared.key } : {}),
        });
        if (loadedState.uploadType) setUploadType(loadedState.uploadType);
        if (preparedLoad) {
          await syncConversionOutputsRef.current?.({
            destructive: true,
            convertedText: loadedConverted,
            uploadType: loadedState.uploadType ?? uploadTypeRef.current ?? "novel",
          });
          await refreshStorySplit();
        }
      } catch {
        setError(t("id_converter_invalid_json"));
      } finally {
        setIsLoading(false);
        setLoadingStatus("");
      }
    },
    [currentProjectId, cancelInFlightJobs, uploadStoryText, storeText, setUploadType, t, clearStorySplit, refreshStorySplit]
  );

  // Process uploaded file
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

      if (file.name.endsWith(".json")) {
        // Replacing a story setup that exists is asked first.
        if (hasAppliedStoryRef.current) setJsonToConfirm(file);
        else await loadProjectFile(file);
        return;
      }

      const text = await file.text();
      const name = file.name.replace(/\.(txt|json)$/i, "");
      await submitStoryText(text, name, "file");
    },
    [currentProjectId, t, loadProjectFile, submitStoryText]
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
        // Audit F1: only RC3 asks whether the sample is the story the glossary was made from.
        const sameStory =
          !isRc3Ref.current ||
          (!!existingDoc?.sourceRevision && existingDoc.sourceRevision === (await sha256Hex(text)));
        prevGlossaryRef.current =
          existingDoc?.glossary && existingDoc.glossary.length > 0
            ? { glossary: existingDoc.glossary, sameStory }
            : null;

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
        const file = e.dataTransfer.files[0];
        // #1035: in Single Chapter mode a story file belongs in the rows (their own drop zone); only a project file
        // (.json) dropped elsewhere on the page is loaded.
        if (uploadTypeRef.current === "chapter" && !file.name.endsWith(".json")) return;
        processFile(file);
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
        const analyzedChapterIds = chapters.map((c) => c.id);
        // Merge 2026-11-24: the story's revision, as applyStoryText records it; a chapter file's id is new per
        // upload, so the ordered ids name exactly the files analyzed.
        const sourceRevision = await sha256Hex(`chapters:${analyzedChapterIds.join(",")}`);
        prevGlossaryRef.current =
          existingDoc?.glossary && existingDoc.glossary.length > 0
            ? {
                glossary: existingDoc.glossary,
                sameStory: !!existingDoc.sourceRevision && existingDoc.sourceRevision === sourceRevision,
              }
            : null;
        await clearStorySplit();
        // Audit F10a (RC3): the Script step reads nothing until the new chapters are prepared.
        if (isRc3Ref.current) await deleteChapter(currentProjectId);

        await updateIdConverter(currentProjectId, {
          sourceRevision,
          previousSourceRevision: existingDoc?.sourceRevision ?? null,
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
    [currentProjectId, t, cancelInFlightJobs, persistRows, submitGlossaryJob, clearStorySplit],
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
   * Write the downstream artifacts the converted text feeds (the chapter doc and, for single-chapter uploads, the
   * one-part storySplits). The rules, `destructive` included, live in `storySetup/conversionOutputs` (audit N2: the
   * studio runs the same rebuild when the story is prepared while this page is closed).
   */
  const syncConversionOutputs = useCallback(
    async (opts: { destructive: boolean; convertedText?: string; replaceSplit?: boolean; uploadType?: 'novel' | 'chapter' }) => {
      if (!currentProjectId) return;

      const convertedText =
        opts.convertedText || state.convertedText || joinConvertedText(state.chunks);
      if (!convertedText) return;

      // `opts.uploadType`: the type just chosen. This callback's own `uploadType` is still the previous one until the
      // context re-renders, which used to send a novel→chapter switch down the novel branch (audit RC3-03).
      const effectiveUploadType = opts.uploadType || uploadType || 'novel';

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
        await writeConversionOutputs(currentProjectId, {
          convertedText,
          fileName: state.fileName,
          uploadType: effectiveUploadType,
          destructive: opts.destructive,
          replaceSplit: opts.replaceSplit,
        });
      } catch (err) {
        console.error("[IdConverter] Failed to sync conversion outputs:", err);
        // Non-fatal error - continue anyway
      }
    },
    [currentProjectId, state.chunks, state.convertedText, state.fileName, uploadType]
  );
  syncConversionOutputsRef.current = syncConversionOutputs;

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
          convertedText = await loadConvertedText(doc, preparedTextFetch());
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
    // The split doc may have changed under the context; read it back so the screen, the gate and
    // the Script step all see the same parts.
    await refreshStorySplit();
  }, [currentProjectId, syncConversionOutputs, refreshStorySplit, preparedTextFetch]);

  /**
   * Reconcile on load. The worker sets `currentStep: "completed"` itself, so a
   * conversion that finishes while the user is on another stage never runs
   * handleComplete — leaving the chapter doc (and, for chapter uploads, the
   * one-part splits) missing, which starves every stage that reads getChapter().
   * Runs once per project; a no-op read when the artifacts are already correct.
   * Audit N2: for RC3 the studio itself also rebuilds them (`useConversionOutputsRebuild`), on every step.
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

  // The Story setup gate (can the project leave this stage?) lives in MithrilContext now
  // (storySetup/gate.ts), computed from saved data, so the rail and Next always agree.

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
  // Audit RC3-03: switching a novel that has episodes to one chapter replaces them with one part, so ask first.
  const [confirmChapterSwitch, setConfirmChapterSwitch] = useState(false);
  const handleUploadTypeChange = useCallback(async (type: 'novel' | 'chapter') => {
    setUploadType(type);

    // Audit P1.7 (UX-01): saved on the click, file or not, so a reload or the conversion cannot
    // bring back the type the PD did not choose.
    if (currentProjectId) {
      try {
        await updateIdConverter(currentProjectId, { uploadType: type });
        setState(prev => ({ ...prev, uploadType: type }));
        // A prepared story: bring the chapter copy and (for one chapter) its one-part split up to
        // date now, not at the next load, and show the result.
        if (state.currentStep === "completed") {
          await syncConversionOutputs({ destructive: false, replaceSplit: type === "chapter", uploadType: type });
          await refreshStorySplit();
        }
      } catch (err) {
        console.error("Error saving uploadType to Firestore:", err);
      }
    }
  }, [currentProjectId, setUploadType, state.currentStep, syncConversionOutputs, refreshStorySplit]);

  // Reset (two scopes, chosen in ResetSetupDialog). Neither deletes anything a later step made.
  const [resetOpen, setResetOpen] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);
  const handleResetConfirm = useCallback(async (choice: ResetChoice) => {
    setResetBusy(true);
    try {
      if (choice === "draft") {
        await discardPending();
        return;
      }
      // Start over: stop the worker before deleting the doc (its chunk writes are merge-writes and
      // would recreate what deleteIdConverter removes), then clear the story, its preparation and
      // its split. Video settings are kept; scripts are kept and read as made from an earlier story.
      await cancelInFlightJobs();
      setState(INITIAL_STATE);
      setSelectedFile("");
      setError(null);
      setErrorDetail(null);
      setNotice(null);
      setIsLoading(false);
      setLoadingStatus("");
      glossaryJobIdRef.current = null;
      setGlossaryJobId(null);
      {
        // #1035: the Single Chapter rows start empty again.
        const empty = [{ rowId: nanoid(), file: null }];
        committedRowsRef.current = empty;
        setRows(empty);
      }
      if (currentProjectId) {
        await deleteIdConverter(currentProjectId);
        if (pending) await deletePendingStory(currentProjectId);
      }
      setPending(null);
      setPendingText(null);
      setReaderKey("applied");
      await clearStorySplit();
    } catch (err) {
      console.error("[IdConverter] Reset failed:", err);
      setError(t("story_setup_reset_failed"));
    } finally {
      setResetBusy(false);
      setResetOpen(false);
    }
  }, [currentProjectId, cancelInFlightJobs, clearStorySplit, discardPending, pending, t]);

  // ── Text box ("Text" tab) ─────────────────────────────────────────────────────────────────────
  // What is typed but not used yet is kept per project in this browser, so a reload does not lose it.
  const [inputMode, setInputMode] = useState<"text" | "file">("file");
  const [pasteDraft, setPasteDraft] = useState("");
  const pasteKey = currentProjectId ? `mithril.storySetup.paste.${currentProjectId}` : null;
  useEffect(() => {
    if (!pasteKey) return;
    try {
      const saved = window.localStorage.getItem(pasteKey);
      if (saved) {
        setPasteDraft(saved);
        setInputMode("text");
      }
    } catch {
      /* storage unavailable: the box just starts empty */
    }
  }, [pasteKey]);
  useEffect(() => {
    if (!pasteKey) return;
    const timer = setTimeout(() => {
      try {
        if (pasteDraft) window.localStorage.setItem(pasteKey, pasteDraft);
        else window.localStorage.removeItem(pasteKey);
      } catch {
        /* storage unavailable */
      }
    }, 400);
    return () => clearTimeout(timer);
  }, [pasteKey, pasteDraft]);
  const submitPastedText = async () => {
    const used = await submitStoryText(pasteDraft, t("story_setup_pasted_name"), "paste");
    if (used) setPasteDraft("");
  };

  // Show loading state while fetching initial data
  if (isInitialLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Spinner />
      </div>
    );
  }

  const isPreparing = hasAppliedStory && (state.currentStep === "analysis" || state.currentStep === "processing" || (state.currentStep === "upload" && isLoading));
  const isNovel = uploadType !== "chapter";
  const splitPartsCount = splitParts.length;
  const estimatedEpisodes = !isNovel ? 1 : splitPartsCount > 0 ? splitPartsCount : episodeModeEnabled ? null : episodeCountTouched ? episodeCount : null;
  const viewingPending = readerKey === "pending" && !!pending;
  // Some projects keep their story only as the prepared text (no original on this doc); read that then.
  const appliedText = state.originalFullText || convertedText;
  const readingPreparedText = !state.originalFullText && !!convertedText;
  const appliedCharCount = appliedText.length;
  const blockText = storySetupBlock && storySetupBlock !== "loading" ? t(STORY_SETUP_BLOCK_KEYS[storySetupBlock]) : null;
  const canContinue = storySetupBlock === null;
  const extraLength = customInstruction.length;

  // A required choice not made yet carries an amber edge until it is.
  const needsChoice = "border-status-draft/50 hover:border-status-draft/70";
  const requiredMark = (touched: boolean) =>
    !touched && <span aria-hidden className="ml-0.5 text-status-draft">*</span>;
  const uploadTypes = [
    { id: "chapter" as const, icon: FileText, title: t("upload_type_chapter"), desc: t("upload_type_chapter_desc") },
    { id: "novel" as const, icon: BookOpen, title: t("upload_type_novel"), desc: t("upload_type_novel_desc") },
  ];

  const readerParts: ReaderPart[] = [];
  if (hasAppliedStory && appliedText) {
    const appliedLabel = readingPreparedText ? t("story_setup_prepared_text") : state.fileName || t("story_setup_story");
    readerParts.push({
      key: "applied",
      label: pending ? `${t("story_setup_current_story")} · ${appliedLabel}` : appliedLabel,
      text: appliedText,
      note: readingPreparedText ? t("story_setup_prepared_text_note") : undefined,
    });
  }
  if (pending) {
    readerParts.push({
      key: "pending",
      label: `${t("story_setup_new_draft")} · ${pending.fileName}`,
      text: pendingText ?? "",
      note: pendingText === null ? t("story_reader_loading") : undefined,
    });
  }

  const statusPill = isPreparing ? (
    <StatusPill tone="running">{t("story_setup_status_preparing")}</StatusPill>
  ) : canContinue ? (
    <StatusPill tone="ready">{t("id_converter_ready")}</StatusPill>
  ) : hasAppliedStory ? (
    <StatusPill tone="blocked">{t("story_setup_status_needs_input")}</StatusPill>
  ) : null;

  return (
    <div
      className="mx-auto w-full max-w-[96rem] space-y-5"
      onDragEnter={handleDrag}
      onDragOver={handleDrag}
      onDragLeave={handleDrag}
      onDrop={handleDrop}
    >
      <WorkspaceToolbar
        actions={
          <>
            <span className="hidden sm:inline-flex">
              {failedSettings ? (
                <SaveUndoneStatus onTryAgain={tryFailedSaveAgain} onKeepSaved={keepSavedSettings} />
              ) : (
                <SaveStatus state={settingsAutosave.state} pending={settingsAutosave.pending} onRetry={() => void settingsAutosave.retry()} />
              )}
            </span>
            {hasAppliedStory && currentProjectId && (
              <Button variant="secondary" size="sm" onClick={saveProject}>
                <Download aria-hidden />
                {t("id_converter_save_project")}
              </Button>
            )}
            {(hasAppliedStory || pending) && (
              <Button variant="ghost" size="sm" onClick={() => setResetOpen(true)} className="hover:bg-status-failed/10 hover:text-status-failed">
                <RotateCcw aria-hidden />
                {t("story_setup_reset")}
              </Button>
            )}
          </>
        }
      >
        <WorkspaceTitle icon={BookOpen} title={t("id_converter_title")} />
        {statusPill}
      </WorkspaceToolbar>

      {pending && (
        <PendingStoryNotice
          fileName={pending.fileName}
          charCount={pending.charCount}
          busy={pendingBusy || isLoading}
          viewing={viewingPending}
          onToggleView={() => setReaderKey(viewingPending ? "applied" : "pending")}
          onApply={() => void applyPending()}
          onDiscard={() => void discardPending()}
        />
      )}

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,25rem)_minmax(0,1fr)] xl:grid-cols-[minmax(0,28rem)_minmax(0,1fr)]">
        {/* Left: the story and the settings it will be adapted with */}
        <div className="min-w-0 space-y-5">
          <Panel
            title={t("story_setup_your_story")}
            icon={BookOpen}
            aside={
              <SegmentTabs<"text" | "file">
                label={t("story_setup_your_story")}
                value={inputMode}
                onChange={setInputMode}
                items={[
                  { id: "text", label: t("story_setup_input_text") },
                  { id: "file", label: t("story_setup_input_file") },
                ]}
              />
            }
            bodyClassName="space-y-5"
          >
            <Field label={t("upload_type_label")}>
              <div className="grid grid-cols-1 gap-2 min-[440px]:grid-cols-2">
                {uploadTypes.map(({ id, icon: Icon, title, desc }) => {
                  const selected = uploadType === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      aria-pressed={selected}
                      title={desc}
                      onClick={() => {
                        if (id === "chapter" && uploadType !== "chapter" && state.currentStep === "completed" && splitParts.length > 1) {
                          setConfirmChapterSwitch(true);
                          return;
                        }
                        void handleUploadTypeChange(id);
                      }}
                      className={cn(
                        "group flex min-w-0 items-center gap-2.5 rounded-2xl border px-3 py-2.5 text-left outline-none",
                        "transition-[background-color,border-color,box-shadow] duration-300 ease-out-expo focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                        selected
                          ? "border-brand-strong/50 bg-[linear-gradient(135deg,rgb(var(--m-brand)/0.20),rgb(var(--m-brand)/0.05))] shadow-[0_12px_30px_-20px_rgb(var(--m-brand)/0.95)]"
                          : "border-line bg-white/[0.02] hover:border-line-strong hover:bg-white/[0.04]"
                      )}
                    >
                      <span
                        className={cn(
                          "flex size-8 shrink-0 items-center justify-center rounded-xl transition-colors duration-300 [&_svg]:size-4",
                          selected ? "bg-brand-gradient text-white shadow-glow" : "bg-white/[0.06] text-ink-muted group-hover:text-ink"
                        )}
                      >
                        <Icon aria-hidden />
                      </span>
                      <span className={cn("min-w-0 truncate text-small font-semibold", selected ? "text-ink" : "text-ink-muted group-hover:text-ink")}>
                        {title}
                      </span>
                      <span
                        aria-hidden
                        className={cn(
                          "ml-auto flex size-4 shrink-0 items-center justify-center rounded-full border transition-all duration-300 ease-out-expo",
                          selected ? "border-transparent bg-brand-gradient text-white" : "border-line-strong text-transparent"
                        )}
                      >
                        <Check className="size-2.5" strokeWidth={3} />
                      </span>
                    </button>
                  );
                })}
              </div>
            </Field>

            {inputMode === "file" && uploadType === "chapter" ? (
              // #1035: Single Chapter takes ordered files; 작품분석 prepares them at once (no draft).
              <div className="space-y-2">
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
                  <p className="flex items-center gap-2 text-small text-brand-strong">
                    <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
                    {loadingStatus}
                  </p>
                )}
              </div>
            ) : inputMode === "file" ? (
              hasAppliedStory && !isLoading ? (
                <div className={cn("flex min-w-0 flex-wrap items-center gap-3 rounded-2xl border px-3 py-3 transition-colors duration-300", dragActive ? "border-brand-strong bg-brand/10" : "border-line bg-white/[0.02]")}>
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand/15 text-brand-strong">
                    <FileText className="size-[18px]" aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-[11px] font-medium uppercase tracking-[0.08em] text-ink-subtle">{t("id_converter_current_file")}</span>
                    <span className="block truncate text-small font-medium text-ink">{state.fileName || t("story_setup_story")}</span>
                  </span>
                  <Button variant="secondary" size="sm" onClick={() => fileInputRef.current?.click()} disabled={pendingBusy} className="w-full min-[440px]:w-auto">
                    <Replace aria-hidden />
                    {t("story_setup_change_story")}
                  </Button>
                </div>
              ) : (
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => !isLoading && fileInputRef.current?.click()}
                  onKeyDown={(e) => {
                    if ((e.key === "Enter" || e.key === " ") && !isLoading) {
                      e.preventDefault();
                      fileInputRef.current?.click();
                    }
                  }}
                  aria-label={t("upload_dropzone_subtitle")}
                  className={cn(
                    "group relative cursor-pointer overflow-hidden rounded-2xl border border-dashed px-5 py-8 text-center outline-none transition-all duration-300 ease-out-expo focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                    dragActive
                      ? "border-brand-strong bg-brand/10 shadow-[0_0_0_4px_rgb(var(--m-brand)/0.12)]"
                      : "border-line-strong bg-[radial-gradient(120%_80%_at_50%_0%,rgb(var(--m-brand)/0.08),transparent_60%)] hover:border-brand-strong/60 hover:bg-brand/[0.04]"
                  )}
                >
                  {isLoading ? (
                    <div className="flex flex-col items-center justify-center gap-4 py-4">
                      <Loader2 className="size-9 animate-spin text-brand-strong motion-reduce:animate-none" aria-hidden />
                      <p className="animate-pulse text-small text-brand-strong motion-reduce:animate-none">{loadingStatus}</p>
                    </div>
                  ) : (
                    <>
                      <span
                        className={cn(
                          "mx-auto mb-4 flex size-12 items-center justify-center rounded-2xl transition-[background-color,color,transform] duration-300 ease-out-expo group-hover:-translate-y-0.5",
                          dragActive ? "bg-brand-gradient text-white shadow-glow" : "bg-brand/15 text-brand-strong group-hover:bg-brand/25"
                        )}
                      >
                        <Upload className="size-5" aria-hidden />
                      </span>
                      <p className="mb-1.5 text-small text-ink-muted">
                        {t("upload_dropzone_title")}{" "}
                        <span className={cn("font-semibold transition-colors", dragActive ? "text-brand-strong" : "text-ink")}>{t("upload_dropzone_subtitle")}</span>
                      </p>
                      <p className="text-[12px] leading-snug text-ink-subtle">{t("id_converter_dropzone_hint")}</p>
                    </>
                  )}
                </div>
              )
            ) : (
              <div className="space-y-2.5">
                <Field label={t("story_setup_paste_label")} hint={hasAppliedStory ? t("story_setup_paste_pending_hint") : undefined}>
                  <Textarea
                    value={pasteDraft}
                    onChange={(e) => setPasteDraft(e.target.value)}
                    placeholder={t("story_setup_paste_placeholder")}
                    rows={7}
                    className="min-h-[10rem] resize-y leading-relaxed"
                  />
                </Field>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[12px] tabular-nums text-ink-subtle">
                    {pasteDraft.length.toLocaleString()} {t("chars")}
                  </span>
                  <Button size="sm" variant={hasAppliedStory ? "secondary" : "primary"} onClick={() => void submitPastedText()} disabled={!pasteDraft.trim() || pendingBusy || isLoading} loading={pendingBusy}>
                    <Type aria-hidden />
                    {hasAppliedStory ? t("story_setup_paste_replace") : t("story_setup_paste_use")}
                  </Button>
                </div>
              </div>
            )}

            <input
              ref={fileInputRef}
              type="file"
              accept=".txt,.json,text/plain"
              onChange={handleFileInputChange}
              data-testid="story-file-input"
              className="hidden"
              aria-hidden
              tabIndex={-1}
            />

            {(hasAppliedStory || pending) && (
              <dl className="grid grid-cols-3 gap-2 rounded-2xl border border-line bg-canvas/30 px-3 py-3 text-center">
                <div className="min-w-0">
                  <dt className="text-[11px] font-medium leading-tight text-ink-subtle">{t("story_setup_stat_input_type")}</dt>
                  <dd className="mt-1 truncate text-small font-semibold text-ink">{isNovel ? t("upload_type_novel") : t("upload_type_chapter")}</dd>
                </div>
                <div className="min-w-0 border-x border-line">
                  <dt className="text-[11px] font-medium leading-tight text-ink-subtle">{t("story_setup_stat_characters")}</dt>
                  <dd className="mt-1 truncate text-small font-semibold tabular-nums text-ink">{(viewingPending ? pending?.charCount ?? 0 : appliedCharCount).toLocaleString()}</dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-[11px] font-medium leading-tight text-ink-subtle">{t("story_setup_stat_episodes")}</dt>
                  <dd className="mt-1 truncate text-small font-semibold tabular-nums text-ink">{estimatedEpisodes ?? "–"}</dd>
                </div>
              </dl>
            )}

            {notice && <p role="status" className="rounded-2xl border border-line bg-white/[0.03] px-4 py-3 text-small text-ink-muted">{notice}</p>}
            {error && (
              <div role="alert" className="space-y-2 rounded-2xl border border-status-failed/30 bg-status-failed/10 p-4">
                <p className="text-small text-status-failed">{error}</p>
                <JobErrorDetails error={errorDetail} />
              </div>
            )}
          </Panel>

          {/* Behind-the-scenes preparation (#593): only a progress view while it runs. */}
          {hasAppliedStory && currentProjectId && (state.currentStep === "analysis" || state.currentStep === "processing") && (
            <section className="rounded-3xl border border-line bg-surface-raised/40 shadow-card">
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
                  uploadType === "chapter" && state.chapters?.length
                    ? state.chapters.map(({ id, key }) => ({ id, key }))
                    : undefined
                }
              />
            </section>
          )}

          <Panel
            title={t("id_converter_video_config")}
            icon={Settings2}
            aside={
              <span className="sm:hidden">
                {failedSettings ? (
                  <SaveUndoneStatus onTryAgain={tryFailedSaveAgain} onKeepSaved={keepSavedSettings} />
                ) : (
                  <SaveStatus state={settingsAutosave.state} pending={settingsAutosave.pending} onRetry={() => void settingsAutosave.retry()} />
                )}
              </span>
            }
            bodyClassName="space-y-5"
          >
            <Field
              label={<>{t("id_converter_target_duration")}{requiredMark(durationTouched)}</>}
              error={!durationTouched && state.currentStep === "completed" ? t("story_setup_field_required") : undefined}
            >
              <SegmentedControl
                label={t("id_converter_target_duration")}
                value={targetDuration}
                onChange={(value) => { setTargetDuration(value); setDurationTouched(true); }}
                options={durationOptions.map((opt) => ({ value: opt, label: opt }))}
                fullWidth
                className={cn("h-11", !durationTouched && needsChoice)}
              />
            </Field>

            <div className={cn("grid gap-5", episodeCountRequired && "sm:grid-cols-[minmax(0,1fr)_auto]")}>
              <Field
                label={<>{t("id_converter_genre")}{requiredMark(genreTouched)}</>}
                hint={genreLocked ? t("genre_locked_hint") : undefined}
                error={!genreTouched && state.currentStep === "completed" ? t("story_setup_field_required") : undefined}
              >
                <Select
                  label={t("id_converter_genre")}
                  value={genreHint}
                  onValueChange={(value) => { setGenreHint(value); setGenreTouched(true); }}
                  disabled={genreLocked}
                  placeholder={t("id_converter_select_placeholder")}
                  groups={[{ options: WORK_GENRES.map((opt) => ({ value: opt.id, label: t(opt.labelKey) })) }]}
                  className={cn("h-11", !genreTouched && needsChoice)}
                />
              </Field>

              {/* 몇 화 -> StorySplitter numParts. Hidden for single-chapter uploads (no split)
                  and in episode mode (#679), where the backend decides the count. */}
              {episodeCountRequired && (
                <Field label={<>{t("id_converter_episode_count")}{requiredMark(episodeCountTouched)}</>}>
                  <NumberStepper
                    value={episodeCount}
                    min={EPISODE_COUNT_MIN}
                    max={EPISODE_COUNT_MAX}
                    onValueChange={(value) => { setEpisodeCount(value); setEpisodeCountTouched(true); }}
                    onInputChange={(raw) => {
                      setEpisodeCount(Math.max(EPISODE_COUNT_MIN, Math.min(EPISODE_COUNT_MAX, parseInt(raw) || EPISODE_COUNT_DEFAULT)));
                      setEpisodeCountTouched(true);
                    }}
                    decrementLabel={t("mithril_home_quickstart_episode_decrease")}
                    incrementLabel={t("mithril_home_quickstart_episode_increase")}
                    className={cn(!episodeCountTouched && needsChoice)}
                  />
                </Field>
              )}
            </div>

            {/* Episode mode only: the project's series keeps episode numbering running across jobs (#986). */}
            {isNovel && episodeModeEnabled && <ProjectSeriesNote />}

            <Field
              label={t("id_converter_custom_instruction")}
              hint={
                <span className={cn("tabular-nums", extraLength > EXTRA_REQUESTS_SOFT_LIMIT && "text-status-draft")}>
                  {extraLength > EXTRA_REQUESTS_SOFT_LIMIT ? t("story_setup_extra_long") : t("story_setup_extra_hint")} · {extraLength.toLocaleString()} / {EXTRA_REQUESTS_SOFT_LIMIT}
                </span>
              }
            >
              <Textarea
                rows={3}
                value={customInstruction}
                onChange={(e) => setCustomInstruction(e.target.value)}
                placeholder={t("story_setup_extra_placeholder")}
                className="min-h-0 resize-y leading-relaxed"
              />
            </Field>

            {/* Novels are split into episodes here; the script is written per episode. */}
            {isNovel && state.currentStep === "completed" && (
              <div className="space-y-3 border-t border-line pt-5">
                {storySplitter.error && (
                  <p role="alert" className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2 text-small text-status-failed">{storySplitter.error}</p>
                )}
                <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <p className="text-small text-ink-subtle">
                    {storySplitter.isLoading
                      ? t("id_converter_splitting")
                      : splitPartsCount > 0
                        ? interpolate(t("story_setup_split_done"), { count: splitPartsCount })
                        : !videoConfigComplete
                          ? t("id_converter_video_config_required")
                          : t("story_setup_split_needed")}
                  </p>
                  <div className="flex w-full shrink-0 flex-col-reverse gap-2 sm:w-auto sm:flex-row">
                    {storySplitter.isLoading && (
                      <Button type="button" onClick={cancelStorySplit} variant="secondary" size="sm" className="w-full sm:w-auto">
                        {t("id_converter_cancel_split")}
                      </Button>
                    )}
                    <Button
                      type="button"
                      onClick={handleGenerateStoryAdaptation}
                      // Audit N5 (RC3): not while a settings change is undone and waiting for the producer's answer.
                      disabled={!canGenerateStoryAdaptation || !videoConfigComplete || (isRc3 && settingsSaveState === "failed")}
                      variant={splitPartsCount > 0 ? "secondary" : "primary"}
                      size="sm"
                      className="w-full shrink-0 sm:w-auto"
                    >
                      {storySplitter.isLoading && <Spinner />}
                      {storySplitter.isLoading
                        ? t("id_converter_splitting")
                        : splitPartsCount > 0
                          ? t("id_converter_regenerate_split")
                          : t("id_converter_generate_story_adaptation")}
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </Panel>
        </div>

        {/* Right: the original story, as a page to read */}
        <StoryReader
          className="lg:sticky lg:top-[calc(var(--ws-sticky-top,0px)+0.5rem)]"
          parts={readerParts}
          activeKey={readerParts.some((part) => part.key === readerKey) ? readerKey : readerParts[0]?.key}
          onActiveKeyChange={(key) => setReaderKey(key === "pending" ? "pending" : "applied")}
          banner={
            viewingPending ? (
              <p className="border-b border-status-draft/25 bg-status-draft/10 px-5 py-2.5 text-small text-status-draft">{t("story_reader_viewing_draft")}</p>
            ) : null
          }
          meta={
            <>
              <span>
                {(viewingPending ? pending?.charCount ?? 0 : appliedCharCount).toLocaleString()} {t("chars")}
              </span>
              {estimatedEpisodes !== null && !viewingPending && (
                <span>{interpolate(t("story_setup_episodes_estimate"), { count: estimatedEpisodes })}</span>
              )}
            </>
          }
          analysis={
            <StoryAnalysis
              glossary={state.glossary}
              preparing={isPreparing}
              parts={splitParts.map((part, idx) => ({
                label: part.episodeNumber ? `EP ${part.episodeNumber}` : `${t("id_converter_part")} ${idx + 1}`,
                charCount: part.charCount ?? part.text.length,
                cliffhanger: part.cliffhangerSentence ?? part.cliffhangers[0]?.sentence,
              }))}
            />
          }
          emptyState={
            <div className="max-w-sm space-y-3 text-center">
              <span className="mx-auto flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong">
                <FileUp className="size-5" aria-hidden />
              </span>
              <p className="text-small font-semibold text-ink">{t("story_reader_empty_title")}</p>
              <p className="text-small text-ink-muted">{t("story_reader_empty_body")}</p>
            </div>
          }
        />
      </div>

      {/* What happens next: the script is written from the applied story (never from a draft). */}
      <section
        className={cn(
          "flex flex-col gap-4 rounded-3xl border px-5 py-4 sm:flex-row sm:items-center",
          canContinue ? "border-brand-strong/35 bg-[linear-gradient(135deg,rgb(var(--m-brand)/0.16),rgb(var(--m-brand)/0.03))]" : "border-line bg-surface-raised/40"
        )}
      >
        <span className={cn("flex size-10 shrink-0 items-center justify-center rounded-2xl", canContinue ? "bg-brand-gradient text-white shadow-glow" : "bg-white/[0.06] text-ink-muted")}>
          {canContinue ? <Sparkles className="size-[18px]" aria-hidden /> : <CheckCircle2 className="size-[18px]" aria-hidden />}
        </span>
        <div className="min-w-0 flex-1 space-y-0.5">
          <p className="text-small font-semibold text-ink">{t("story_setup_handoff_title")}</p>
          <p className="text-small text-ink-muted">
            {canContinue ? (pending ? t("story_setup_handoff_pending") : t("story_setup_handoff_ready")) : blockText ?? t("story_setup_block_loading")}
          </p>
        </div>
        <Button onClick={goToNextStage} disabled={!canContinue} className="w-full shrink-0 sm:w-auto">
          {t("story_setup_continue")}
          <ArrowRight aria-hidden />
        </Button>
      </section>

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

      <ConfirmDeleteDialog
        open={!!glossaryWarning && glossaryWarning.canRevert}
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
      <PlacesRemovedDialog
        roomNames={glossaryWarning && !glossaryWarning.canRevert ? glossaryWarning.roomNames : null}
        onClose={() => glossaryWarning?.onKeepNew()}
      />

      <ResetSetupDialog
        open={resetOpen}
        onOpenChange={setResetOpen}
        hasPending={!!pending}
        busy={resetBusy}
        onConfirm={(choice) => void handleResetConfirm(choice)}
      />

      <ConfirmDialog
        open={confirmChapterSwitch}
        onOpenChange={setConfirmChapterSwitch}
        title={t("story_setup_switch_chapter_title")}
        description={interpolate(t("story_setup_switch_chapter_body"), { count: splitParts.length })}
        icon={<Replace />}
        confirmLabel={t("story_setup_switch_chapter_confirm")}
        cancelLabel={t("cancel")}
        onConfirm={() => {
          setConfirmChapterSwitch(false);
          void handleUploadTypeChange("chapter");
        }}
      />

      <ConfirmDialog
        open={!!jsonToConfirm}
        onOpenChange={(open) => !open && setJsonToConfirm(null)}
        title={t("story_setup_json_title")}
        description={t("story_setup_json_body")}
        icon={<Replace />}
        confirmLabel={t("story_setup_json_confirm")}
        cancelLabel={t("cancel")}
        onConfirm={() => {
          const file = jsonToConfirm;
          setJsonToConfirm(null);
          if (file) void loadProjectFile(file);
        }}
      />
    </div>
  );
}

/**
 * Stage 1, Story setup. Keyed by project, so switching projects starts from that project's own
 * saved state instead of the previous project's local state.
 */
export default function IdConverter() {
  const { currentProjectId } = useProject();
  return <IdConverterStage key={currentProjectId ?? "none"} />;
}
