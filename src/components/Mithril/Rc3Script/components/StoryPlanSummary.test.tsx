// @vitest-environment jsdom
/**
 * Stream B: the Step 2 story plan view. Shown only on a run that has a plan (backend switch on); plain words in Korean
 * and English; the script-vs-plan warnings never block anything.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { interpolate, translate } from "@/lib/i18n";
import { StoryPlanSummary, hasStoryPlan, showsStoryPlanPanel, storyPlanMissingReason } from "./StoryPlanSummary";
import { RunDetail } from "./RunDetail";
import { toRc3Run } from "../../services/firestore/rc3Runs";
import type { Rc3NarrativeCheck, Rc3NarrativePlanSummary, Rc3Run } from "../../services/firestore/types";

vi.mock("./DirectionSection", () => ({ DirectionSection: () => <div data-testid="direction-section" /> }));
vi.mock("../hooks/useRc3SheetDocs", () => ({ useRc3SheetDocs: () => ({ props: [], backgrounds: [], loaded: false }) }));
vi.mock("./ScriptBeatEditor", () => ({ ScriptBeatEditor: () => <div data-testid="beat-editor" /> }));
vi.mock("@/lib/rc3/useRc3Config", () => ({ useRc3Config: () => ({ workflowContract: true }) }));
vi.mock("./FidelityContractPanel", () => ({ FidelityContractPanel: () => null }));

afterEach(() => {
  cleanup();
  localStorage.removeItem("language_override");
});

const ko = (key: Parameters<typeof translate>[0]) => translate(key, "ko");
const en = (key: Parameters<typeof translate>[0]) => translate(key, "en");

/** The backend summary of an invented story (tests/fixtures/rc4_narrative/action_bridge_60s.json), shortened. */
const plan: Rc3NarrativePlanSummary = {
  status: "ready",
  targetDurationSec: 60,
  premise: "A courier must carry a vaccine across a collapsing bridge before dawn.",
  centralConflict: "Duty against her brother's safety.",
  climax: {
    beatId: "B008",
    kind: "physical_confrontation",
    event: "Mara fights Ilya for the case on the bridge.",
    reason: "Everything she chose before is decided here: the case or her brother.",
  },
  strategy: "Keep the bridge; fold the chase into one cut.",
  beatCount: 10,
  onScreenCount: 9,
  compressed: [{ events: ["The checkpoint", "The bribe"], into: "One look past the guard." }],
  dropped: [{ event: "The rooftop chase", reason: "It repeats the stakes.", carriedBy: "Ilya crashes into the market stall." }],
  parts: [
    { part: "setup", seconds: 8 },
    { part: "inciting_incident", seconds: 8 },
    { part: "rising_action", seconds: 24 },
    { part: "climax", seconds: 12 },
    { part: "resolution", seconds: 8 },
  ],
  tradeoffs: ["The chase is gone, so Ilya's speed is told in one cut."],
  sentToScript: true,
};

const check = (over: Partial<Rc3NarrativeCheck> = {}): Rc3NarrativeCheck => ({
  version: 1,
  scriptDigest: "d1",
  warnings: [
    { code: "CLIMAX_MISSING", beatId: "B008", event: "Mara fights Ilya for the case on the bridge." },
    { code: "DURATION_OFF", totalSec: 75, targetSec: 60 },
    { code: "SOMETHING_NEW" },
  ],
  ...over,
});

const renderSummary = (props: Partial<Parameters<typeof StoryPlanSummary>[0]> = {}, language: "ko" | "en" = "ko") => {
  localStorage.setItem("language_override", language);
  return render(
    <LanguageProvider>
      <StoryPlanSummary plan={plan} scriptDigest="d1" {...props} />
    </LanguageProvider>
  );
};

