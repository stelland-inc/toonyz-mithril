"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { Loader2, AlertTriangle, ArrowLeft, CheckCircle2 } from "lucide-react";
import { CostProvider } from "../CostContext";
import { StageSidebarProvider } from "../StageSidebarContext";
import { MithrilProvider, useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useGuidedIngest } from "./hooks/useGuidedIngest";
import { useGuidedAdaptation } from "./hooks/useGuidedAdaptation";
import { useGuidedDesign } from "./hooks/useGuidedDesign";
import { useGuidedStoryboard } from "./hooks/useGuidedStoryboard";
import { useGuidedPropBgDesign } from "./hooks/useGuidedPropBgDesign";
import { useGuidedFrames } from "./hooks/useGuidedFrames";
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, type GuidedStyleId } from "./styleConfig";
import { savePipelineSettings } from "../services/firestore/pipelineSettings";
import { updateProject } from "../services/firestore/projects";
import { ASPECT_RATIOS } from "../VideoGenerator/types";
import type { AspectRatio } from "../VideoGenerator/providers/types";
import { ALL_STYLE_IDS, getStyleEntry } from "@/lib/ai/directing-style";

// Mirrors the homepage/QuickstartChatBox quickstart popup's option lists —
// same fields, now asked here (after the worker approves the adaptation)
// instead of before the project even exists.
const QUICKSTART_DURATIONS = [
  { value: "30s", labelKey: "mithril_home_duration_30s" },
  { value: "60s", labelKey: "mithril_home_duration_60s" },
  { value: "90s", labelKey: "mithril_home_duration_90s" },
] as const;

const MODEL_OPTIONS = [
  { value: "seedance", label: "Seedance 2.5" },
  { value: "veo3", label: "Veo 3" },
] as const;

const GENRE_OPTIONS = [
  { value: "fantasy", labelKey: "charsheet_genre_fantasy" },
  { value: "sci-fi", labelKey: "charsheet_genre_scifi" },
  { value: "romance", labelKey: "charsheet_genre_romance" },
  { value: "action", labelKey: "charsheet_genre_action" },
  { value: "slice-of-life", labelKey: "charsheet_genre_slice_of_life" },
  { value: "horror", labelKey: "charsheet_genre_horror" },
  { value: "mystery", labelKey: "charsheet_genre_mystery" },
  { value: "isekai", labelKey: "charsheet_genre_isekai" },
] as const;

const DEFAULT_EPISODE_COUNT = 8;

