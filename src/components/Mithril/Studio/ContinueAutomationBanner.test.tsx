// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, cleanup, act } from "@testing-library/react";
import type { ReactElement } from "react";
import { LanguageProvider } from "@/contexts/LanguageContext";

// Mocked so the banner's detection condition (adaptation done, storyboard
// empty) is controllable per test without wiring up real project/Firestore
// state — this component's own logic is what's under test, not the guided
// hooks or MithrilContext (each has its own tests / are exercised live via
// the quickstart flow).
let mockScenes: unknown[] = [];
let mockAdaptedScenes: unknown[] = [];
let mockUiMode: "simple" | "expert" = "simple";
let mockUiModeHydrated = true;
let mockReviewedJobId: string | undefined;
let mockStoryboardGenerating = false;
vi.mock("../MithrilContext", () => ({
  useMithril: () => ({
    storyboardGenerator: { scenes: mockScenes, isGenerating: mockStoryboardGenerating },
    storyAdaptation: {
      parts: { 0: { adaptedScenes: mockAdaptedScenes, jobId: "job-1", reviewedJobId: mockReviewedJobId } },
    },
    uiMode: mockUiMode,
    uiModeHydrated: mockUiModeHydrated,
  }),
}));

let mockProjectId = "project-1";
vi.mock("@/contexts/ProjectContext", () => ({
  useProject: () => ({ currentProjectId: mockProjectId }),
}));

const storyboardRun = vi.fn().mockResolvedValue(undefined);
const storyboardReset = vi.fn();
let storyboardPhase: "idle" | "running" | "done" | "error" = "idle";
let storyboardError: string | null = null;
vi.mock("./hooks/useGuidedStoryboard", () => ({
  useGuidedStoryboard: () => ({
    phase: storyboardPhase,
    error: storyboardError,
    scenes: [],
    run: storyboardRun,
    reset: storyboardReset,
  }),
}));

const propBgRun = vi.fn().mockResolvedValue(undefined);
const propBgResumeGeneration = vi.fn().mockResolvedValue(undefined);
const propBgReset = vi.fn();
let propBgPhase: "idle" | "detecting" | "generating" | "done" | "error" = "idle";
let propBgHydrating = false;
let propBgError: string | null = null;
let mockPropItems: Array<{ status: string }> = [];
let mockBgItems: Array<{ status: string }> = [];
vi.mock("./hooks/useGuidedPropBgDesign", () => ({
  useGuidedPropBgDesign: () => ({
    phase: propBgPhase,
    error: propBgError,
    propItems: mockPropItems,
    bgItems: mockBgItems,
    hydrating: propBgHydrating,
    run: propBgRun,
    resumeGeneration: propBgResumeGeneration,
    regenerateProp: vi.fn(),
    regenerateBg: vi.fn(),
    reset: propBgReset,
  }),
}));

vi.mock("./hooks/useGuidedAdaptation", () => ({
  useGuidedAdaptation: () => ({
    phase: "idle",
    error: null,
    run: vi.fn(),
    reset: vi.fn(),
    cancel: vi.fn(),
  }),
}));

const episodesRun = vi.fn();
const episodesCancel = vi.fn().mockResolvedValue(undefined);
let mockTotalEpisodes = 1;
let episodesPhase: "idle" | "running" | "done" | "error" = "idle";
const episodesArgs = vi.fn();
vi.mock("./hooks/useGuidedEpisodes", () => ({
  useGuidedEpisodes: (args: { adaptationOnly?: boolean }) => (episodesArgs(args), {
    phase: episodesPhase,
    error: null,
    totalEpisodes: mockTotalEpisodes,
    currentEpisode: episodesPhase === "running" ? 2 : 0,
    stage: episodesPhase === "running" ? "adaptation" : null,
    run: episodesRun,
    retry: vi.fn(),
    cancel: episodesCancel,
    reset: vi.fn(),
  }),
}));

// eslint-disable-next-line import/first -- must follow the vi.mock calls above
import ContinueAutomationBanner, { __resetStartedProjectsForTests } from "./ContinueAutomationBanner";

function renderBanner() {
  return render(
    <LanguageProvider>
      <ContinueAutomationBanner />
    </LanguageProvider>,
  );
}