describe("StoryPlanSummary", () => {
  it("says what was understood: the story in one line, the climax and why, the cuts, and the time per part", () => {
    renderSummary();
    const view = screen.getByTestId("rc3-story-plan");
    expect(within(view).getByText(plan.premise!)).toBeTruthy();
    expect(within(view).getByText(plan.climax!.event)).toBeTruthy();
    expect(within(view).getByText(plan.climax!.reason)).toBeTruthy();
    expect(within(view).getByText(interpolate(ko("rc3_story_plan_hint"), { seconds: "60" }))).toBeTruthy();

    const cuts = screen.getByTestId("rc3-story-plan-cuts");
    expect(within(cuts).getByText(interpolate(ko("rc3_story_plan_merged"), {
      events: "The checkpoint · The bribe", into: "One look past the guard." }))).toBeTruthy();
    expect(within(cuts).getByText(interpolate(ko("rc3_story_plan_left_out"), { event: "The rooftop chase" }))).toBeTruthy();
    expect(within(cuts).getByText(interpolate(ko("rc3_story_plan_carried_by"), {
      carrier: "Ilya crashes into the market stall." }))).toBeTruthy();
    expect(within(screen.getByTestId("rc3-story-plan-tradeoffs")).getByText(plan.tradeoffs![0])).toBeTruthy();

    const parts = screen.getByTestId("rc3-story-plan-parts");
    const secs = (n: number) => interpolate(ko("rc3_story_plan_seconds"), { seconds: String(n) });
    expect(within(parts).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      `${ko("rc3_story_plan_part_setup")}${secs(8)}`,
      `${ko("rc3_story_plan_part_inciting_incident")}${secs(8)}`,
      `${ko("rc3_story_plan_part_rising_action")}${secs(24)}`,
      `${ko("rc3_story_plan_part_climax")}${secs(12)}`,
      `${ko("rc3_story_plan_part_resolution")}${secs(8)}`,
    ]);
  });

  it("speaks English to an English reader, with no internal names", () => {
    renderSummary({ check: check() }, "en");
    const text = screen.getByTestId("rc3-story-plan").textContent ?? "";
    expect(text).toContain(en("rc3_story_plan_part_rising_action"));
    expect(text).toContain("24s");
    expect(text).toContain(interpolate(en("rc3_story_plan_check_DURATION_OFF"), { total: "75", target: "60" }));
    for (const internal of ["B008", "beat", "physical_confrontation", "rising_action", "narrative", "CLIMAX_MISSING"]) {
      expect(text).not.toContain(internal);
    }
  });

  it("lists the script-vs-plan warnings it has words for, as not blocking", () => {
    renderSummary({ check: check() });
    const checks = screen.getByTestId("rc3-story-plan-checks");
    expect(within(checks).getAllByRole("listitem")).toHaveLength(2);
    expect(within(checks).getByText(ko("rc3_story_plan_checks_hint"))).toBeTruthy();
    expect(within(checks).getByText(interpolate(ko("rc3_story_plan_check_CLIMAX_MISSING"), {
      event: plan.climax!.event }))).toBeTruthy();
  });

  it("says the comparison is of the first script once the script was edited", () => {
    renderSummary({ check: check(), scriptDigest: "d2" });
    expect(screen.getByText(ko("rc3_story_plan_checks_stale"))).toBeTruthy();
  });

  it("says nothing was left out when nothing was, and shows no warnings when there are none", () => {
    renderSummary({ plan: { ...plan, compressed: [], dropped: [], tradeoffs: [] }, check: check({ warnings: [] }) });
    expect(screen.getByText(ko("rc3_story_plan_nothing_cut"))).toBeTruthy();
    expect(screen.queryByTestId("rc3-story-plan-checks")).toBeNull();
    expect(screen.queryByTestId("rc3-story-plan-tradeoffs")).toBeNull();
  });

  it("says when the script did not follow the plan", () => {
    renderSummary({ plan: { ...plan, sentToScript: false } });
    expect(screen.getByTestId("rc3-story-plan-not-sent").textContent).toBe(ko("rc3_story_plan_not_sent"));
  });

  it("shows nothing without a plan record", () => {
    expect(hasStoryPlan(undefined)).toBe(false);
    expect(hasStoryPlan({ status: "fallback", reason: "call_failed" })).toBe(false);
    expect(hasStoryPlan({ status: "skipped", reason: "trailer" })).toBe(false);
    expect(hasStoryPlan({ ...plan, status: "repaired" })).toBe(true);
    expect(showsStoryPlanPanel(undefined)).toBe(false);
    expect(showsStoryPlanPanel(null)).toBe(false);
    const { container } = renderSummary({ plan: undefined });
    expect(container.textContent).toBe("");
  });

  // Round 2 (B7): a skipped or failed plan is said plainly, with why, never as a programmer's reason.
  const reasons: [Rc3NarrativePlanSummary, Parameters<typeof translate>[0]][] = [
    [{ status: "skipped", reason: "trailer" }, "rc3_story_plan_skipped_trailer"],
    [{ status: "skipped", reason: "no_target" }, "rc3_story_plan_skipped_no_target"],
    [{ status: "skipped", reason: "source_too_long" }, "rc3_story_plan_skipped_source_too_long"],
    [{ status: "skipped", reason: "something_new" }, "rc3_story_plan_skipped_other"],
    [{ status: "fallback", reason: "truncated" }, "rc3_story_plan_failed_truncated"],
    [{ status: "fallback", reason: "still_invalid" }, "rc3_story_plan_failed_still_invalid"],
    [{ status: "fallback", reason: "call_failed" }, "rc3_story_plan_failed_other"],
    [{ status: "fallback", reason: "store_failed" }, "rc3_story_plan_failed_other"],
    [{ status: "fallback", reason: "error" }, "rc3_story_plan_failed_other"],
    [{ status: "fallback" }, "rc3_story_plan_failed_other"],
  ];
  for (const [summary, key] of reasons) {
    it(`says why there is no plan (${summary.status} ${summary.reason ?? "-"}) in Korean and English`, () => {
      expect(storyPlanMissingReason(summary)).toBe(key);
      expect(showsStoryPlanPanel(summary)).toBe(true);
      for (const language of ["ko", "en"] as const) {
        const { unmount } = renderSummary({ plan: summary }, language);
        const note = screen.getByTestId("rc3-story-plan-missing");
        expect(note.textContent).toContain(translate(key, language));
        expect(note.textContent).toContain(translate("rc3_story_plan_missing_hint", language));
        expect(note.textContent).not.toMatch(/still_invalid|call_failed|truncated|fallback|skipped|source_too_long/);
        expect(screen.queryByTestId("rc3-story-plan")).toBeNull();
        unmount();
      }
    });
  }

  it("never says a usable plan is missing", () => {
    expect(storyPlanMissingReason(plan)).toBeNull();
    expect(storyPlanMissingReason({ ...plan, status: "repaired" })).toBeNull();
    expect(storyPlanMissingReason(undefined)).toBeNull();
  });

  it("lists a left-out scene with no carrier and a merge with no events", () => {
    renderSummary({
      plan: {
        ...plan,
        dropped: [{ event: "The rooftop chase", reason: "It repeats the stakes.", carriedBy: null }],
        compressed: [{ into: "One look past the guard." } as unknown as { events: string[]; into: string }],
        parts: [...(plan.parts ?? []), { part: "setup", seconds: 2 }],
      },
    });
    const cuts = screen.getByTestId("rc3-story-plan-cuts");
    expect(cuts.textContent).toContain("The rooftop chase");
    expect(cuts.textContent).not.toContain(interpolate(ko("rc3_story_plan_carried_by"), { carrier: "" }));
    expect(screen.getByTestId("rc3-story-plan-parts").querySelectorAll("li")).toHaveLength(6);
  });
});

