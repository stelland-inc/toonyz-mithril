"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { AlertTriangle, ArrowLeft, Check, Square, Upload } from "lucide-react";
import { ThinkingOrb } from "thinking-orbs";
import { AnimatePresence } from "framer-motion";
import { CostProvider } from "../CostContext";
import { StageSidebarProvider } from "../StageSidebarContext";
import { MithrilProvider, useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useGuidedIngest } from "./hooks/useGuidedIngest";
import { getChapter } from "../services/firestore/chapter";
import { useGuidedAdaptation } from "./hooks/useGuidedAdaptation";
import { useGuidedDesign } from "./hooks/useGuidedDesign";
import { useGuidedStoryboard } from "./hooks/useGuidedStoryboard";
import { useGuidedPropBgDesign } from "./hooks/useGuidedPropBgDesign";
import { useGuidedFrames } from "./hooks/useGuidedFrames";
import { useGuidedEpisodes } from "./hooks/useGuidedEpisodes";
import { GUIDED_STYLE_ORDER } from "./styleConfig";
import PipelineProgress from "./PipelineProgress";
import SettingsDialog from "./SettingsDialog";
import StorySettingsFields, {
  DEFAULT_STORY_SETTINGS,
  storySettingsPatch,
  type StorySettingsValue,
  type StoryUploadType,
} from "./StorySettingsFields";
import { isTrailerProjectType } from "../config/projectTypes";
import LegacyFantasyGenrePrompt from "../shared/LegacyFantasyGenrePrompt";
import AgentThinking from "./AgentThinking";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { ReadingContext, ReadingText } from "../StoryAdaptation/components/ReadingText";
import { AdaptationCoverageNotice } from "../StoryAdaptation/components/AdaptationCoverageNotice";

/**
 * Headless bridge for the homepage / "New Project → Trailer" quick-start flow:
 * the project + pipeline settings already exist in Firestore, and the original
 * text is staged in sessionStorage under `mithril_quickstart_text_{projectId}`.
 *
 * Before running anything, it asks the user to choose a landing spot (mirrors
 * the homepage's Trailer/Series intro card pattern):
 *   - "Set Up Characters"    → runs ingest → adaptation → design → storyboard →
 *                              prop/bg automatically (so items/backgrounds are
 *                              never left for the worker to notice are missing),
 *                              then lands on Stage 3 (Character Sheet); frame
 *                              images and video generation stay manual from there.
 *   - "Generate Video Directly" → runs the full pipeline (ingest → adaptation →
 *                              design → storyboard → prop/bg → frame images)
 *                              and lands on Stage 8 (Video Gen), unattended.
 * Video generation itself is never auto-triggered (it costs money per render).
 */

type ChoiceMode = "character-setup" | "direct-video";

type PipelineStep =
  | "ingest"
  | "adaptation"
  | "design"
  | "storyboard"
  | "propbg"
  | "frames"
  | "episodes"
  | "done";

const DIRECT_VIDEO_STEP_ORDER: PipelineStep[] = [
  "ingest",
  "adaptation",
  "design",
  "storyboard",
  "propbg",
  "frames",
];

const CHARACTER_SETUP_STEP_ORDER: PipelineStep[] = ["ingest", "adaptation", "design", "storyboard", "propbg"];

const STEP_LABEL_KEYS: Record<PipelineStep, TranslationKey> = {
  ingest: "mithril_quickstart_step_ingest",
  adaptation: "mithril_quickstart_step_adaptation",
  design: "mithril_quickstart_step_design",
  storyboard: "mithril_quickstart_step_storyboard",
  propbg: "mithril_quickstart_step_propbg",
  frames: "mithril_quickstart_step_frames",
  episodes: "mithril_quickstart_step_episodes" as TranslationKey,
  done: "mithril_quickstart_step_done",
};

// Shown in the error banner so a failure is attributable to a specific stage.
const STEP_ERROR_LABEL_KEYS: Record<Exclude<PipelineStep, "done">, TranslationKey> = {
  ingest: "mithril_quickstart_step_error_ingest",
  adaptation: "mithril_quickstart_step_error_adaptation",
  design: "mithril_quickstart_step_error_design",
  storyboard: "mithril_quickstart_step_error_storyboard",
  propbg: "mithril_quickstart_step_error_propbg",
  frames: "mithril_quickstart_step_error_frames",
  episodes: "mithril_quickstart_step_error_episodes" as TranslationKey,
};

// Top bar on every screen of this headless bridge: back (→ previous page), the Mithril
// logo (→ home) and where the run stands, as five phases over the real pipeline steps:
// Input (story) · Analyze (ingest, adaptation, approval, choice) · Customize (character
// design) · Generate (storyboard, items/backgrounds, frames, episodes) · Preview (done).
type QuickstartPhase = "input" | "analyze" | "customize" | "generate" | "preview";
const QUICKSTART_PHASES: { id: QuickstartPhase; labelKey: TranslationKey }[] = [
  { id: "input", labelKey: "mithril_quickstart_phase_input" },
  { id: "analyze", labelKey: "mithril_quickstart_phase_analyze" },
  { id: "customize", labelKey: "mithril_quickstart_phase_customize" },
  { id: "generate", labelKey: "mithril_quickstart_phase_generate" },
  { id: "preview", labelKey: "mithril_quickstart_phase_preview" },
];

