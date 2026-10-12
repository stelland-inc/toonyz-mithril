"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useGuidedStoryboard } from "./hooks/useGuidedStoryboard";
import { useGuidedPropBgDesign } from "./hooks/useGuidedPropBgDesign";
import { useGuidedAdaptation } from "./hooks/useGuidedAdaptation";
import { useGuidedEpisodes } from "./hooks/useGuidedEpisodes";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useElapsed, useRotatingLabel } from "./useShimmerStatus";
import { GUIDED_PART_INDEX } from "./guidedConfig";

type RunStep = "storyboard" | "propbg" | "episodes";

const STEP_LABEL_KEYS: Record<RunStep, TranslationKey> = {
  storyboard: "mithril_quickstart_step_storyboard",
  propbg: "mithril_quickstart_step_propbg",
  episodes: "mithril_quickstart_step_episodes",
};

const EPISODE_STAGE_LABEL_KEYS: Record<"adaptation" | "storyboard", TranslationKey> = {
  adaptation: "mithril_quickstart_step_error_adaptation",
  storyboard: "mithril_quickstart_step_error_storyboard",
};

function RunningLabel({ label }: { label: string }) {
  const elapsed = useElapsed();
  const shownLabel = useRotatingLabel([label]);
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[#619CD1]">
      {shownLabel}
      <span className="font-mono text-[10px] text-[#619CD1]/60 tabular-nums">{elapsed}</span>
    </span>
  );
}

// The storyboard/prop/bg chain below only repairs the FIRST episode (part GUIDED_PART_INDEX).
// When the story is split into several episodes, the same run continues with
// useGuidedEpisodes (adaptation + storyboard for episodes 2..N, one at a time) — this is the
// path the "Set Up Characters" quickstart mode takes, since it never runs the chat's own
// episode step. It only continues a chain this banner started; it never starts on its own.

// Mithril.tsx mounts this banner in both its desktop and mobile layout
// branches — both are always in the DOM simultaneously (one is merely
// CSS-hidden by breakpoint via `hidden md:flex` / `md:hidden`), so two
// component instances exist at once and would otherwise each auto-start
// their own storyboard.run(), firing two real generation jobs for the same
// project. Module-level (not per-instance ref) so the guard is actually
// shared between those two instances instead of each tracking its own.
const startedProjectIds = new Set<string>();

/** Test-only: clears the module-level guard between test cases. */
export function __resetStartedProjectsForTests(): void {
  startedProjectIds.clear();
}

/**
 * Detects a project whose story adaptation finished but storyboard/prop/bg
 * generation never ran — the gap the "Set Up Characters" quickstart mode
 * used to leave (fixed going forward in QuickstartIngest.tsx's own effect
 * chain) for a *new* project, but which reopening an *existing* project at
 * any stage still falls into, since outside that quickstart bridge every
 * stage is a fully independent manual action with no chaining of its own.
 *
 * Trigger is "adaptation done", not "character done": character generation
 * isn't on the storyboard's critical path (storyboard only needs the
 * adaptation), and a worker who skips character setup entirely to go
 * straight for items/backgrounds hits this exact same gap. Mounted at the
 * page level (Mithril.tsx) rather than inside one stage's component, so it
 * fires no matter which stage the worker happens to be looking at.
 *
 * Also resumes a run that got cut off mid-flight (page reload, crash,
 * closed tab) after the storyboard finished but before every prop/background
 * image did: `propBgIncomplete` reads directly off propBg's Firestore-hydrated
 * item statuses (not its `phase`), since phase alone can't tell "never
 * started" apart from "partially done" — see useGuidedPropBgDesign's
 * hydration effect. Resuming calls `propBg.resumeGeneration()`, never
 * `run()`, so it never re-detects and can't duplicate prop/background docs.
 *
 * Auto-starts the moment a gap is detected — no confirm click — driving the
 * exact same guided hooks the quickstart flow uses. Runs once per project
 * for the lifetime of the page (guarded by the module-level startedProjectIds
 * set — see its own comment for why not a per-instance ref); a visible
 * "중단" lets the worker cut it short if they didn't want it, since this now
 * spends generation cost without asking first.
 */