describe("RunDetail with a story plan", () => {
  const views = { story: "SYNOPSIS", screenplay: "SCREENPLAY", scriptDigest: "d1" };
  const run = (extra: Partial<Rc3Run>) =>
    toRc3Run("run-1", { status: "ready", views, model: { provider: "gemini", model: "m" }, ...extra });

  for (const layout of ["workspace", undefined] as const) {
    it(`shows the plan beside the script (${layout ?? "page"} layout), and nothing on a run without one`, () => {
      const { unmount } = render(
        <LanguageProvider>
          <RunDetail run={run({ narrativePlan: plan, narrativeCheck: check() })} partRuns={[]} onApprove={async () => undefined}
            glossary={null} projectId="p1" layout={layout} />
        </LanguageProvider>
      );
      expect(screen.getByText(ko("rc3_story_plan_title"))).toBeTruthy();
      expect(screen.getByTestId("rc3-story-plan-checks")).toBeTruthy();
      unmount();

      render(
        <LanguageProvider>
          <RunDetail run={run({})} partRuns={[]} onApprove={async () => undefined} glossary={null} projectId="p1" layout={layout} />
        </LanguageProvider>
      );
      expect(screen.queryByTestId("rc3-story-plan")).toBeNull();
      expect(screen.queryByText(ko("rc3_story_plan_title"))).toBeNull();
    });

    it(`says why a run has no plan (${layout ?? "page"} layout)`, () => {
      render(
        <LanguageProvider>
          <RunDetail run={run({ narrativePlan: { status: "skipped", reason: "source_too_long" } })} partRuns={[]}
            onApprove={async () => undefined} glossary={null} projectId="p1" layout={layout} />
        </LanguageProvider>
      );
      expect(screen.getByText(ko("rc3_story_plan_title"))).toBeTruthy();
      expect(screen.getByTestId("rc3-story-plan-missing").textContent).toContain(
        ko("rc3_story_plan_skipped_source_too_long"));
    });
  }
});