/** Violet light from the top, behind every quickstart screen. */
function QuickstartGlow() {
  return <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-[560px] bg-[radial-gradient(80%_70%_at_50%_-10%,rgb(var(--m-brand-deep)/0.28),transparent_70%)]" />;
}

function phaseOf(step: PipelineStep): QuickstartPhase {
  if (step === "ingest" || step === "adaptation") return "analyze";
  if (step === "design") return "customize";
  if (step === "done") return "preview";
  return "generate";
}

function QuickstartTopBar({ phase }: { phase: QuickstartPhase }) {
  const router = useRouter();
  const { t } = useLanguage();
  const current = QUICKSTART_PHASES.findIndex((p) => p.id === phase);
  return (
    <header className="fixed inset-x-0 top-0 z-20 border-b border-line bg-canvas/80 font-ui backdrop-blur-xl">
      <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:px-8">
        <button
          onClick={() => router.back()}
          className="flex size-9 items-center justify-center rounded-full text-ink-muted outline-none transition-colors hover:bg-white/[0.06] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
          title={t("newproj_go_back")}
          aria-label={t("newproj_go_back")}
        >
          <ArrowLeft size={16} />
        </button>
        <Link href="/" className="rounded-md opacity-90 outline-none transition-opacity hover:opacity-100 focus-visible:ring-2 focus-visible:ring-brand-strong/70">
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
        </Link>
        <ol aria-label={t("mithril_quickstart_phases")} className="ml-auto flex items-center gap-1.5 sm:gap-2">
          {QUICKSTART_PHASES.map((p, i) => {
            const done = i < current;
            const active = i === current;
            return (
              <li key={p.id} aria-current={active ? "step" : undefined} className="flex items-center gap-1.5 sm:gap-2">
                {i > 0 && <span aria-hidden className={`h-px w-3 sm:w-6 ${done || active ? "bg-brand-strong/70" : "bg-line-strong"}`} />}
                <span
                  className={`flex size-6 items-center justify-center rounded-full text-[11px] font-semibold tabular-nums transition-colors ${
                    active
                      ? "bg-brand-gradient text-white shadow-[0_4px_14px_-4px_rgb(var(--m-brand)/0.9)]"
                      : done
                        ? "bg-brand/20 text-brand-strong"
                        : "bg-white/[0.06] text-ink-subtle"
                  }`}
                >
                  {done ? <Check size={12} strokeWidth={3} aria-hidden /> : i + 1}
                </span>
                <span className={`hidden text-small md:inline ${active ? "font-semibold text-ink" : "text-ink-subtle"}`}>{t(p.labelKey)}</span>
              </li>
            );
          })}
        </ol>
      </div>
    </header>
  );
}

