"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, AlertTriangle, ArrowLeft } from "lucide-react";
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
import { GUIDED_STYLE_ORDER } from "./styleConfig";

/**
 * Headless bridge for the homepage "quick start" flow (#homepage-chatbox):
 * the project + pipeline settings already exist in Firestore (written by the
 * homepage before navigating here), and the original text is staged in
 * sessionStorage under `mithril_quickstart_text_{projectId}`. This page picks
 * it up and headlessly drives the ENTIRE guided pipeline — upload → glossary →
 * ID conversion → story split → adaptation → character design → storyboard →
 * prop/bg design → frame images — reusing the same hooks the guided Studio
 * steps use, then lands the user directly on Stage 8 (Video Gen). No
 * intermediate review screens; video generation itself is NOT auto-triggered
 * (it costs money per render, so that stays an explicit user action).
 */

type PipelineStep =
  | "ingest"
  | "adaptation"
  | "design"
  | "storyboard"
  | "propbg"
  | "frames"
  | "done";

const STEP_ORDER: PipelineStep[] = [
  "ingest",
  "adaptation",
  "design",
  "storyboard",
  "propbg",
  "frames",
];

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

  const [step, setStep] = useState<PipelineStep>("ingest");
  // The staged text (written by the homepage into sessionStorage before it
  // navigated here) can legitimately be gone — a different tab, a cleared
  // session, or the quota guard in `page.tsx` refusing to write it. Surface
  // that as a recoverable error instead of leaving the spinner running forever.
  const [missingStagedText, setMissingStagedText] = useState(false);

  const ingestStartedRef = useRef(false);
  const textRef = useRef<{ text: string; fileName: string } | null>(null);
  const adaptationStartedRef = useRef(false);
  const designStartedRef = useRef(false);
  const storyboardStartedRef = useRef(false);
  const framesStartedRef = useRef(false);

  // The visual/character style chosen in the homepage quick-start settings
  // (or a sane default when the user left it unset) — same registry as the
  // guided Style & Design step, so it's directly usable here.
  const resolvedStyleId = currentProject?.styleId ?? GUIDED_STYLE_ORDER[0];

  // ── Step 1: ingest (upload → glossary → ID conversion → story split) ──────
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

  useEffect(() => {
    if (step === "adaptation" && adaptation.phase === "done") setStep("design");
  }, [step, adaptation.phase]);

  // ── Step 3: character design ───────────────────────────────────────────────
  useEffect(() => {
    if (step !== "design" || designStartedRef.current || design.hydrating) return;
    designStartedRef.current = true;
    void design.selectStyleAndRun(resolvedStyleId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, design.hydrating]);

  useEffect(() => {
    if (step === "design" && design.phase === "done") setStep("storyboard");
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

  // ── Step 5: prop & background design (mirrors StoryboardStep's auto-trigger) ─
  useEffect(() => {
    if (step !== "propbg" || propBg.phase !== "idle" || propBg.hydrating) return;
    void propBg.run();
  }, [step, propBg.phase, propBg.hydrating]);

  useEffect(() => {
    if (step === "propbg" && propBg.phase === "done") setStep("frames");
  }, [step, propBg.phase]);

  // ── Step 6: frame images ────────────────────────────────────────────────────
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

  const stepIndex = STEP_ORDER.indexOf(step);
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

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-white flex items-center justify-center px-6">
      <div className="w-full max-w-md flex flex-col items-center gap-5 text-center">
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
                  {stepIndex + 1} / {STEP_ORDER.length}
                </p>
              )}
              <p className="text-[13px] text-white/40 mt-1">{t("mithril_quickstart_footer_wait")}</p>
            </div>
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
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}
