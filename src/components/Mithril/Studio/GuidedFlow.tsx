"use client";

import { useEffect, useMemo, useRef, useState, ComponentType } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import MithrilHeader from "../MithrilHeader";
import { MithrilProvider, useMithril } from "../MithrilContext";
import { CostProvider } from "../CostContext";
import { StageSidebarProvider } from "../StageSidebarContext";
import type { GuidedStepProps } from "./steps/types";
import InputStep from "./steps/InputStep";
import TypeGenreStep from "./steps/TypeGenreStep";
import AdaptationStep from "./steps/AdaptationStep";
import StyleDesignStep from "./steps/StyleDesignStep";
import StoryboardStep from "./steps/StoryboardStep";
import FrameStep from "./steps/FrameStep";
import VideoStep from "./steps/VideoStep";
import ExportStep from "./steps/ExportStep";
import UploadStep from "./steps/UploadStep";
import PanelReviewStep from "./steps/PanelReviewStep";
import ImageScriptStep from "./steps/ImageScriptStep";
import WebtoonVideoStep from "./steps/WebtoonVideoStep";
import WebtoonExportStep from "./steps/WebtoonExportStep";
import StyleStep from "./steps/StyleStep";
import { getProjectTypeConfig, type ProjectType } from "../config/projectTypes";
import { useProject } from "@/contexts/ProjectContext";

type GuidedStep = { key: string; label: string; component: ComponentType<GuidedStepProps> };

const TEXT_GUIDED_STEPS: GuidedStep[] = [
  { key: "input",        label: "Input",             component: InputStep },
  { key: "type-genre",   label: "Type & Genre",      component: TypeGenreStep },
  { key: "adaptation",   label: "Adaptation",        component: AdaptationStep },
  { key: "style-design", label: "Style & Design",    component: StyleDesignStep },
  { key: "storyboard",   label: "Storyboard",        component: StoryboardStep },
  { key: "frames",       label: "Frames",            component: FrameStep },
  { key: "video",        label: "Video",             component: VideoStep },
  { key: "export",       label: "Export",            component: ExportStep },
];

const IMAGE_GUIDED_STEPS: GuidedStep[] = [
  { key: "upload",       label: "Upload",               component: UploadStep },
  { key: "panel-review", label: "Panel Review",          component: PanelReviewStep },
  { key: "image-script", label: "Script & Storyboard",   component: ImageScriptStep },
  { key: "style-convert", label: "Style Convert",          component: StyleStep },
  { key: "video",        label: "Video",                 component: WebtoonVideoStep },
  { key: "export",       label: "Export",                component: WebtoonExportStep },
];

function getGuidedSteps(projectType: ProjectType | undefined): GuidedStep[] {
  if (!projectType) return TEXT_GUIDED_STEPS;
  return getProjectTypeConfig(projectType).pipeline === "image-to-video"
    ? IMAGE_GUIDED_STEPS
    : TEXT_GUIDED_STEPS;
}

// Backward-compat named export — existing consumers keep compiling.
const GUIDED_STEPS = TEXT_GUIDED_STEPS;

function GuidedFlowContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { uiMode, uiModeHydrated, currentProjectId, isLoading: projectLoading } = useMithril();
  const { currentProject } = useProject();

  const steps = useMemo(
    () => getGuidedSteps(currentProject?.projectType),
    [currentProject?.projectType]
  );

  // Local step state. The intent (PR3–PR8): each step drives its own stage
  // orchestrator and only surfaces a review/approve gate before allowing Next.
  // For this scaffold, Next == the per-step "approve" action.
  const [currentStepIndex, setCurrentStepIndex] = useState(0);
  const [completed, setCompleted] = useState<Set<number>>(new Set());

  // Guard against redirect loops when the Expert switch flips uiMode on /studio.
  const redirectingRef = useRef(false);

  // Resume the step position per project across reloads/navigation.
  const restoredForRef = useRef<string | null>(null);
  useEffect(() => {
    if (!currentProjectId || restoredForRef.current === currentProjectId) return;
    if (projectLoading) return;
    restoredForRef.current = currentProjectId;
    try {
      const saved = sessionStorage.getItem(`mithril_studio_step_${currentProjectId}`);
      const idx = saved ? parseInt(saved, 10) : NaN;
      if (!Number.isNaN(idx) && idx > 0 && idx < steps.length) {
        setCurrentStepIndex(idx);
        // Mark prior steps complete so the indicator reflects the resumed position.
        setCompleted(new Set(Array.from({ length: idx }, (_, i) => i)));
      }
    } catch {
      // ignore (private mode / quota)
    }
  }, [currentProjectId, steps.length, projectLoading]);

  useEffect(() => {
    if (!currentProjectId || restoredForRef.current !== currentProjectId) return;
    try {
      sessionStorage.setItem(
        `mithril_studio_step_${currentProjectId}`,
        String(currentStepIndex),
      );
    } catch {
      // ignore
    }
  }, [currentProjectId, currentStepIndex]);

  // When the header's "Expert mode" Switch turns on (uiMode === 'expert'),
  // leave the guided studio and return to the expert stepper at /mithril,
  // preserving the project id.
  useEffect(() => {
    // Wait for hydration: before localStorage is read, uiMode is the transient
    // default ("simple"), so this correctly no-ops. Only redirect once the
    // stored value is known and is genuinely "expert".
    if (!uiModeHydrated || uiMode !== "expert" || redirectingRef.current) return;
    redirectingRef.current = true;
    // Fall back to the URL's project id if the context one hasn't populated yet,
    // mirroring the simple-mode redirect in GuidedFlow/index.tsx.
    const projectId = currentProjectId ?? searchParams.get("project");
    const suffix = projectId ? `?project=${projectId}` : "";
    router.replace(`/mithril${suffix}`);
  }, [uiMode, uiModeHydrated, currentProjectId, router, searchParams]);

  const isFirst = currentStepIndex === 0;
  const isLast = currentStepIndex === steps.length - 1;

  const handleNext = () => {
    // Mark current step complete (per-step "approve") and advance.
    setCompleted((prev) => new Set(prev).add(currentStepIndex));
    if (!isLast) setCurrentStepIndex((i) => i + 1);
  };

  const handlePrev = () => {
    if (!isFirst) setCurrentStepIndex((i) => i - 1);
  };

  const stepProps: GuidedStepProps = useMemo(
    () => ({ onNext: handleNext, onPrev: handlePrev, isFirst, isLast }),
    // handleNext/handlePrev are stable enough for the scaffold; deps kept minimal.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [currentStepIndex, isFirst, isLast]
  );

  const StepComponent = steps[currentStepIndex].component;

  return (
    <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]">
      <MithrilHeader />

      <div className="pt-14">
        {/* ── Step indicator ── */}
        <div className="w-full overflow-x-auto p-4 bg-white dark:bg-gray-900 border-b border-gray-200 dark:border-gray-700 shadow-sm">
          <div className="flex items-center justify-center min-w-max px-4">
            {steps.map((step, index) => {
              const isActive = index === currentStepIndex;
              const isDone = completed.has(index) && !isActive;
              return (
                <div key={step.key} className="flex items-center">
                  <button
                    type="button"
                    onClick={() => setCurrentStepIndex(index)}
                    className="flex flex-col items-center group"
                  >
                    <div
                      className={`
                        w-10 h-10 rounded-full flex items-center justify-center text-sm font-semibold
                        transition-all duration-200
                        ${
                          isActive
                            ? "bg-[#619CD1] text-white ring-4 ring-[#619CD1]/30"
                            : isDone
                            ? "bg-[#619CD1] text-white"
                            : "bg-gray-200 dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-300 dark:hover:bg-gray-600"
                        }
                      `}
                    >
                      {index + 1}
                    </div>
                    <span
                      className={`
                        mt-2 text-xs font-medium whitespace-nowrap
                        ${
                          isActive
                            ? "text-[#619CD1]"
                            : isDone
                            ? "text-gray-600 dark:text-gray-400"
                            : "text-gray-500 dark:text-gray-400"
                        }
                      `}
                    >
                      {step.label}
                    </span>
                  </button>
                  {index < steps.length - 1 && (
                    <div
                      className={`w-12 h-1 mx-2 self-start mt-5 ${
                        completed.has(index)
                          ? "bg-gray-400 dark:bg-gray-500"
                          : "bg-gray-200 dark:bg-gray-700"
                      }`}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* ── Content area ── */}
        <div className="max-w-5xl mx-auto p-4">
          <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-sm min-h-[50vh]">
            <StepComponent {...stepProps} />
          </div>

          {/* ── Prev / Next gating ── */}
          <div className="flex gap-4 justify-center mt-4 pb-8">
            <button
              type="button"
              onClick={handlePrev}
              disabled={isFirst}
              className={`px-6 py-2 rounded-md font-medium transition-all duration-200 ${
                isFirst
                  ? "bg-gray-200 dark:bg-gray-700 text-gray-400 dark:text-gray-500 cursor-not-allowed"
                  : "bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-200 hover:bg-gray-300 dark:hover:bg-gray-600"
              }`}
            >
              Previous
            </button>
            <button
              type="button"
              onClick={handleNext}
              disabled={isLast}
              className={`px-6 py-2 rounded-md font-medium transition-all duration-200 ${
                isLast
                  ? "bg-gray-200 dark:bg-gray-700 text-gray-400 dark:text-gray-500 cursor-not-allowed"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Guided-mode front door. Wraps the same provider stack as `Mithril.tsx`'s
 * default export (CostProvider → StageSidebarProvider → MithrilProvider) so the
 * step shells can share project state via `useMithril()`.
 */
export default function GuidedFlow() {
  return (
    <CostProvider>
      <StageSidebarProvider>
        <MithrilProvider>
          <GuidedFlowContent />
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}

export { GUIDED_STEPS };