function QuickstartIngestContent() {
  const { currentProjectId, setCurrentStage, setPipelineSettings } = useMithril();
  // The adaptation summary comes back in the source's language (often English); show it in Korean on a Korean UI.
  const summaryReading = usePromptReadingTranslation(currentProjectId);
  const { currentProject } = useProject();
  const { t } = useLanguage();
  const router = useRouter();

  const ingest = useGuidedIngest();
  const adaptation = useGuidedAdaptation();
  const design = useGuidedDesign();
  const storyboard = useGuidedStoryboard();
  const propBg = useGuidedPropBgDesign();
  const frames = useGuidedFrames();
  // Episodes 2..N (adaptation + storyboard each, sequentially) once episode 1 is done.
  const episodes = useGuidedEpisodes({ adaptation, storyboard });

  // Ingest → adaptation now run immediately on load (chat-style auto progress);
  // the landing-spot choice appears as soon as adaptation finishes and the
  // worker approves it via the yes/no question below — video settings
  // (model/duration/aspect/style/etc.) were already collected before this
  // project existed (homepage or New Project popup), so there's nothing left
  // to ask here.
  const [mode, setMode] = useState<ChoiceMode | null>(null);
  const [showChoice, setShowChoice] = useState(false);
  const [step, setStep] = useState<PipelineStep>("ingest");

  // ── Chat-style adaptation approval (question → revise loop) ──────────────
  const [approvalStep, setApprovalStep] = useState<"question" | "revising">("question");
  const [summaryExpanded, setSummaryExpanded] = useState(true);
  const [feedbackText, setFeedbackText] = useState("");
  // The staged text (written before navigating here) can legitimately be gone —
  // a different tab, a cleared session, or a quota guard refusing to write it.
  // Surface that as a recoverable error instead of leaving the spinner running.
  const [missingStagedText, setMissingStagedText] = useState(false);
  // Bumped when the director hands over the story text on the input screen, so the ingest effect runs again.
  const [stagedTextVersion, setStagedTextVersion] = useState(0);
  const [storyDraft, setStoryDraft] = useState("");
  const [storyFileName, setStoryFileName] = useState("");
  const storyFileInputRef = useRef<HTMLInputElement>(null);
  // Story settings (duration/genre/episodes/instruction) asked when the story is handed
  // over, before ingest: the split needs the episode count before part 1 is adapted.
  // Trailer projects already chose these in the New Project wizard.
  const asksStorySettings = !isTrailerProjectType(currentProject?.projectType);
  const [storySettingsOpen, setStorySettingsOpen] = useState(false);
  const [storySettings, setStorySettings] = useState<StorySettingsValue>(DEFAULT_STORY_SETTINGS);
  const [storyUploadType, setStoryUploadType] = useState<StoryUploadType>("novel");
  // The upload type saved with the project's chapter wins over the default, so a reload keeps it.
  useEffect(() => {
    if (!currentProjectId) return;
    let live = true;
    getChapter(currentProjectId)
      .then((chapter) => {
        if (live && chapter?.uploadType) setStoryUploadType(chapter.uploadType);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [currentProjectId]);
  const [savingStorySettings, setSavingStorySettings] = useState(false);
  const [storySettingsError, setStorySettingsError] = useState<string | null>(null);
  // Stop support is adaptation-only (the only step with a backend cancel).
  const [cancelledAdaptation, setCancelledAdaptation] = useState(false);
  const [stopping, setStopping] = useState(false);

  const ingestStartedRef = useRef(false);
  const adaptationStartedRef = useRef(false);
  const designStartedRef = useRef(false);
  const storyboardStartedRef = useRef(false);
  const framesStartedRef = useRef(false);
  const episodesStartedRef = useRef(false);

  // The visual/character style chosen in the quick-start settings (or a sane
  // default when left unset) — same registry as the guided Style & Design step.
  const resolvedStyleId = currentProject?.styleId ?? GUIDED_STYLE_ORDER[0];

  // ── Step 1: ingest (upload → glossary → ID conversion → story split) ──────
  // Runs immediately on load — the landing-spot choice comes after adaptation
  // now, not before ingest.
  useEffect(() => {
    if (!currentProjectId || ingestStartedRef.current) return;
    const key = `mithril_quickstart_text_${currentProjectId}`;
    let staged: { text: string; fileName: string; numParts?: number; uploadType?: StoryUploadType } | null = null;
    try {
      const raw = sessionStorage.getItem(key);
      staged = raw ? JSON.parse(raw) : null;
    } catch {
      staged = null;
    }
    if (!staged?.text) {
      setMissingStagedText(true);
      return;
    }
    setMissingStagedText(false);
    ingestStartedRef.current = true;
    // numParts goes to ingest explicitly: the context's pipeline settings may not
    // have caught up with the story-settings save by the time the split runs.
    void ingest.run(staged.text, {
      fileName: staged.fileName,
      numParts: staged.numParts,
      uploadType: staged.uploadType,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId, stagedTextVersion]);

  useEffect(() => {
    if (ingest.phase !== "done" || !currentProjectId) return;
    try {
      sessionStorage.removeItem(`mithril_quickstart_text_${currentProjectId}`);
    } catch {
      // ignore
    }
    setStep("adaptation");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ingest.phase, currentProjectId]);

  // ── Step 2: adaptation ─────────────────────────────────────────────────────
  useEffect(() => {
    if (step !== "adaptation" || adaptationStartedRef.current) return;
    adaptationStartedRef.current = true;
    void adaptation.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  // Only advance to design once the worker has picked a landing spot — before
  // that, "adaptation done" just means the Next button below becomes clickable.
  useEffect(() => {
    if (step === "adaptation" && adaptation.phase === "done" && mode) setStep("design");
  }, [step, adaptation.phase, mode]);

  // ── Step 3: character design ───────────────────────────────────────────────
  useEffect(() => {
    if (step !== "design" || designStartedRef.current || design.hydrating) return;
    designStartedRef.current = true;
    // character-setup (#2 backlog): land on the sheet with empty image boxes
    // instead of auto-generating every portrait — the director drives each
    // character's generation manually from there.
    void design.selectStyleAndRun(resolvedStyleId, {
      skipAutoGenerate: mode === "character-setup",
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, design.hydrating]);

  // Both modes continue into storyboard + prop/bg automatically now — a
  // "character-setup" project used to stop dead after design, leaving
  // storyboard/props/backgrounds never generated until the worker happened to
  // find and run each tool stage by hand (and hit "no storyboard data" at
  // Image Gen in the meantime). Only "direct-video" continues past propbg
  // into frame generation (see the propbg-done effect below).
  useEffect(() => {
    if (step !== "design" || design.phase !== "done") return;
    setStep("storyboard");
  }, [step, design.phase]);

  // ── Step 4: storyboard ──────────────────────────────────────────────────────
  useEffect(() => {
    if (step !== "storyboard" || storyboardStartedRef.current) return;
    storyboardStartedRef.current = true;
    void storyboard.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  useEffect(() => {
    if (step === "storyboard" && storyboard.phase === "done") setStep("propbg");
  }, [step, storyboard.phase]);

  // ── Step 5: prop & background design ────────────────────────────────────────
  useEffect(() => {
    if (step !== "propbg" || propBg.phase !== "idle" || propBg.hydrating) return;
    void propBg.run();
  }, [step, propBg.phase, propBg.hydrating]);

  // "Set Up Characters" stops here — items/backgrounds are done, and frame
  // images / video generation stay manual from the Stage 3 hub. "Generate
  // Video Directly" keeps going into frame generation.
  useEffect(() => {
    if (step !== "propbg" || propBg.phase !== "done") return;
    if (mode === "character-setup") {
      setStep(episodes.totalEpisodes > 1 ? "episodes" : "done");
    } else if (mode === "direct-video") {
      setStep("frames");
    }
  }, [step, propBg.phase, mode, episodes.totalEpisodes]);

  // ── Step 6: frame images (direct-video only) ────────────────────────────────
  useEffect(() => {
    if (step !== "frames" || framesStartedRef.current || frames.hydrating) return;
    if (!frames.items.some((it) => it.status === "pending")) {
      // Nothing to generate (e.g. an empty storyboard) — nothing to wait for.
      setStep(episodes.totalEpisodes > 1 ? "episodes" : "done");
      return;
    }
    framesStartedRef.current = true;
    void frames.generateFrames();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, frames.hydrating, frames.items]);

  useEffect(() => {
    if (step === "frames" && frames.phase === "done") {
      setStep(episodes.totalEpisodes > 1 ? "episodes" : "done");
    }
  }, [step, frames.phase, episodes.totalEpisodes]);

  // ── Step 6b: episodes 2..N (multi-episode only) ─────────────────────────────
  // Episode 1 (part 0) has been through the whole chain above; the remaining
  // episodes only need adaptation + storyboard, one after another.
  useEffect(() => {
    if (step !== "episodes" || episodesStartedRef.current) return;
    episodesStartedRef.current = true;
    episodes.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  useEffect(() => {
    if (step === "episodes" && episodes.phase === "done") setStep("done");
  }, [step, episodes.phase]);

  // ── Step 7: land on the mode's final stage — generation itself stays manual ─
  // "character-setup" finishes after propbg (see above) and lands back on the
  // Character Hub (Stage 3); "direct-video" finishes after frames and lands on
  // Stage 8 (Video Gen).
  useEffect(() => {
    if (step !== "done") return;
    void setCurrentStage(mode === "character-setup" ? 3 : 8);
  }, [step, mode, setCurrentStage]);

  // ── Error attribution: which step is currently failing ─────────────────────
  const errorStep: Exclude<PipelineStep, "done"> | null =
    step === "episodes"
      ? episodes.phase === "error"
        ? "episodes"
        : null
      : ingest.phase === "error"
      ? "ingest"
      : adaptation.phase === "error"
        ? "adaptation"
        : design.phase === "error"
          ? "design"
          : storyboard.phase === "error"
            ? "storyboard"
            : propBg.phase === "error"
              ? "propbg"
              : frames.phase === "error"
                ? "frames"
                : null;

  const errorMessage =
    errorStep === "episodes"
      ? `${episodes.error ?? ""} (${episodes.currentEpisode}/${episodes.totalEpisodes})`
      : errorStep === "ingest"
      ? ingest.error
      : errorStep === "adaptation"
        ? adaptation.error
        : errorStep === "design"
          ? design.error
          : errorStep === "storyboard"
            ? storyboard.error
            : errorStep === "propbg"
              ? propBg.error
              : errorStep === "frames"
                ? frames.error
                : null;

  const handleStopClick = () => {
    if (stopping) return;
    setStopping(true);
    setCancelledAdaptation(true);
    if (step === "episodes") {
      void episodes.cancel().finally(() => setStopping(false));
      return;
    }
    void adaptation.cancel().finally(() => setStopping(false));
  };

  const handleRetry = () => {
    setCancelledAdaptation(false);
    if (errorStep === "episodes") {
      episodes.retry();
      return;
    }
    if (errorStep === "ingest") {
      // A failure this early (upload → glossary → ID conversion → split) is
      // usually the staged text itself, not a transient error — re-running
      // the exact same text just fails the exact same way. Send the worker
      // back to re-enter the manuscript instead of blind-resubmitting it.
      if (currentProjectId) {
        try {
          sessionStorage.removeItem(`mithril_quickstart_text_${currentProjectId}`);
        } catch {
          // Non-fatal — the stale entry just lingers until overwritten.
        }
      }
      router.push("/");
      return;
    }
    if (errorStep === "adaptation") {
      adaptation.reset();
      adaptationStartedRef.current = false;
      void adaptation.run();
      adaptationStartedRef.current = true;
      return;
    }
    if (errorStep === "design") {
      design.reset();
      designStartedRef.current = false;
      void design.selectStyleAndRun(resolvedStyleId, {
        skipAutoGenerate: mode === "character-setup",
      });
      designStartedRef.current = true;
      return;
    }
    if (errorStep === "storyboard") {
      storyboard.reset();
      storyboardStartedRef.current = false;
      void storyboard.run();
      storyboardStartedRef.current = true;
      return;
    }
    if (errorStep === "propbg") {
      // No startedRef for this stage — the effect above (gated on
      // propBg.phase === "idle") is the sole launcher, so reset() alone
      // is enough to re-trigger it without a duplicate run.
      propBg.reset();
      return;
    }
    if (errorStep === "frames") {
      frames.reset();
      framesStartedRef.current = false;
      void frames.generateFrames();
      framesStartedRef.current = true;
      return;
    }
  };

  // "아니요" — the worker wants changes. Mock mode has no real revision logic
  // (per the worker's own instruction: same fixed adaptation is fine), so this
  // just re-runs adaptation and loops back to the question.
  const handleRetryAdaptation = () => {
    adaptation.reset();
    adaptationStartedRef.current = false;
    void adaptation.run();
    adaptationStartedRef.current = true;
    setFeedbackText("");
    setApprovalStep("question");
  };

  const multiEpisode = episodes.totalEpisodes > 1;
  const baseStepOrder = mode === "direct-video" ? DIRECT_VIDEO_STEP_ORDER : CHARACTER_SETUP_STEP_ORDER;
  const stepOrder: PipelineStep[] = multiEpisode ? [...baseStepOrder, "episodes"] : baseStepOrder;
  const stepIndex = stepOrder.indexOf(step);
  // Adaptation finished but the worker hasn't pressed Next yet — the landing
  // spot choice (character-setup vs direct-video) comes after this pause now.
  const adaptationAwaitingNext = step === "adaptation" && adaptation.phase === "done" && !showChoice;
  const episodeProgressLabel =
    step === "episodes" && episodes.currentEpisode > 0
      ? `${interpolate(
          t("mithril_quickstart_episode_progress" as TranslationKey) || "Episode {current}/{total} in progress",
          { current: String(episodes.currentEpisode), total: String(episodes.totalEpisodes) },
        )}${episodes.stage ? ` · ${t(STEP_ERROR_LABEL_KEYS[episodes.stage])}` : ""}`
      : null;
  const statusLabel =
    episodeProgressLabel
      ? episodeProgressLabel
      : step === "ingest" && ingest.phase === "uploading"
      ? t("mithril_quickstart_status_uploading")
      : step === "ingest" && ingest.phase === "converting"
        ? t("mithril_quickstart_status_converting")
        : step === "ingest" && ingest.phase === "splitting"
          ? t("mithril_quickstart_status_splitting")
          : t(STEP_LABEL_KEYS[step]);

  // No story text yet (a project made from the "New project" wizard, or the staged copy is gone): ask for it
  // here, chat-style, then carry on with the automatic ingest → adaptation → design → storyboard run.
  if (missingStagedText) {
    const stageStory = (numParts?: number): boolean => {
      const text = storyDraft.trim();
      if (!text || !currentProjectId) return false;
      try {
        sessionStorage.setItem(
          `mithril_quickstart_text_${currentProjectId}`,
          JSON.stringify({ text, fileName: storyFileName || "Story text", numParts, uploadType: storyUploadType })
        );
      } catch (error) {
        console.error("Failed to stage the story text:", error);
        return false;
      }
      setMissingStagedText(false);
      setStagedTextVersion((v) => v + 1);
      return true;
    };
    const submitStory = () => {
      if (!storyDraft.trim()) return;
      if (asksStorySettings) {
        setStorySettingsError(null);
        setStorySettingsOpen(true);
        return;
      }
      stageStory();
    };
    // Story-settings popup confirmed: save the settings first (the adaptation reads
    // them from the context), then hand the story to ingest with the episode count.
    const confirmStorySettings = async () => {
      if (!storySettings.genre) return;
      const numParts = storyUploadType === "novel" ? storySettings.episodeCount : 1;
      setSavingStorySettings(true);
      setStorySettingsError(null);
      try {
        await setPipelineSettings(
          storySettingsPatch(storySettings, storyUploadType === "novel" ? numParts : undefined),
        );
      } catch (error) {
        console.error("Failed to save the story settings:", error);
        setStorySettingsError(t("mithril_home_error_project_create"));
        setSavingStorySettings(false);
        return;
      }
      setSavingStorySettings(false);
      if (stageStory(numParts)) setStorySettingsOpen(false);
    };
    const readFile = (file: File | undefined) => {
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const text = typeof reader.result === "string" ? reader.result : "";
        if (text) {
          setStoryDraft(text);
          setStoryFileName(file.name);
        }
      };
      reader.readAsText(file);
    };
    return (
      <div className="relative min-h-screen bg-canvas font-ui text-ink flex items-center justify-center px-6 pb-12 pt-24">
        <QuickstartGlow />
        <QuickstartTopBar phase="input" />
        <div className="relative w-full max-w-2xl flex flex-col gap-4">
          <div className="text-center">
            <h1 className="text-[22px] font-semibold mb-2">{t("mithril_quickstart_story_title")}</h1>
            <p className="text-[13px] text-white/50">{t("mithril_quickstart_story_body")}</p>
          </div>
          <div className="rounded-2xl border border-white/[0.14] bg-white/[0.03] p-3">
            <textarea
              value={storyDraft}
              onChange={(e) => {
                setStoryDraft(e.target.value);
                setStoryFileName("");
              }}
              rows={10}
              placeholder={t("mithril_quickstart_story_placeholder")}
              className="w-full resize-none bg-transparent px-2 py-1 text-[14px] text-white placeholder:text-white/30 outline-none"
            />
            <div className="mt-2 flex items-center justify-between gap-3">
              <div className="flex min-w-0 items-center gap-2">
                <input
                  ref={storyFileInputRef}
                  type="file"
                  accept=".txt,text/plain"
                  className="hidden"
                  onChange={(e) => {
                    readFile(e.target.files?.[0]);
                    e.target.value = "";
                  }}
                />
                <button
                  type="button"
                  onClick={() => storyFileInputRef.current?.click()}
                  className="flex items-center gap-1.5 rounded-lg border border-white/[0.14] px-3 py-1.5 text-[12px] text-white/70 hover:text-white"
                >
                  <Upload size={14} />
                  {t("mithril_quickstart_story_upload")}
                </button>
                {storyFileName && <span className="truncate text-[12px] text-white/50">{storyFileName}</span>}
              </div>
              <button
                type="button"
                onClick={submitStory}
                disabled={!storyDraft.trim()}
                className="rounded-full bg-brand-gradient px-5 py-2 text-[13px] font-semibold text-white shadow-glow hover:brightness-110 disabled:opacity-40"
              >
                {t("mithril_quickstart_story_start")}
              </button>
            </div>
          </div>
          <p className="text-center text-[12px] text-white/30">{t("mithril_quickstart_story_hint")}</p>
        </div>

        <AnimatePresence>
          {storySettingsOpen && (
            <SettingsDialog
              title={t("mithril_quickstart_story_settings_title")}
              subtitle={t("mithril_quickstart_story_settings_subtitle")}
              saving={savingStorySettings}
              error={storySettingsError}
              onSubmit={() => void confirmStorySettings()}
              onCancel={() => setStorySettingsOpen(false)}
              canSubmit={storySettings.genre !== null}
            >
              <StorySettingsFields
                value={storySettings}
                onChange={setStorySettings}
                showEpisodeCount={storyUploadType === "novel"}
                uploadType={storyUploadType}
                onUploadTypeChange={setStoryUploadType}
              />
            </SettingsDialog>
          )}
        </AnimatePresence>
      </div>
    );
  }

  // ── Choice screen — shown after adaptation finishes and the worker presses Next ──
  if (showChoice && !mode) {
    return (
      <div className="relative min-h-screen bg-canvas font-ui text-ink flex items-center justify-center px-6 pb-12 pt-24">
        <QuickstartGlow />
        <QuickstartTopBar phase="analyze" />
        <div className="relative w-full max-w-4xl text-center">
          <h1 className="text-[22px] font-semibold mb-2">{t("mithril_quickstart_choice_heading")}</h1>
          <p className="text-[13px] text-white/50 mb-8">{t("mithril_quickstart_choice_subheading")}</p>
          <div className="flex flex-wrap justify-center gap-4 text-left">
            <button
              type="button"
              onClick={() => setMode("character-setup")}
              className="group w-[380px] rounded-xl border border-white/[0.14] hover:border-brand-strong/50 bg-surface/60 hover:bg-brand/[0.08] hover:-translate-y-1 hover:shadow-[0_30px_60px_-30px_rgb(var(--m-brand)/0.7)] transition-colors duration-150 overflow-hidden flex flex-col"
            >
              <div className="w-full aspect-[4/3] bg-black/40 overflow-hidden">
                <img
                  src="/images/quickstart-character-sheet-preview.png"
                  alt=""
                  className="w-full h-full object-cover"
                />
              </div>
              <div className="p-7 text-left">
                <p className="text-[16px] font-semibold text-white mb-1.5">{t("mithril_quickstart_choice_character_title")}</p>
                <p className="text-[13px] text-white/50 leading-[1.5]">{t("mithril_quickstart_choice_character_desc")}</p>
              </div>
            </button>
            <button
              type="button"
              onClick={() => setMode("direct-video")}
              className="group w-[380px] rounded-xl border border-white/[0.14] hover:border-brand-strong/50 bg-surface/60 hover:bg-brand/[0.08] hover:-translate-y-1 hover:shadow-[0_30px_60px_-30px_rgb(var(--m-brand)/0.7)] transition-colors duration-150 overflow-hidden flex flex-col"
            >
              <div className="w-full aspect-[4/3] bg-black/40 overflow-hidden">
                <video
                  src="/images/quickstart-direct-video-preview.mp4"
                  className="w-full h-full object-cover"
                  autoPlay
                  muted
                  loop
                  playsInline
                />
              </div>
              <div className="p-7 text-left">
                <p className="text-[16px] font-semibold text-white mb-1.5">{t("mithril_quickstart_choice_video_title")}</p>
                <p className="text-[13px] text-white/50 leading-[1.5]">{t("mithril_quickstart_choice_video_desc")}</p>
              </div>
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="relative min-h-screen bg-canvas font-ui text-ink flex items-center justify-center px-6 pb-16 pt-24">
      <QuickstartGlow />
      <QuickstartTopBar phase={phaseOf(step)} />
      <div className={`w-full flex flex-col items-center gap-5 text-center ${adaptationAwaitingNext ? "max-w-xl" : "max-w-md"}`}>
        {errorStep ? (
          <>
            {(errorStep === "adaptation" || errorStep === "episodes") && cancelledAdaptation ? (
              <>
                <div className="w-12 h-12 rounded-full bg-white/[0.06] flex items-center justify-center">
                  <Square className="text-white/60" size={18} fill="currentColor" stroke="none" />
                </div>
                <p className="text-[15px] font-semibold text-white mb-1">
                  {interpolate(t("mithril_quickstart_stopped_step"), { step: t(STEP_ERROR_LABEL_KEYS[errorStep]) })}
                </p>
              </>
            ) : (
              <>
                <div className="w-12 h-12 rounded-full bg-red-500/10 flex items-center justify-center">
                  <AlertTriangle className="text-red-400" size={22} />
                </div>
                <div>
                  <p className="text-[15px] font-semibold text-white mb-1">
                    {interpolate(t("mithril_quickstart_error_step_failed"), { step: t(STEP_ERROR_LABEL_KEYS[errorStep]) })}
                  </p>
                  <p className="text-[13px] text-white/50">{errorMessage || t("mithril_quickstart_error_unknown")}</p>
                </div>
              </>
            )}
            <div className="flex items-center gap-3 mt-2">
              <button
                onClick={handleRetry}
                className="px-5 py-2 rounded-lg bg-brand-gradient shadow-glow hover:brightness-110 text-white text-[13px] font-semibold transition-colors"
              >
                {t("mithril_quickstart_retry")}
              </button>
              <a
                href="/"
                className="flex items-center gap-1.5 px-5 py-2 rounded-lg border border-white/10 text-white/60 hover:text-white hover:border-white/20 text-[13px] transition-colors"
              >
                <ArrowLeft size={14} /> {t("mithril_quickstart_go_home")}
              </a>
            </div>
          </>
        ) : adaptationAwaitingNext ? (
          <div className="w-full text-left">
            <style>{`
              @keyframes qc-pop-in { from { opacity: 0; transform: scale(0.6); } to { opacity: 1; transform: scale(1); } }
              @keyframes qc-fade-up { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
            `}</style>
            <div className="rounded-2xl border border-white/[0.14] bg-surface/80 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)]">
              <button
                type="button"
                aria-expanded={summaryExpanded}
                onClick={() => setSummaryExpanded((v) => !v)}
                className="w-full flex items-center gap-2 px-5 py-3.5 border-b border-white/[0.08] text-left"
              >
                <div
                  className="w-6 h-6 rounded-full bg-brand/15 flex items-center justify-center flex-shrink-0 overflow-hidden"
                  style={{ animation: "qc-pop-in 300ms cubic-bezier(0.23,1,0.32,1) both" }}
                >
                  <ThinkingOrb state="breathing" size={20} theme="dark" />
                </div>
                <span className="text-[14px] font-semibold text-white flex-1">Mithril</span>
                <svg
                  className="w-3.5 h-3.5 text-white/40 transition-transform duration-300"
                  style={{ transform: summaryExpanded ? "rotate(180deg)" : "rotate(0)" }}
                  viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2}
                >
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 9l6 6 6-6" />
                </svg>
              </button>
              <div
                className="grid transition-[grid-template-rows,opacity] duration-300 ease-out"
                style={{ gridTemplateRows: summaryExpanded ? "1fr" : "0fr", opacity: summaryExpanded ? 1 : 0 }}
              >
                <div className="overflow-hidden">
                  <div className="px-5 py-4 flex flex-col gap-3">
                    <p className="text-[14px] text-white/80" style={{ animation: "qc-fade-up 320ms cubic-bezier(0.23,1,0.32,1) both" }}>
                      {t("mithril_quickstart_chat_adaptation_intro")}
                    </p>
                    {adaptation.result && (
                      <ReadingContext.Provider value={summaryReading}>
                      <div className="flex flex-col gap-2.5 text-[13px]">
                        {[
                          { label: t("mithril_quickstart_chat_genre"), value: adaptation.result.genre },
                          { label: t("mithril_quickstart_chat_duration"), value: adaptation.result.estimatedTotalDuration },
                          { label: t("mithril_quickstart_chat_characters"), value: adaptation.result.characterSummary.join(", ") },
                          { label: t("mithril_quickstart_chat_scenes"), value: adaptation.result.adaptedScenes.map((s) => s.sceneTitle).join(" · ") },
                          ...(adaptation.result.adaptationNotes
                            ? [{ label: t("mithril_quickstart_chat_notes"), value: adaptation.result.adaptationNotes, muted: true }]
                            : []),
                        ].map((row, i) => (
                          <div
                            key={row.label}
                            className="flex gap-2"
                            style={{ animation: `qc-fade-up 320ms cubic-bezier(0.23,1,0.32,1) ${80 + i * 90}ms both` }}
                          >
                            <span className="text-white/40 w-20 flex-shrink-0">{row.label}</span>
                            <span className={row.muted ? "text-white/60" : "text-white/80"}>
                              <ReadingText text={String(row.value ?? "")} />
                            </span>
                          </div>
                        ))}
                      </div>
                      </ReadingContext.Provider>
                    )}
                    {adaptation.result && (
                      <AdaptationCoverageNotice
                        coverage={adaptation.result.coverage}
                        projectType={currentProject?.projectType}
                        surface="onDark"
                      />
                    )}
                  </div>
                </div>
              </div>
            </div>

            {approvalStep === "question" && (
              <div className="mt-5 flex flex-col items-center gap-3">
                <p className="text-[14px] text-white/70">{t("mithril_quickstart_chat_approve_question")}</p>
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => setShowChoice(true)}
                    className="px-6 py-2 rounded-lg bg-brand-gradient shadow-glow hover:brightness-110 text-white text-[13px] font-semibold transition-colors"
                  >
                    {t("mithril_quickstart_chat_proceed")}
                  </button>
                  <button
                    onClick={() => setApprovalStep("revising")}
                    className="px-6 py-2 rounded-lg border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[13px] font-medium transition-colors"
                  >
                    {t("mithril_quickstart_chat_revise")}
                  </button>
                </div>
              </div>
            )}

            {approvalStep === "revising" && (
              <div className="mt-5 flex flex-col gap-3">
                <textarea
                  value={feedbackText}
                  onChange={(e) => setFeedbackText(e.target.value)}
                  placeholder={t("mithril_quickstart_chat_feedback_placeholder")}
                  rows={2}
                  className="w-full resize-none rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[13px] text-white placeholder:text-white/25 outline-none focus:border-brand-strong/60 focus:ring-0"
                />
                <div className="flex items-center gap-3 self-center">
                  <button
                    onClick={handleRetryAdaptation}
                    className="px-6 py-2 rounded-lg bg-brand-gradient shadow-glow hover:brightness-110 text-white text-[13px] font-semibold transition-colors"
                  >
                    {t("mithril_quickstart_chat_revise_submit")}
                  </button>
                  <button
                    onClick={() => setApprovalStep("question")}
                    className="px-5 py-2 rounded-lg border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[13px] transition-colors"
                  >
                    {t("mithril_home_cancel")}
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : step === "adaptation" ? (
          <>
          <AgentThinking
            label={t(STEP_LABEL_KEYS.adaptation)}
            description={t("mithril_quickstart_footer_wait")}
          />
          {adaptation.phase === "running" && (
            <button
              type="button"
              onClick={handleStopClick}
              disabled={stopping}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.18] bg-white/[0.06] px-4 py-2 text-[13px] font-semibold text-white/85 transition-colors hover:bg-white/[0.12] disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Square size={11} fill="currentColor" stroke="none" className="flex-shrink-0" />
              {stopping ? t("mithril_quickstart_stopping" as TranslationKey) : t("bgsheet_stop")}
            </button>
          )}
          </>
        ) : (
          <>
            <PipelineProgress
              steps={stepOrder.map((s) => t(STEP_LABEL_KEYS[s]))}
              currentIndex={stepIndex >= 0 ? stepIndex : stepOrder.length}
              currentLabel={statusLabel}
              detail={
                step === "ingest" && ingest.phase === "converting" && ingest.progress && ingest.progress.totalChunks > 0
                  ? `${ingest.progress.completedChunks} / ${ingest.progress.totalChunks} chunks`
                  : undefined
              }
            />
            <p className="text-[13px] text-white/40 mt-1">{t("mithril_quickstart_footer_wait")}</p>
            {step === "episodes" && episodes.phase === "running" && (
              <button
                type="button"
                onClick={handleStopClick}
                disabled={stopping}
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.18] bg-white/[0.06] px-4 py-2 text-[13px] font-semibold text-white/85 transition-colors hover:bg-white/[0.12] disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Square size={11} fill="currentColor" stroke="none" className="flex-shrink-0" />
                {stopping ? t("mithril_quickstart_stopping" as TranslationKey) : t("bgsheet_stop")}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}

export default function QuickstartIngest() {
  return (
    <CostProvider>
      <StageSidebarProvider>
        <MithrilProvider>
          <QuickstartIngestContent />
          <LegacyFantasyGenrePrompt />
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}