/**
 * Headless bridge for the homepage / "New Project → Trailer" quick-start flow:
 * the project + pipeline settings already exist in Firestore, and the original
 * text is staged in sessionStorage under `mithril_quickstart_text_{projectId}`.
 *
 * Before running anything, it asks the user to choose a landing spot (mirrors
 * the homepage's Trailer/Series intro card pattern):
 *   - "Set Up Characters"    → ingest → adaptation → design, then lands on
 *                              Stage 3 (Character Sheet); Prop/BG are reachable
 *                              from there via the stage's own hub sidebar.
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
  | "done";

const DIRECT_VIDEO_STEP_ORDER: PipelineStep[] = [
  "ingest",
  "adaptation",
  "design",
  "storyboard",
  "propbg",
  "frames",
];

const CHARACTER_SETUP_STEP_ORDER: PipelineStep[] = ["ingest", "adaptation", "design"];

const STEP_LABEL_KEYS: Record<PipelineStep, TranslationKey> = {
  ingest: "mithril_quickstart_step_ingest",
  adaptation: "mithril_quickstart_step_adaptation",
  design: "mithril_quickstart_step_design",
  storyboard: "mithril_quickstart_step_storyboard",
  propbg: "mithril_quickstart_step_propbg",
  frames: "mithril_quickstart_step_frames",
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
};

// Fixed top-left bar: Mithril logo (→ home) + a back arrow (→ previous page)
// shown on every screen this headless bridge renders, so the worker is never
// stuck without a way out of the quick-start flow.
function QuickstartTopBar() {
  const router = useRouter();
  return (
    <div className="fixed top-6 left-6 z-20 flex items-center gap-4">
      <button
        onClick={() => router.back()}
        className="flex items-center justify-center w-8 h-8 rounded-full text-white/60 hover:text-white hover:bg-white/10 transition-colors"
        title="이전으로"
        aria-label="이전으로"
      >
        <ArrowLeft size={16} />
      </button>
      <Link href="/" className="opacity-90 hover:opacity-100 transition-opacity">
        <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
      </Link>
    </div>
  );
}

function QuickstartIngestContent() {
  const { currentProjectId, setCurrentStage } = useMithril();
  const { currentProject } = useProject();
  const { t } = useLanguage();

  const ingest = useGuidedIngest();
  const adaptation = useGuidedAdaptation();
  const design = useGuidedDesign();
  const storyboard = useGuidedStoryboard();
  const propBg = useGuidedPropBgDesign();
  const frames = useGuidedFrames();

  // Ingest → adaptation now run immediately on load (chat-style auto progress);
  // the landing-spot choice only appears once adaptation finishes, the worker
  // approves it via the yes/no question below, and fills in the settings
  // popup — see approvalStep/showChoice below.
  const [mode, setMode] = useState<ChoiceMode | null>(null);
  const [showChoice, setShowChoice] = useState(false);
  const [step, setStep] = useState<PipelineStep>("ingest");

  // ── Chat-style adaptation approval (question → revise loop → settings) ────
  const [approvalStep, setApprovalStep] = useState<"question" | "revising" | "settings">("question");
  const [feedbackText, setFeedbackText] = useState("");

  // ── Settings popup fields (asked only after the worker approves the
  // adaptation) — same fields the old QuickstartChatBox/homepage popup asked
  // before creating the project. ──────────────────────────────────────────
  const [genre, setGenre] = useState<typeof GENRE_OPTIONS[number]["value"] | null>(null);
  const [selectedModel, setSelectedModel] = useState<typeof MODEL_OPTIONS[number]["value"]>(MODEL_OPTIONS[0].value);
  const [targetDuration, setTargetDuration] = useState<typeof QUICKSTART_DURATIONS[number]["value"]>(QUICKSTART_DURATIONS[0].value);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("16:9");
  const [aspectPreview, setAspectPreview] = useState<AspectRatio | null>(null);
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(undefined);
  const [visualStyleId, setVisualStyleId] = useState<GuidedStyleId | undefined>(undefined);
  const visualStylePackOptions = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack);
  const [episodeCount, setEpisodeCount] = useState(DEFAULT_EPISODE_COUNT);
  const [episodeCountInput, setEpisodeCountInput] = useState(String(DEFAULT_EPISODE_COUNT));
  const [customInstruction, setCustomInstruction] = useState("");
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  // The staged text (written before navigating here) can legitimately be gone —
  // a different tab, a cleared session, or a quota guard refusing to write it.
  // Surface that as a recoverable error instead of leaving the spinner running.
  const [missingStagedText, setMissingStagedText] = useState(false);

  const ingestStartedRef = useRef(false);
  const textRef = useRef<{ text: string; fileName: string } | null>(null);
  const adaptationStartedRef = useRef(false);
  const designStartedRef = useRef(false);
  const storyboardStartedRef = useRef(false);
  const framesStartedRef = useRef(false);

  // The visual/character style chosen in the quick-start settings (or a sane
  // default when left unset) — same registry as the guided Style & Design step.
  const resolvedStyleId = currentProject?.styleId ?? GUIDED_STYLE_ORDER[0];

  // ── Step 1: ingest (upload → glossary → ID conversion → story split) ──────
  // Runs immediately on load — the landing-spot choice comes after adaptation
  // now, not before ingest.
  useEffect(() => {
    if (!currentProjectId || ingestStartedRef.current) return;
    const key = `mithril_quickstart_text_${currentProjectId}`;
    let staged: { text: string; fileName: string } | null = null;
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
    textRef.current = staged;
    ingestStartedRef.current = true;
    void ingest.run(staged.text, { fileName: staged.fileName });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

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
    void design.selectStyleAndRun(resolvedStyleId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, design.hydrating]);

  // "Set Up Characters" stops here — Stage 3 has its own hub sidebar to reach
  // Prop (Items) / BG (Background). "Generate Video Directly" keeps going.
  useEffect(() => {
    if (step !== "design" || design.phase !== "done") return;
    if (mode === "character-setup") {
      void setCurrentStage(3);
    } else if (mode === "direct-video") {
      setStep("storyboard");
    }
  }, [step, design.phase, mode, setCurrentStage]);

  // ── Step 4: storyboard (direct-video only) ─────────────────────────────────
  useEffect(() => {
    if (step !== "storyboard" || storyboardStartedRef.current) return;
    storyboardStartedRef.current = true;
    void storyboard.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  useEffect(() => {
    if (step === "storyboard" && storyboard.phase === "done") setStep("propbg");
  }, [step, storyboard.phase]);

  // ── Step 5: prop & background design (direct-video only) ───────────────────
  useEffect(() => {
    if (step !== "propbg" || propBg.phase !== "idle" || propBg.hydrating) return;
    void propBg.run();
  }, [step, propBg.phase, propBg.hydrating]);

  useEffect(() => {
    if (step === "propbg" && propBg.phase === "done") setStep("frames");
  }, [step, propBg.phase]);

  // ── Step 6: frame images (direct-video only) ────────────────────────────────
  useEffect(() => {
    if (step !== "frames" || framesStartedRef.current || frames.hydrating) return;
    if (!frames.items.some((it) => it.status === "pending")) {
      // Nothing to generate (e.g. an empty storyboard) — nothing to wait for.
      setStep("done");
      return;
    }
    framesStartedRef.current = true;
    void frames.generateFrames();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, frames.hydrating, frames.items]);

  useEffect(() => {
    if (step === "frames" && frames.phase === "done") setStep("done");
  }, [step, frames.phase]);

  // ── Step 7: land on Stage 8 (Video Gen) — generation itself stays manual ────
  useEffect(() => {
    if (step !== "done") return;
    void setCurrentStage(8);
  }, [step, setCurrentStage]);

  // ── Error attribution: which step is currently failing ─────────────────────
  const errorStep: Exclude<PipelineStep, "done"> | null =
    ingest.phase === "error"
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
    errorStep === "ingest"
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

  const handleRetry = () => {
    if (errorStep === "ingest") {
      ingest.reset();
      ingestStartedRef.current = false;
      if (textRef.current) {
        ingestStartedRef.current = true;
        void ingest.run(textRef.current.text, { fileName: textRef.current.fileName });
      }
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
      void design.selectStyleAndRun(resolvedStyleId);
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

  // "예" on the settings popup — persists the same fields the old pre-project
  // quickstart popup asked for, then reveals the character/video choice.
  const handleSettingsSubmit = async () => {
    if (!currentProjectId) return;
    setSettingsError(null);
    setSavingSettings(true);
    try {
      await savePipelineSettings(currentProjectId, {
        targetDuration,
        videoProvider: selectedModel,
        aspectRatio,
        ...(currentProject?.projectType === "text-to-video" ? { episodeCount } : {}),
        ...(genre ? { genreHint: genre } : {}),
        ...(customInstruction.trim() ? { customInstruction: customInstruction.trim() } : {}),
      });
      if (selectedStyleId) {
        await updateProject(currentProjectId, { styleId: selectedStyleId });
      } else if (visualStyleId) {
        await updateProject(currentProjectId, { styleId: visualStyleId });
      }
      setShowChoice(true);
    } catch (err) {
      console.error("Failed to save quickstart settings:", err);
      setSettingsError(t("mithril_home_error_project_create"));
    } finally {
      setSavingSettings(false);
    }
  };

  const stepOrder = mode === "direct-video" ? DIRECT_VIDEO_STEP_ORDER : CHARACTER_SETUP_STEP_ORDER;
  const stepIndex = stepOrder.indexOf(step);
  // Adaptation finished but the worker hasn't pressed Next yet — the landing
  // spot choice (character-setup vs direct-video) comes after this pause now.
  const adaptationAwaitingNext = step === "adaptation" && adaptation.phase === "done" && !showChoice;
  const statusLabel =
    step === "ingest" && ingest.phase === "uploading"
      ? t("mithril_quickstart_status_uploading")
      : step === "ingest" && ingest.phase === "converting"
        ? t("mithril_quickstart_status_converting")
        : step === "ingest" && ingest.phase === "splitting"
          ? t("mithril_quickstart_status_splitting")
          : t(STEP_LABEL_KEYS[step]);

  if (missingStagedText) {
    return (
      <div className="min-h-screen bg-[#0A0A0A] text-white flex items-center justify-center px-6">
        <QuickstartTopBar />
        <div className="w-full max-w-md flex flex-col items-center gap-5 text-center">
          <div className="w-12 h-12 rounded-full bg-red-500/10 flex items-center justify-center">
            <AlertTriangle className="text-red-400" size={22} />
          </div>
          <div>
            <p className="text-[15px] font-semibold text-white mb-1">{t("mithril_quickstart_missing_text_title")}</p>
            <p className="text-[13px] text-white/50">{t("mithril_quickstart_missing_text_body")}</p>
          </div>
          <a
            href="/"
            className="flex items-center gap-1.5 px-5 py-2 rounded-lg border border-white/10 text-white/60 hover:text-white hover:border-white/20 text-[13px] transition-colors"
          >
            <ArrowLeft size={14} /> {t("mithril_quickstart_go_home")}
          </a>
        </div>
      </div>
    );
  }

  // ── Choice screen — shown after adaptation finishes and the worker presses Next ──
  if (showChoice && !mode) {
    return (
      <div className="min-h-screen bg-[#0A0A0A] text-white flex items-center justify-center px-6">
        <QuickstartTopBar />
        <div className="w-full max-w-4xl text-center">
          <h1 className="text-[22px] font-semibold mb-2">{t("mithril_quickstart_choice_heading")}</h1>
          <p className="text-[13px] text-white/50 mb-8">{t("mithril_quickstart_choice_subheading")}</p>
          <div className="flex flex-wrap justify-center gap-4 text-left">
            <button
              type="button"
              onClick={() => setMode("character-setup")}
              className="group w-[380px] rounded-xl border border-white/[0.14] hover:border-[#619CD1]/60 bg-white/[0.02] hover:bg-[#619CD1]/[0.06] transition-colors duration-150 overflow-hidden flex flex-col"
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
              className="group w-[380px] rounded-xl border border-white/[0.14] hover:border-[#619CD1]/60 bg-white/[0.02] hover:bg-[#619CD1]/[0.06] transition-colors duration-150 overflow-hidden flex flex-col"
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
    <>
    <div className="min-h-screen bg-[#0A0A0A] text-white flex items-center justify-center px-6 py-16">
      <QuickstartTopBar />
      <div className={`w-full flex flex-col items-center gap-5 text-center ${adaptationAwaitingNext ? "max-w-xl" : "max-w-md"}`}>
        {errorStep ? (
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
            <div className="flex items-center gap-3 mt-2">
              <button
                onClick={handleRetry}
                className="px-5 py-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[13px] font-semibold transition-colors"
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
            <div className="rounded-2xl border border-white/[0.14] bg-[#0E0E0E]/90 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)]">
              <div className="flex items-center gap-2 px-5 py-3.5 border-b border-white/[0.08]">
                <div className="w-6 h-6 rounded-full bg-[#619CD1]/15 flex items-center justify-center flex-shrink-0">
                  <CheckCircle2 className="text-[#619CD1]" size={13} />
                </div>
                <span className="text-[14px] font-semibold text-white">{t("mithril_quickstart_chat_assistant_label")}</span>
              </div>
              <div className="px-5 py-4 flex flex-col gap-3">
                <p className="text-[14px] text-white/80">{t("mithril_quickstart_chat_adaptation_intro")}</p>
                {adaptation.result && (
                  <div className="flex flex-col gap-2.5 text-[13px]">
                    <div className="flex gap-2">
                      <span className="text-white/40 w-20 flex-shrink-0">{t("mithril_quickstart_chat_genre")}</span>
                      <span className="text-white/80">{adaptation.result.genre}</span>
                    </div>
                    <div className="flex gap-2">
                      <span className="text-white/40 w-20 flex-shrink-0">{t("mithril_quickstart_chat_duration")}</span>
                      <span className="text-white/80">{adaptation.result.estimatedTotalDuration}</span>
                    </div>
                    <div className="flex gap-2">
                      <span className="text-white/40 w-20 flex-shrink-0">{t("mithril_quickstart_chat_characters")}</span>
                      <span className="text-white/80">{adaptation.result.characterSummary.join(", ")}</span>
                    </div>
                    <div className="flex gap-2">
                      <span className="text-white/40 w-20 flex-shrink-0">{t("mithril_quickstart_chat_scenes")}</span>
                      <span className="text-white/80">{adaptation.result.adaptedScenes.map((s) => s.sceneTitle).join(" · ")}</span>
                    </div>
                    {adaptation.result.adaptationNotes && (
                      <div className="flex gap-2">
                        <span className="text-white/40 w-20 flex-shrink-0">{t("mithril_quickstart_chat_notes")}</span>
                        <span className="text-white/60">{adaptation.result.adaptationNotes}</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            {approvalStep === "question" && (
              <div className="mt-5 flex flex-col items-center gap-3">
                <p className="text-[14px] text-white/70">{t("mithril_quickstart_chat_approve_question")}</p>
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => setApprovalStep("settings")}
                    className="px-6 py-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[13px] font-semibold transition-colors"
                  >
                    {t("mithril_quickstart_chat_yes")}
                  </button>
                  <button
                    onClick={() => setApprovalStep("revising")}
                    className="px-6 py-2 rounded-lg border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[13px] font-medium transition-colors"
                  >
                    {t("mithril_quickstart_chat_no")}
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
                  className="w-full resize-none rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[13px] text-white placeholder:text-white/25 outline-none focus:border-[#619CD1]/60"
                />
                <div className="flex items-center gap-3 self-center">
                  <button
                    onClick={handleRetryAdaptation}
                    className="px-6 py-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[13px] font-semibold transition-colors"
                  >
                    {t("mithril_quickstart_chat_retry")}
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
        ) : (
          <>
            <Loader2 className="animate-spin text-[#619CD1]" size={30} />
            <div>
              <p className="text-[15px] font-semibold text-white mb-1">{statusLabel}</p>
              {step === "ingest" && ingest.phase === "converting" && ingest.progress && ingest.progress.totalChunks > 0 && (
                <p className="font-mono text-[12px] text-white/40">
                  {ingest.progress.completedChunks} / {ingest.progress.totalChunks} chunks
                </p>
              )}
              {stepIndex >= 0 && (
                <p className="font-mono text-[12px] text-white/30 mt-1">
                  {stepIndex + 1} / {stepOrder.length}
                </p>
              )}
              <p className="text-[13px] text-white/40 mt-1">{t("mithril_quickstart_footer_wait")}</p>
            </div>
          </>
        )}
      </div>
    </div>

    {/* ── Video settings popup — asked once the worker approves the adaptation,
        right before the character-setup / direct-video choice. Mirrors the old
        pre-project quickstart popup (QuickstartChatBox/homepage). ── */}
    <AnimatePresence>
      {adaptationAwaitingNext && approvalStep === "settings" && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm px-6"
          onClick={() => !savingSettings && setApprovalStep("question")}
        >
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 16, scale: 0.98 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-[600px] rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] overflow-hidden text-left"
          >
            <div className="px-6 pt-6 pb-5 border-b border-white/[0.08]">
              <h3 className="text-[18px] font-semibold text-white">{t("mithril_home_quickstart_title")}</h3>
              <p className="text-[13px] text-[#8A8480] mt-1">{t("mithril_home_quickstart_subtitle")}</p>
            </div>

            <div className="px-6 py-5 flex flex-col gap-5 max-h-[60vh] overflow-y-auto">
              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("charsheet_genre_label")}</p>
                <div className="flex flex-wrap gap-2">
                  {GENRE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setGenre((g) => (g === opt.value ? null : opt.value))}
                      className={`px-3.5 py-1.5 rounded-full text-[13px] font-medium border transition-colors duration-150 ${
                        genre === opt.value
                          ? "border-[#619CD1] bg-[#619CD1]/15 text-[#619CD1]"
                          : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                      }`}
                    >
                      {t(opt.labelKey)}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_model_label")}</p>
                <div className="flex gap-2">
                  {MODEL_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      onClick={() => setSelectedModel(opt.value)}
                      className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                        selectedModel === opt.value
                          ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                          : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_duration_label")}</p>
                <div className="flex gap-2">
                  {QUICKSTART_DURATIONS.map((opt) => (
                    <button
                      key={opt.value}
                      onClick={() => setTargetDuration(opt.value)}
                      className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                        targetDuration === opt.value
                          ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                          : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                      }`}
                    >
                      {t(opt.labelKey)}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("trailer_aspect_ratio")}</p>
                <div className="flex gap-2">
                  {ASPECT_RATIOS.map((ar) => (
                    <button
                      key={ar.value}
                      onClick={() => {
                        setAspectRatio(ar.value);
                        setAspectPreview((prev) => (prev === ar.value ? null : ar.value));
                      }}
                      className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                        aspectRatio === ar.value
                          ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                          : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                      }`}
                    >
                      {ar.value}
                    </button>
                  ))}
                </div>

                <AnimatePresence initial={false}>
                  {aspectPreview && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: "auto" }}
                      exit={{ opacity: 0, height: 0 }}
                      transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
                      className="overflow-hidden"
                    >
                      <div className="mt-3 flex items-center justify-center h-[120px] rounded-lg border border-white/[0.08] bg-white/[0.02]">
                        <div
                          className="rounded-md border-2 border-[#619CD1] bg-[#619CD1]/10 flex items-center justify-center flex-shrink-0"
                          style={{ aspectRatio: aspectPreview.replace(":", " / "), height: "82%" }}
                        >
                          <span className="text-[11px] text-white/50 font-medium">{aspectPreview}</span>
                        </div>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("trailer_directing_style")}</p>
                <select
                  value={selectedStyleId ?? ""}
                  onChange={(e) => {
                    setSelectedStyleId(e.target.value || undefined);
                    if (e.target.value) setVisualStyleId(undefined);
                  }}
                  className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white outline-none focus:border-[#619CD1]/60"
                >
                  <option value="" className="bg-[#0E0E0E]">{t("trailer_style_none")}</option>
                  {ALL_STYLE_IDS.map((id) => {
                    const entry = getStyleEntry(id);
                    if (!entry) return null;
                    return (
                      <option key={id} value={id} className="bg-[#0E0E0E]">
                        {entry.preset.displayName} / {t(entry.card.titleKey)}
                      </option>
                    );
                  })}
                </select>
              </div>

              {visualStylePackOptions.length > 0 && (
                <div>
                  <p className="text-[12px] text-[#8A8480] mb-2">{t("trailer_visual_style_pack")}</p>
                  <div className="grid grid-cols-2 gap-2">
                    {visualStylePackOptions.map((id) => {
                      const style = GUIDED_STYLES[id];
                      const selected = visualStyleId === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => {
                            setVisualStyleId(id);
                            setSelectedStyleId(undefined);
                          }}
                          title={style.description}
                          className={`relative flex flex-col items-center justify-center gap-1 h-24 rounded-lg overflow-hidden border px-2 text-center transition-colors ${
                            selected
                              ? "border-[#619CD1] ring-1 ring-[#619CD1] bg-[#619CD1]/10"
                              : style.thumbnail
                                ? "border-white/[0.14] hover:border-white/30"
                                : "border-white/[0.14] border-dashed bg-white/[0.02] hover:border-white/30"
                          }`}
                        >
                          {style.thumbnail ? (
                            <>
                              <Image src={style.thumbnail} alt={style.label} fill className="object-cover" unoptimized />
                              <span className="absolute bottom-0 left-0 right-0 px-1 py-0.5 text-[9px] font-bold text-white text-center bg-black/60">
                                {style.label}
                              </span>
                            </>
                          ) : (
                            <>
                              <span className="text-[12px] font-semibold text-white/80 leading-snug">{style.label}</span>
                              <span className="text-[10px] text-white/35 leading-snug line-clamp-2">{style.description}</span>
                            </>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {currentProject?.projectType === "text-to-video" && (
                <div>
                  <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_episode_label")}</p>
                  <input
                    type="number"
                    min={2}
                    max={50}
                    value={episodeCountInput}
                    onChange={(e) => {
                      const raw = e.target.value;
                      setEpisodeCountInput(raw);
                      const parsed = parseInt(raw, 10);
                      if (!Number.isNaN(parsed)) setEpisodeCount(Math.max(2, Math.min(50, parsed)));
                    }}
                    onBlur={() => setEpisodeCountInput(String(episodeCount))}
                    className="w-24 rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[14px] text-white outline-none focus:border-[#619CD1]/60"
                  />
                </div>
              )}

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">
                  {t("mithril_home_quickstart_instruction_label")} <span className="text-white/30">{t("mithril_home_optional")}</span>
                </p>
                <textarea
                  value={customInstruction}
                  onChange={(e) => setCustomInstruction(e.target.value)}
                  placeholder={t("mithril_home_quickstart_instruction_placeholder")}
                  rows={2}
                  className="w-full resize-none rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white placeholder:text-white/25 outline-none focus:border-[#619CD1]/60"
                />
              </div>

              {settingsError && <p className="text-[12px] text-red-400">{settingsError}</p>}
            </div>

            <div className="px-6 pb-6 pt-1 flex items-center gap-3">
              <button
                onClick={() => void handleSettingsSubmit()}
                disabled={savingSettings}
                className="flex-1 flex items-center justify-center gap-2 py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed text-white text-[14px] font-semibold transition-colors duration-150"
              >
                {savingSettings ? t("mithril_home_quickstart_submitting") : t("mithril_home_quickstart_start")}
              </button>
              <button
                onClick={() => setApprovalStep("question")}
                disabled={savingSettings}
                className="px-5 py-3 rounded-xl border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[14px] transition-colors duration-150 disabled:opacity-60"
              >
                {t("mithril_home_cancel")}
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
    </>
  );
}

export default function QuickstartIngest() {
  return (
    <CostProvider>
      <StageSidebarProvider>
        <MithrilProvider>
          <QuickstartIngestContent />
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}