export default function ContinueAutomationBanner() {
  const { storyboardGenerator, storyAdaptation, uiMode, uiModeHydrated } = useMithril();
  const { currentProjectId } = useProject();
  const { t } = useLanguage();

  const storyboard = useGuidedStoryboard();
  const propBg = useGuidedPropBgDesign();
  const adaptation = useGuidedAdaptation();
  // #930: in expert mode episodes 2..N get their adaptation only; each storyboard starts from
  // that episode's Approve plan click on stage 35, the same as the first episode.
  const episodes = useGuidedEpisodes({ adaptation, storyboard, adaptationOnly: uiMode !== "simple" });
  const episodesStartedRef = useRef(false);

  const [running, setRunning] = useState(false);
  const [step, setStep] = useState<RunStep>("storyboard");
  const [stopped, setStopped] = useState(false);
  // Marks that *this instance* already dispatched propBg.run()/resumeGeneration()
  // for the current run, so the step-transition effect below doesn't also
  // dispatch it a second time for the resume entry path (which calls it
  // directly, before "step" ever transitions from within this component).
  const propBgDispatchedRef = useRef(false);

  useEffect(() => {
    setRunning(false);
    setStopped(false);
    setStep("storyboard");
    propBgDispatchedRef.current = false;
    episodesStartedRef.current = false;
    episodes.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  const storyboardEmpty = storyboardGenerator.scenes.length === 0;

  // True once propBg has hydrated from Firestore and left unfinished work —
  // props/backgrounds that were seeded (so *something* ran) but never all
  // reached "completed". This is the resumable shape of an interrupted run.
  const propBgIncomplete =
    !storyboardEmpty &&
    !propBg.hydrating &&
    (propBg.propItems.some((it) => it.status !== "completed") ||
      propBg.bgItems.some((it) => it.status !== "completed"));

  // True when propBg was never even attempted for this project. A real run
  // always ends in phase "done" — even the zero-props-and-zero-backgrounds
  // case (see useGuidedPropBgDesign.run()) — so "idle" after hydration with
  // no items at all unambiguously means nothing was ever seeded.
  const propBgNeverStarted =
    !storyboardEmpty &&
    !propBg.hydrating &&
    propBg.phase === "idle" &&
    propBg.propItems.length === 0 &&
    propBg.bgItems.length === 0;

  // Only true when a real gap exists: either the storyboard itself is
  // missing, or it exists but prop/bg generation is unfinished or untouched.
  // Once everything is done (from this banner or by hand), every branch here
  // goes false and the banner disappears on its own.
  const firstPart = storyAdaptation.parts[GUIDED_PART_INDEX];
  const hasAdaptation = (firstPart?.adaptedScenes?.length ?? 0) > 0;

  // #902: a storyboard is built only from an approved plan. In expert mode stage 35 is on the
  // stepper and its Approve plan click starts the storyboard itself, so this banner must not
  // start one from a plan nobody approved — nor a second one while that click's job runs.
  // Simple mode hides stage 35; its approval is the quickstart Proceed (#904), so it is not
  // held here. Waits for uiMode to hydrate so an expert project never starts on the default.
  const firstPartApproved = Boolean(firstPart?.jobId) && firstPart?.reviewedJobId === firstPart?.jobId;
  const storyboardAllowed =
    uiModeHydrated &&
    (uiMode === "simple" || (firstPartApproved && !storyboardGenerator.isGenerating));
  const waitingForApproval = storyboardEmpty && !running && !storyboardAllowed;
  const shouldOffer =
    hasAdaptation && !waitingForApproval && (storyboardEmpty || propBgIncomplete || propBgNeverStarted);

  // Auto-start: the moment a gap is detected for this project, run the chain
  // without waiting for a click. currentProjectId is in the deps not just to
  // react to a project switch, but because the reset effect above only flips
  // local state back — the module-level guard below is what actually needs
  // re-evaluating against the new id.
  useEffect(() => {
    if (!shouldOffer || stopped || !currentProjectId || startedProjectIds.has(currentProjectId)) return;
    startedProjectIds.add(currentProjectId);
    if (storyboardEmpty) {
      storyboard.reset();
      propBg.reset();
      setStep("storyboard");
      setRunning(true);
      void storyboard.run();
    } else {
      // Storyboard already exists (this is the resume case, from a reload
      // mid-run or a project that simply never touched prop/bg) — skip
      // straight to the propbg step instead of re-running the storyboard.
      setStep("propbg");
      setRunning(true);
      propBgDispatchedRef.current = true;
      if (propBgIncomplete) {
        void propBg.resumeGeneration();
      } else {
        void propBg.run();
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shouldOffer, stopped, currentProjectId, storyboardEmpty, propBgIncomplete]);

  // Advance storyboard → propbg once each finishes — same chain shape as
  // QuickstartIngestContent, minus the frame-generation step it also drives.
  useEffect(() => {
    // "error" with scenes present: the guided run could not start (e.g. no split text) but the
    // storyboard was produced another way (the script step starts one itself), so carry on.
    if (running && step === "storyboard" && (storyboard.phase === "done" || (storyboard.phase === "error" && !storyboardEmpty))) {
      setStep("propbg");
    }
  }, [running, step, storyboard.phase, storyboardEmpty]);

  useEffect(() => {
    if (!running || step !== "propbg" || propBg.phase !== "idle" || propBg.hydrating) return;
    if (propBgDispatchedRef.current) return;
    propBgDispatchedRef.current = true;
    void propBg.run();
  }, [running, step, propBg.phase, propBg.hydrating]);

  // First episode finished: continue with episodes 2..N when the story was split.
  useEffect(() => {
    if (!running || step !== "propbg" || propBg.phase !== "done") return;
    if (episodes.totalEpisodes > 1) setStep("episodes");
    else setRunning(false);
  }, [running, step, propBg.phase, episodes.totalEpisodes]);

  useEffect(() => {
    if (!running || step !== "episodes" || episodesStartedRef.current) return;
    episodesStartedRef.current = true;
    episodes.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, step]);

  useEffect(() => {
    if (running && step === "episodes" && episodes.phase === "done") setRunning(false);
  }, [running, step, episodes.phase]);

  const handleRetry = () => {
    if (step === "episodes") {
      setRunning(true);
      episodes.retry();
      return;
    }
    if (storyboardEmpty) {
      storyboard.reset();
      propBg.reset();
      setStep("storyboard");
      setRunning(true);
      propBgDispatchedRef.current = false;
      void storyboard.run();
      return;
    }
    // Storyboard already succeeded — a retry only needs to redo the prop/bg
    // side, and should resume seeded-but-unfinished items rather than
    // re-detecting from scratch when possible.
    setStep("propbg");
    setRunning(true);
    propBgDispatchedRef.current = true;
    if (propBg.propItems.length > 0 || propBg.bgItems.length > 0) {
      void propBg.resumeGeneration();
    } else {
      void propBg.run();
    }
  };

  const handleStop = () => {
    if (step === "episodes") void episodes.cancel();
    setStopped(true);
    setRunning(false);
  };

  const episodesError =
    step === "episodes" && episodes.phase === "error"
      ? `${episodes.error ?? ""} (${episodes.currentEpisode}/${episodes.totalEpisodes})`
      : null;
  const error =
    episodesError ??
    (storyboard.phase === "error" && storyboardEmpty ? storyboard.error : propBg.phase === "error" ? propBg.error : null);

  // The episode run outlives the first-episode gap (shouldOffer turns false once that is
  // complete), so keep the banner up while it is running or failed.
  const episodesActive = step === "episodes" && (episodes.phase === "running" || episodes.phase === "error");
  if ((!shouldOffer && !episodesActive) || stopped) return null;

  const runningLabel =
    step === "episodes" && episodes.currentEpisode > 0
      ? `${interpolate(t("mithril_quickstart_episode_progress"), {
          current: String(episodes.currentEpisode),
          total: String(episodes.totalEpisodes),
        })}${episodes.stage ? ` · ${t(EPISODE_STAGE_LABEL_KEYS[episodes.stage])}` : ""}`
      : t(STEP_LABEL_KEYS[step]);

  if (error) {
    return (
      <div className="mb-4 rounded-lg border border-red-700/50 bg-red-900/20 p-4 flex items-start gap-3">
        <AlertTriangle className="text-red-400 shrink-0 mt-0.5" size={18} />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold text-red-300">{t("charsheet_autocontinue_error_title")}</p>
          <p className="text-xs text-red-300/70 mt-0.5">{error}</p>
        </div>
        <button
          onClick={handleRetry}
          className="px-3 py-1.5 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white text-xs font-semibold transition-colors shrink-0"
        >
          {t("mithril_quickstart_retry")}
        </button>
      </div>
    );
  }

  // running, or about to be on the next tick (already claimed in startedProjectIds)
  return (
    <div className="mb-4 rounded-lg border border-[#619CD1]/40 bg-[#619CD1]/[0.06] p-4 flex items-center gap-3">
      <svg className="animate-spin h-4 w-4 text-[#619CD1] shrink-0" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
      </svg>
      <div className="flex-1 min-w-0">
        <p className="text-xs text-gray-300">{t("charsheet_autocontinue_running")}</p>
        <RunningLabel label={runningLabel} />
      </div>
      <button
        onClick={handleStop}
        className="px-3 py-1.5 rounded-lg text-gray-400 hover:text-gray-200 text-xs font-medium transition-colors shrink-0"
      >
        {t("mithril_quickstart_stop")}
      </button>
    </div>
  );
}
