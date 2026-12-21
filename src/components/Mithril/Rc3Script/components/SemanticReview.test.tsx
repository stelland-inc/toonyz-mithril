// @vitest-environment jsdom
/** #1059: every state of the meaning review section, and that the approval ignores all of them. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { interpolate, translate } from "@/lib/i18n";
import type { Rc3Run, Rc3SemanticReview } from "../../services/firestore/types";

const store = vi.hoisted(() => ({
  reviews: null as unknown,
  fail: false,
  subscribed: [] as string[][],
}));
vi.mock("../../services/firestore/rc3Runs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/firestore/rc3Runs")>()),
  subscribeToRc3Directions: () => () => {},
  subscribeToRc3SemanticReviews: (p: string, r: string, cb: (v: unknown) => void, onError: (e: Error) => void) => {
    store.subscribed.push([p, r]);
    if (store.fail) onError(new Error("denied"));
    else if (store.reviews) cb(store.reviews);
    return () => {};
  },
}));
vi.mock("./DirectionSection", () => ({ DirectionSection: () => null }));
vi.mock("../hooks/useRc3SheetDocs", () => ({ useRc3SheetDocs: () => ({ props: [], backgrounds: [], loaded: false }) }));
vi.mock("./ScriptBeatEditor", () => ({
  ScriptBeatEditor: (props: { focusBeatId?: string | null }) => <div data-testid="beat-editor" data-focus={props.focusBeatId ?? ""} />,
}));
const config = vi.hoisted(() => ({ value: null as null | Record<string, boolean> }));
vi.mock("@/lib/rc3/useRc3Config", () => ({ useRc3Config: () => config.value }));

import { RunDetail } from "./RunDetail";
import { toRc3Run, toRc3SemanticReview } from "../../services/firestore/rc3Runs";

// The length suggestion makes its own read; it is tested on its own (DurationAdviceNote.test.tsx).
vi.mock("./DurationAdviceNote", () => ({ DurationAdviceNote: () => null }));

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");
const at = (seconds: number) => ({ seconds }) as Rc3SemanticReview["createdAt"];
const now = () => Math.floor(Date.now() / 1000);

const script = { scenes: [{ scene_id: "S01", location_ref: "L1", beats: [{ beat_id: "S01_B01", text: "a", actor_refs: [] }] }] };
const readyRun = (extra: Partial<Rc3Run> = {}) =>
  toRc3Run("run-1", { status: "ready", views: { story: "ST", screenplay: "SC", scriptDigest: "d1" }, script, ...extra } as Partial<Rc3Run>);
const finding = {
  artifact_id: "script", location: "S01_B01", observation: "The promise is missing", severity: "critical" as const,
  repair_stage: "script" as const, suggested_fix: "Add the promise",
};
const review = (extra: Partial<Rc3SemanticReview> = {}) =>
  toRc3SemanticReview("r1", { status: "done", replyStatus: "ready", scriptDigest: "d1", createdAt: at(now()), ...extra });

const fetchMock = vi.fn();
function show(reviews: Rc3SemanticReview[] | null, run = readyRun(), layout: "workspace" | "stacked" = "workspace") {
  store.reviews = reviews;
  render(
    <LanguageProvider>
      <RunDetail run={run} partRuns={[run]} onApprove={vi.fn().mockResolvedValue(undefined)} projectId="p1" layout={layout} />
    </LanguageProvider>
  );
  // #1070: in the workspace the approve button is under the lines.
  if (layout === "workspace") fireEvent.click(screen.getByRole("button", { name: t("rc3_script_review_tab"), pressed: false }));
}
const section = () => screen.queryByTestId("rc3-semantic-review");
const startButton = () => screen.queryByTestId("rc3-semantic-review-start");
const approve = () =>
  screen.getAllByRole("button").filter((b) => b.className.includes("h-11") && b.className.includes("w-full"));

beforeEach(() => {
  config.value = { workflowContract: true, semanticReview: true };
  store.fail = false;
  store.subscribed = [];
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const STATES: [string, Rc3SemanticReview[] | null, string | null, boolean][] = [
  ["loading", null, null, false],
  ["never", [], "never", true],
  ["running", [review({ status: "running" })], "running", false],
  ["lost", [review({ status: "running", createdAt: at(now() - 10_000) })], "lost", true],
  ["done", [review({ findings: [finding] })], "done", true],
  ["out of date", [review({ findings: [finding], scriptDigest: "d0" })], "done", true],
  ["failed", [review({ status: "failed", error: { stage: null, message: "boom" } })], "failed", true],
  ["not run", [review({ status: "not_run", refusalCode: "balance_too_low" })], "notRun", true],
  ["blocked", [review({ replyStatus: "blocked" })], "blocked", true],
  ["superseded", [review({ status: "superseded", scriptDigest: "d0" })], "superseded", true],
];

describe("meaning review: states", () => {
  it.each(STATES)("%s: shows its state, and the approve button and counts do not change", (_n, reviews, state, canStart) => {
    config.value = { workflowContract: true, semanticReview: false };
    show(null);
    const without = approve().map((b) => [b.textContent, (b as HTMLButtonElement).disabled]);
    const counts = screen.getByTestId("rc3-review-summary").textContent;
    cleanup();

    config.value = { workflowContract: true, semanticReview: true };
    show(reviews);
    expect(section()?.dataset.state ?? null).toBe(state);
    expect(Boolean(startButton())).toBe(canStart);
    expect(without).toHaveLength(1);
    expect(approve().map((b) => [b.textContent, (b as HTMLButtonElement).disabled])).toEqual(without);
    expect(screen.getByTestId("rc3-review-summary").textContent).toBe(counts);
  });

  it("is in the stacked layout too", () => {
    show([review()], readyRun(), "stacked");
    expect(section()?.dataset.state).toBe("done");
  });

  it("gate off or a script that is not ready: no section and no read", () => {
    config.value = { workflowContract: true };
    show([review()]);
    expect(section()).toBeNull();
    cleanup();
    config.value = { workflowContract: true, semanticReview: true };
    show([review()], readyRun({ status: "blocked" }));
    expect(section()).toBeNull();
    expect(store.subscribed).toEqual([]);
  });

  it("says it could not read the results, never 'not reviewed'", () => {
    store.fail = true;
    show([]);
    expect(section()?.dataset.state).toBe("unreadable");
    expect(section()?.textContent).not.toContain(t("rc3_semantic_review_never"));
  });

  it("no findings reads as none reported", () => {
    show([review()]);
    expect(section()?.textContent).toContain(t("rc3_semantic_review_none"));
  });

  it("a blocked reply shows its issues and not 'none reported'", () => {
    show([review({ replyStatus: "blocked", issues: [{ code: "C", path: "p", message: "No source text", repair_owner: "o" }] as Rc3SemanticReview["issues"] })]);
    expect(section()?.textContent).toContain("No source text");
    expect(section()?.textContent).not.toContain(t("rc3_semantic_review_none"));
  });

  it("a review reply with findings and no issues shows its findings", () => {
    show([review({ replyStatus: "review", findings: [finding], issues: [] })]);
    expect(section()?.dataset.state).toBe("done");
    expect(section()?.textContent).toContain(finding.observation);
  });

  it("issues without findings are shown, never with 'none reported'", () => {
    show([review({ issues: [{ code: "C", path: "p", message: "Unclear ending", repair_owner: "o" }] as Rc3SemanticReview["issues"] })]);
    expect(section()?.textContent).toContain("Unclear ending");
    expect(section()?.textContent).not.toContain(t("rc3_semantic_review_none"));
  });

  it("out of date says so and keeps the findings readable", () => {
    show([review({ findings: [finding], scriptDigest: "d0" })]);
    expect(screen.getByTestId("rc3-semantic-review-outdated").textContent).toBe(t("rc3_semantic_review_outdated"));
    expect(screen.getByTestId("rc3-semantic-review-result").className).toContain("opacity-60");
    expect(section()?.textContent).toContain(finding.observation);
  });

  it.each([
    ["balance_too_low", "rc3_semantic_review_not_run_balance"],
    ["no_credits", "rc3_semantic_review_not_run_no_credits"],
    ["later_code", "rc3_semantic_review_not_run"],
  ] as const)("not run says why: %s", (refusalCode, key) => {
    show([review({ status: "not_run", refusalCode })]);
    expect(section()?.textContent).toContain(t(key));
  });

  it("failed shows its reason", () => {
    show([review({ status: "failed", error: { stage: null, message: "boom" } })]);
    expect(section()?.textContent).toContain(interpolate(t("rc3_semantic_review_failed_why"), { reason: "boom" }));
  });

  it("failed on the provider's side says so in plain words", () => {
    show([review({ status: "failed", error: { stage: null, message: "RateLimitError: Error code: 429 - You have no credits remaining." } })]);
    expect(section()?.textContent).toContain(t("error_provider_quota"));
    expect(section()?.textContent).not.toContain("429");
  });
});

describe("meaning review: findings", () => {
  it("shows location, observation, stage and fix, and opens the line", () => {
    show([review({ findings: [finding], unverifiedItems: ["direction"] })]);
    const text = screen.getByTestId("rc3-semantic-review-critical").textContent ?? "";
    for (const part of ["S01_B01", finding.observation, finding.suggested_fix, t("rc3_semantic_review_stage_script")]) {
      expect(text).toContain(part);
    }
    expect(screen.getByTestId("rc3-semantic-review-unverified").hasAttribute("open")).toBe(false);
    fireEvent.click(screen.getByTestId("rc3-semantic-review-go-to-line"));
    expect(screen.getByTestId("beat-editor").dataset.focus).toBe("S01_B01");
  });

  it("an unknown location is plain text", () => {
    show([review({ findings: [{ ...finding, location: "near S77_B01" }] })]);
    expect(section()?.textContent).toContain("near S77_B01");
    expect(screen.queryByTestId("rc3-semantic-review-go-to-line")).toBeNull();
  });
});

describe("meaning review: starting one", () => {
  it("sends the script the page shows", async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ jobId: "r2" }) });
    show([review({ scriptDigest: "d0" })]);
    fireEvent.click(startButton()!);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/rc3-semantic-review/orchestrator/submit");
    expect(JSON.parse(init.body)).toEqual({ projectId: "p1", runId: "run-1", scriptDigest: "d1" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each([
    [{ code: "review_running", error: "x" }, () => t("rc3_semantic_review_refused_running")],
    [{ code: "script_changed", error: "x" }, () => t("rc3_semantic_review_refused_script_changed")],
    [{}, () => t("rc3_semantic_review_start_failed")],
  ])("shows a refusal: %j", async (body, expected) => {
    fetchMock.mockResolvedValue({ ok: false, json: async () => body });
    show([]);
    fireEvent.click(startButton()!);
    expect((await screen.findByRole("alert")).textContent).toBe(expected());
  });

  it("never starts one by itself", () => {
    show([review({ scriptDigest: "d0" })]);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