describe("ContinueAutomationBanner", () => {
  beforeEach(() => {
    __resetStartedProjectsForTests();
    mockScenes = [];
    mockAdaptedScenes = [];
    mockUiMode = "simple";
    mockUiModeHydrated = true;
    mockReviewedJobId = undefined;
    mockStoryboardGenerating = false;
    mockProjectId = "project-1";
    storyboardPhase = "idle";
    storyboardError = null;
    propBgPhase = "idle";
    propBgHydrating = false;
    propBgError = null;
    mockPropItems = [];
    mockBgItems = [];
    storyboardRun.mockClear();
    storyboardReset.mockClear();
    propBgRun.mockClear();
    propBgResumeGeneration.mockClear();
    propBgReset.mockClear();
    mockTotalEpisodes = 1;
    episodesPhase = "idle";
    episodesRun.mockClear();
  });

  afterEach(() => {
    cleanup();
  });

  it("renders nothing when story adaptation isn't done", () => {
    mockScenes = [];
    mockAdaptedScenes = [];
    const { container } = renderBanner();
    expect(container.firstChild).toBeNull();
    expect(storyboardRun).not.toHaveBeenCalled();
  });

  it("renders nothing when storyboard AND prop/bg are both already done — no gap left", () => {
    mockScenes = [{ sceneTitle: "Scene 1", clips: [] }];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    propBgPhase = "done";
    mockPropItems = [{ status: "completed" }];
    const { container } = renderBanner();
    expect(container.firstChild).toBeNull();
    expect(storyboardRun).not.toHaveBeenCalled();
    expect(propBgRun).not.toHaveBeenCalled();
    expect(propBgResumeGeneration).not.toHaveBeenCalled();
  });

  it("auto-starts the storyboard step as soon as the gap is detected — no click needed", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    renderBanner();
    expect(storyboardReset).toHaveBeenCalled();
    expect(propBgReset).toHaveBeenCalled();
    expect(storyboardRun).toHaveBeenCalledTimes(1);
    expect(screen.getByText("멈추기")).toBeTruthy();
  });

  describe("plan approval in expert mode (#902)", () => {
    beforeEach(() => {
      mockUiMode = "expert";
      mockScenes = [];
      mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    });

    it("waits, hidden, while the first part's plan is unapproved", () => {
      const { container } = renderBanner();
      expect(container.firstChild).toBeNull();
      expect(storyboardRun).not.toHaveBeenCalled();
    });

    it("treats a sign-off on an older draft as unapproved", () => {
      mockReviewedJobId = "job-0";
      renderBanner();
      expect(storyboardRun).not.toHaveBeenCalled();
    });

    it("starts the storyboard once the current draft is approved", () => {
      mockReviewedJobId = "job-1";
      renderBanner();
      expect(storyboardRun).toHaveBeenCalledTimes(1);
    });

    it("does not start a second storyboard while stage 35's approval job runs", () => {
      mockReviewedJobId = "job-1";
      mockStoryboardGenerating = true;
      renderBanner();
      expect(storyboardRun).not.toHaveBeenCalled();
    });

    it("still runs prop/bg once a storyboard exists, approval or not", () => {
      mockScenes = [{ sceneTitle: "Scene 1", clips: [] }];
      renderBanner();
      expect(propBgRun).toHaveBeenCalledTimes(1);
    });

    it("asks the episode chain for adaptations only — no unapproved storyboards (#930)", () => {
      renderBanner();
      expect(episodesArgs).toHaveBeenLastCalledWith(expect.objectContaining({ adaptationOnly: true }));
    });

    it("does not start before uiMode has hydrated", () => {
      mockUiMode = "simple";
      mockUiModeHydrated = false;
      renderBanner();
      expect(storyboardRun).not.toHaveBeenCalled();
    });
  });

  it("keeps the full adaptation -> storyboard episode chain in simple mode", () => {
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    renderBanner();
    expect(episodesArgs).toHaveBeenLastCalledWith(expect.objectContaining({ adaptationOnly: false }));
  });

  it("does not re-start on every re-render — only once per project", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    const { rerender } = renderBanner();
    rerender(
      <LanguageProvider>
        <ContinueAutomationBanner />
      </LanguageProvider>,
    );
    expect(storyboardRun).toHaveBeenCalledTimes(1);
  });

  it("stops and stays hidden when the stop button is clicked", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    const { container } = renderBanner();
    fireEvent.click(screen.getByText("멈추기"));
    expect(container.firstChild).toBeNull();
  });

  it("surfaces a storyboard failure with a retry action", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    storyboardPhase = "error";
    storyboardError = "Storyboard generation failed.";
    renderBanner();
    expect(screen.getByText("자동 생성 중 오류가 발생했습니다")).toBeTruthy();
    expect(screen.getByText("Storyboard generation failed.")).toBeTruthy();
  });

  it("surfaces a prop/bg failure the same way", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    propBgPhase = "error";
    propBgError = "Generate the storyboard first.";
    renderBanner();
    expect(screen.getByText("자동 생성 중 오류가 발생했습니다")).toBeTruthy();
    expect(screen.getByText("Generate the storyboard first.")).toBeTruthy();
  });

  it("re-arms and auto-starts again on a different project", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    const { rerender } = renderBanner();
    expect(storyboardRun).toHaveBeenCalledTimes(1);

    mockProjectId = "project-2";
    act(() => {
      rerender(
        <LanguageProvider>
          <ContinueAutomationBanner />
        </LanguageProvider>,
      );
    });
    expect(storyboardRun).toHaveBeenCalledTimes(2);
  });

  // Regression test: Mithril.tsx mounts this banner once in its desktop
  // layout branch and once in its mobile layout branch — both stay in the
  // DOM simultaneously (only CSS-hidden by breakpoint), so two real
  // instances exist for the same project at the same time. Without a guard
  // shared across instances, each independently auto-starts, firing two
  // real storyboard generation jobs for one project (reproduced live: two
  // concurrent /api/storyboard/orchestrator/submit calls both crashed the
  // backend worker within milliseconds of each other).
  it("only auto-starts once when two instances are mounted for the same project at once", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    render(
      <LanguageProvider>
        <ContinueAutomationBanner />
        <ContinueAutomationBanner />
      </LanguageProvider>,
    );
    expect(storyboardRun).toHaveBeenCalledTimes(1);
  });

  // Reproduces the interruption scenario found live: storyboard finished,
  // prop/bg detection saved some items to Firestore, then the page reloaded
  // (crash, HMR, closed tab) before every image finished generating.
  it("resumes unfinished prop/bg work on reopen instead of re-detecting from scratch", () => {
    mockScenes = [{ sceneTitle: "Scene 1", clips: [] }];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    mockPropItems = [{ status: "completed" }, { status: "pending" }];
    mockBgItems = [{ status: "completed" }];
    renderBanner();
    expect(propBgResumeGeneration).toHaveBeenCalledTimes(1);
    expect(propBgRun).not.toHaveBeenCalled();
    expect(screen.getByText("멈추기")).toBeTruthy();
  });

  // A project whose storyboard exists but whose prop/bg step was never
  // touched at all (not interrupted — just never started) should still
  // auto-start, going straight to prop/bg without re-running the storyboard.
  it("starts prop/bg fresh (not resume) when it was never attempted, even though a storyboard exists", () => {
    mockScenes = [{ sceneTitle: "Scene 1", clips: [] }];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    mockPropItems = [];
    mockBgItems = [];
    renderBanner();
    expect(propBgRun).toHaveBeenCalledTimes(1);
    expect(propBgResumeGeneration).not.toHaveBeenCalled();
    expect(storyboardRun).not.toHaveBeenCalled();
  });

  it("does not offer a resume while prop/bg is still hydrating from Firestore", () => {
    mockScenes = [{ sceneTitle: "Scene 1", clips: [] }];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    propBgHydrating = true;
    mockPropItems = [{ status: "pending" }];
    const { container } = renderBanner();
    expect(container.firstChild).toBeNull();
    expect(propBgRun).not.toHaveBeenCalled();
    expect(propBgResumeGeneration).not.toHaveBeenCalled();
  });
  // Episodes 2..N: the "Set Up Characters" path never runs the chat's own episode step, so the
  // banner continues the chain once the first episode's storyboard + prop/bg are finished.
  function rerenderBanner(rerender: (ui: ReactElement) => void) {
    act(() => {
      rerender(
        <LanguageProvider>
          <ContinueAutomationBanner />
        </LanguageProvider>,
      );
    });
  }

  it("continues with episodes 2..N after the first episode's prop/bg finish when the story has several episodes", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    mockTotalEpisodes = 3;
    const { rerender } = renderBanner();
    expect(episodesRun).not.toHaveBeenCalled();

    storyboardPhase = "done";
    rerenderBanner(rerender);
    propBgPhase = "done";
    rerenderBanner(rerender);
    expect(episodesRun).toHaveBeenCalledTimes(1);
  });

  it("does not start an episode run for a single-episode story", () => {
    mockScenes = [];
    mockAdaptedScenes = [{ sceneTitle: "Scene 1" }];
    mockTotalEpisodes = 1;
    const { rerender } = renderBanner();
    storyboardPhase = "done";
    rerenderBanner(rerender);
    propBgPhase = "done";
    rerenderBanner(rerender);
    expect(episodesRun).not.toHaveBeenCalled();
  });
});
