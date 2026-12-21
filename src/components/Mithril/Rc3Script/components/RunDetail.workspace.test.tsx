// @vitest-environment jsdom
/**
 * Step 2 UX: RunDetail's workspace layout (the RC3 Script step). The document and the checks are two cells of the page
 * grid, each with its own scroll; the Review panel's summary matches its findings, its actions open the line in "Review
 * and edit" (#1070), and approval, under the document, follows the server's rules (outdated: no button; check errors with the workflow contract: the
 * button stays, with what to resolve; warnings never disable it).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { translate } from "@/lib/i18n";
import { RunDetail } from "./RunDetail";
import { toRc3Run } from "../../services/firestore/rc3Runs";
import type { IdConverterEntity, Rc3Run } from "../../services/firestore/types";

vi.mock("./DirectionSection", () => ({ DirectionSection: () => <div data-testid="direction-section" /> }));
vi.mock("../hooks/useRc3SheetDocs", () => ({ useRc3SheetDocs: () => ({ props: [], backgrounds: [], loaded: false }) }));
vi.mock("./ScriptBeatEditor", () => ({
  ScriptBeatEditor: (props: {
    run: { id: string };
    focusBeatId?: string | null;
    focusNonce?: number;
    stickyActions?: boolean;
    variant?: string;
    readOnly?: boolean;
    openBeatId?: string | null;
  }) => (
    <div data-testid="beat-editor" data-variant={props.variant} data-readonly={props.readOnly ? "yes" : "no"} data-open={props.openBeatId ?? ""} data-focus={props.focusBeatId ?? ""} data-nonce={props.focusNonce ?? 0} data-sticky={props.stickyActions ? "yes" : "no"}>
      {props.run.id}
    </div>
  ),
}));
const config = vi.hoisted(() => ({ value: null as null | { workflowContract: boolean; fidelityContract?: boolean } }));
vi.mock("@/lib/rc3/useRc3Config", () => ({ useRc3Config: () => config.value }));
vi.mock("./FidelityContractPanel", () => ({
  FidelityContractPanel: (props: { presentation?: string }) => <div data-testid="fidelity-stub" data-presentation={props.presentation ?? "inline"} />,
}));

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const script = {
  scenes: [
    { scene_id: "S01", location_ref: "L1", beats: [{ beat_id: "S01_B01", text: "a", actor_refs: [] }, { beat_id: "S01_B02", text: "b", actor_refs: [] }] },
    { scene_id: "S02", location_ref: "L1", beats: [{ beat_id: "S02_B01", text: "Stranger speaks", actor_refs: ["C_NEW"] }] },
  ],
};
const views = { story: "SYNOPSIS TEXT", screenplay: "SCREENPLAY TEXT", scriptDigest: "d1" };
const readyRun = (extra: Partial<Rc3Run> = {}) =>
  toRc3Run("run-1", { status: "ready", views, script, model: { provider: "gemini", model: "m1" }, ...extra } as Partial<Rc3Run>);

const openReview = () => fireEvent.click(screen.getByRole("button", { name: t("rc3_script_review_tab"), pressed: false }));
const footer = () => screen.getByTestId("script-approval-footer");

const renderWorkspace = (run: Rc3Run, props: Partial<Parameters<typeof RunDetail>[0]> = {}) => {
  const onApprove = vi.fn().mockResolvedValue(undefined);
  render(
    <LanguageProvider>
      <div style={{ display: "grid" }}>
        <RunDetail run={run} partRuns={[run]} onApprove={onApprove} projectId="p1" layout="workspace" {...props} />
      </div>
    </LanguageProvider>
  );
  return onApprove;
};

beforeEach(() => {
  config.value = { workflowContract: true };
});
afterEach(cleanup);

describe("RunDetail workspace layout", () => {
  it("renders the document and the checks as the grid's centre and right cells, with no scroll of their own", () => {
    renderWorkspace(readyRun(), { banner: <p>BANNER</p> });
    const editor = screen.getByTestId("script-editor");
    const review = screen.getByTestId("script-review-column");
    expect(editor.className).toContain("[grid-area:center]");
    expect(review.className).toContain("[grid-area:right]");
    // Owner, 18 Dec 2026: only the window scrolls.
    for (const el of [editor, review, screen.getByTestId("script-editor-scroll"), ...review.querySelectorAll("*")]) {
      expect(el.getAttribute("class") ?? "").not.toMatch(/overflow-(y-)?(auto|scroll)/);
    }
    expect(within(editor).getByText("BANNER")).toBeTruthy();
    expect(screen.getByText("SYNOPSIS TEXT").className).toContain("max-h-none");
  });

  it("does not say 'no issues' while lines shown as narration are listed (the old panel did)", () => {
    renderWorkspace(readyRun({ unnamedSpeakerRepairs: [{ beatId: "S01_B02", kind: "dialogue", delivery: "voiceover", text: "" }] }));
    expect(screen.queryByText(t("rc3_review_summary_clear"))).toBeNull();
    expect(screen.queryByText(t("rc3_script_check_clean"))).toBeNull();
    expect(screen.getByTestId("rc3-review-summary").textContent).toContain(t("rc3_review_summary_review_one"));
    expect(screen.getByTestId("rc3-review-unnamed-speaker").dataset.severity).toBe("warning");
  });

  it("says 'no issues found' only when nothing is listed", () => {
    renderWorkspace(readyRun());
    expect(screen.getByTestId("rc3-review-summary").textContent).toBe(t("rc3_review_summary_clear"));
    expect(screen.queryByTestId("rc3-review-items")).toBeNull();
  });

  it("'Go to line' opens the rows at that line, each time it is used", () => {
    renderWorkspace(readyRun({ unnamedSpeakerRepairs: [{ beatId: "S01_B02", kind: "dialogue", delivery: "voiceover", text: "" }] }));
    expect(screen.queryByTestId("beat-editor")).toBeNull();
    fireEvent.click(within(screen.getByTestId("rc3-review-unnamed-speaker")).getByTestId("rc3-review-go-to-line"));
    const editor = screen.getByTestId("beat-editor");
    expect(editor.dataset.focus).toBe("S01_B02");
    expect(editor.dataset.nonce).toBe("1");
    expect(editor.dataset.sticky).toBe("yes");
    expect(editor.dataset.variant).toBe("rows");
    expect(editor.dataset.readonly).toBe("no");
    fireEvent.click(within(screen.getByTestId("rc3-review-unnamed-speaker")).getByTestId("rc3-review-location"));
    expect(screen.getByTestId("beat-editor").dataset.nonce).toBe("2");
  });

  it("'Go to line' works on read-only rows too (a run that is not ready)", () => {
    renderWorkspace(
      readyRun({ status: "blocked", unnamedSpeakerRepairs: [{ beatId: "S01_B02", kind: "dialogue", delivery: "voiceover", text: "" }] })
    );
    fireEvent.click(within(screen.getByTestId("rc3-review-unnamed-speaker")).getByTestId("rc3-review-go-to-line"));
    expect(screen.getByTestId("beat-editor").dataset.focus).toBe("S01_B02");
    expect(screen.getByTestId("beat-editor").dataset.readonly).toBe("yes");
  });

  it("offers no 'Go to line' when there are no rows to go to (no fake actions)", () => {
    const run = readyRun({ unnamedSpeakerRepairs: [{ beatId: "S01_B02", kind: "dialogue", delivery: "voiceover", text: "" }] });
    renderWorkspace(run, { projectId: null });
    expect(screen.getByTestId("rc3-review-unnamed-speaker")).toBeTruthy();
    expect(screen.queryByTestId("rc3-review-go-to-line")).toBeNull();
    expect(screen.getByTestId("rc3-review-location").tagName).toBe("SPAN");
  });

  it("'Review name' opens the first line that uses a new name", () => {
    const glossary = [{ name: "Mina", type: "CHARACTER", variants: [{ id: "C_MINA", description: "", tags: [] }] }] as unknown as IdConverterEntity[];
    renderWorkspace(readyRun(), { glossary });
    const card = screen.getByTestId("rc3-review-name-C_NEW");
    expect(card.textContent).toContain("Stranger speaks");
    fireEvent.click(within(card).getByText(t("rc3_review_review_name")));
    expect(screen.getByTestId("beat-editor").dataset.focus).toBe("S02_B01");
  });

  it("warnings and notes never take the approve button away", () => {
    const onApprove = renderWorkspace(
      readyRun({
        unnamedSpeakerRepairs: [{ beatId: "S01_B02", kind: "dialogue", delivery: "voiceover", text: "" }],
        scriptIssues: [{ code: "PACING", path: "", message: "note", repair_owner: "pd" }],
      })
    );
    openReview();
    expect(screen.queryByTestId("approval-attention")).toBeNull();
    fireEvent.click(within(footer()).getByText(t("rc3_script_approve")));
    expect(onApprove).toHaveBeenCalledTimes(1);
  });

  it("check errors with the workflow contract: what to resolve, with links; the button stays (the server decides)", () => {
    renderWorkspace(readyRun({ checkErrors: ["VOICEOVER_DISABLED", "SCHEMA:x"], checkErrorRefs: { VOICEOVER_DISABLED: ["S01_B02"] } }));
    expect(screen.getByTestId("rc3-review-summary").textContent).toContain(interpolate2(t("rc3_review_summary_blocking_many"), 2));
    openReview();
    const attention = within(footer()).getByTestId("approval-attention");
    expect(attention.textContent).toContain(t("rc3_review_check_VOICEOVER_DISABLED"));
    expect(attention.textContent).toContain(t("rc3_review_check_SCHEMA"));
    // #1091: SCHEMA has no line to open; the button is VOICEOVER_DISABLED's line.
    fireEvent.click(within(attention).getByRole("button", { name: t("rc3_source_checks_line").replace("{scene}", "1").replace("{line}", "2") }));
    expect(screen.getByTestId("beat-editor").dataset.focus).toBe("S01_B02");
    expect(within(footer()).getByText(t("rc3_script_approve"))).toBeTruthy();
  });

  it("check errors without the workflow contract are worth a look, not blocking", () => {
    config.value = { workflowContract: false };
    renderWorkspace(readyRun({ checkErrors: ["UNKNOWN_ACTOR"], checkErrorRefs: { UNKNOWN_ACTOR: ["S02_B01"] } }));
    expect(screen.getByTestId("rc3-review-check-UNKNOWN_ACTOR").dataset.severity).toBe("warning");
    openReview();
    expect(screen.queryByTestId("approval-attention")).toBeNull();
  });

  it("a script of an earlier story: a blocking card, and no approve button (as the server refuses it)", () => {
    renderWorkspace(readyRun(), { sourceMatch: "outdated", outdatedReason: "story_changed" });
    expect(screen.getByTestId("rc3-review-outdated").dataset.severity).toBe("blocking");
    openReview();
    expect(within(footer()).getByTestId("script-outdated-no-approve")).toBeTruthy();
    expect(screen.queryByText(t("rc3_script_approve"))).toBeNull();
  });

  it("has two tabs, the summary and the rows; the fidelity form opens as a modal", () => {
    config.value = { workflowContract: true, fidelityContract: true };
    renderWorkspace(readyRun());
    expect(screen.getByTestId("fidelity-stub").dataset.presentation).toBe("dialog");
    expect(within(screen.getByRole("group")).getAllByRole("button").map((tab) => tab.textContent)).toEqual([t("rc3_script_view_story"), t("rc3_script_review_tab")]);
    expect(screen.queryByTestId("beat-editor")).toBeNull();
    openReview();
    expect(screen.getByTestId("beat-editor").dataset.variant).toBe("rows");
    expect(screen.queryByText("SYNOPSIS TEXT")).toBeNull();
  });

  it("a script without scenes falls back to the plain screenplay text", () => {
    renderWorkspace(readyRun({ script: { scenes: [] } } as Partial<Rc3Run>));
    openReview();
    expect(screen.getByText("SCREENPLAY TEXT")).toBeTruthy();
    expect(screen.queryByTestId("beat-editor")).toBeNull();
  });

  it("the summary has no approve button, only the way to the rows", () => {
    renderWorkspace(readyRun());
    expect(screen.queryByText(t("rc3_script_approve"))).toBeNull();
    expect(screen.queryByText(t("mithril_next"))).toBeNull();
    expect(within(footer()).getByText(t("rc3_script_story_go_review"))).toBeTruthy();
    fireEvent.click(within(footer()).getByRole("button", { name: t("rc3_script_review_tab") }));
    expect(screen.getByTestId("beat-editor")).toBeTruthy();
    expect(within(footer()).getByText(t("rc3_script_approve"))).toBeTruthy();
  });

  it("the decision sits under the document, and the right column has no Approval panel", () => {
    renderWorkspace(readyRun());
    openReview();
    expect(screen.getByTestId("script-editor").contains(footer())).toBe(true);
    expect(screen.getByTestId("script-editor-scroll").contains(footer())).toBe(false);
    expect(within(screen.getByTestId("script-review-column")).queryByText(t("rc3_ws_approval"))).toBeNull();
    expect(within(screen.getByTestId("script-review-column")).queryByText(t("rc3_script_approve"))).toBeNull();
  });

  it("the decision stays in reach and has no second Next: the step header holds the only one", () => {
    renderWorkspace(readyRun());
    openReview();
    expect(footer().className).toContain("sticky");
    expect(within(footer()).queryByRole("button", { name: t("mithril_next") })).toBeNull();
  });

  it("a line asked for by the video step opens the rows with it (#1030 R8)", () => {
    renderWorkspace(readyRun(), { focusBeatId: "S01_B02" });
    expect(screen.getByTestId("beat-editor").dataset.open).toBe("S01_B02");
  });

  it("an unknown check code is worded generally, its code kept as a detail", () => {
    renderWorkspace(readyRun({ checkErrors: ["SOMETHING_NEW"] }));
    const card = screen.getByTestId("rc3-review-check-SOMETHING_NEW");
    expect(card.textContent).toContain(t("rc3_review_check_other"));
    expect(card.textContent).toContain("SOMETHING_NEW");
  });
});

describe("#1104: which version is approved, in the workspace layout", () => {
  const at = (ms: number) => ({ toDate: () => new Date(ms) }) as never;
  const edit = (base: string, next: string, ms: number) => ({
    kind: "edit", beatId: "S01_B01", field: "text", before: "a", after: "b",
    baseDigest: base, newDigest: next, by: { id: "u1", name: "PD Kim" }, at: at(ms),
  });
  const approval = (digest: string, ms: number) => ({ scriptDigest: digest, approvedBy: { id: "u1", name: "PD Kim" }, approvedAt: at(ms) });

  it("R8: the version sits by the pill, and the Review tab's footer names the approved and current versions", () => {
    renderWorkspace(
      readyRun({
        views: { ...views, scriptDigest: "d3" },
        edits: [edit("d1", "d2", 200), edit("d2", "d3", 300)],
        approval: approval("d1", 100),
      } as Partial<Rc3Run>)
    );
    expect(screen.getByTestId("script-version").textContent).toBe("v3");
    // As today's "approve again" line: the full decision is on the Review tab.
    openReview();
    const box = within(footer()).getByTestId("script-approved-earlier");
    expect(box.textContent).toContain("v1");
    expect(box.textContent).toContain("v3");
    expect(box.textContent).toContain("PD Kim");
    expect(box.textContent).toContain(t("rc3_script_approve_to_use"));
    expect(screen.queryByText(t("rc3_script_edit_approve_again"))).toBeNull();
  });
});

describe("#1091: each Script check card offers the way past it that the server allows", () => {
  const card = (code: string) => screen.getByTestId(`rc3-review-check-${code}`);
  const approveWithReason = (root: HTMLElement) => within(root).queryByTestId("rc3-review-approve-with-reason");
  const runAgain = (root: HTMLElement) => within(root).queryByTestId("rc3-review-run-again") as HTMLButtonElement | null;
  const approval = {
    scriptDigest: "d1",
    approvedBy: { id: "u1", name: "PD Kim" },
    approvedAt: { toDate: () => new Date("2026-12-07T10:00:00Z") } as never,
  };

  it("R2: a scene's place: no 'Go to line', the scene as text, and both ways past it on the card and in the footer", () => {
    renderWorkspace(readyRun({ checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["S02"] } }), { onRunAgain: vi.fn() });
    const c = card("UNKNOWN_LOCATION");
    expect(within(c).queryByTestId("rc3-review-go-to-line")).toBeNull();
    expect(within(c).getByTestId("rc3-review-location").tagName).toBe("SPAN");
    expect(within(c).getByTestId("rc3-review-check-why").textContent).toBe(t("rc3_review_check_why_override"));
    expect(approveWithReason(c)).toBeTruthy();
    expect(runAgain(c)).toBeTruthy();
    openReview();
    const attention = within(footer()).getByTestId("approval-attention");
    const row = within(attention).getByTestId("approval-attention-UNKNOWN_LOCATION");
    expect(within(row).queryByRole("button")).toBeNull();
    expect(row.textContent).toContain(t("rc3_script_edit_scene").replace("{n}", "2"));
    expect(approveWithReason(attention)).toBeTruthy();
    expect(runAgain(attention)).toBeTruthy();
  });

  it("R3: the card's 'Approve with a reason' opens the footer's reason box, focused, without asking the server", async () => {
    const run = readyRun({ checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["S02"] } });
    const onApprove = renderWorkspace(run);
    expect(screen.queryByTestId("script-approve-anyway")).toBeNull();
    fireEvent.click(approveWithReason(card("UNKNOWN_LOCATION"))!);
    const box = within(footer()).getByTestId("script-approve-anyway");
    expect(document.activeElement).toBe(within(box).getByTestId("script-approve-anyway-reason"));
    expect(onApprove).not.toHaveBeenCalled();
    fireEvent.change(within(box).getByTestId("script-approve-anyway-reason"), { target: { value: "The place is set later" } });
    fireEvent.click(within(box).getByTestId("script-approve-anyway-button"));
    await vi.waitFor(() => expect(onApprove).toHaveBeenCalledWith(run, "The place is set later"));
  });

  it("R4: a scene the model left without an id gets a readable label, and the card and footer still have an action", () => {
    renderWorkspace(readyRun({ checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["?"] } }), { onRunAgain: vi.fn() });
    const c = card("UNKNOWN_LOCATION");
    expect(within(c).getByTestId("rc3-review-unplaced").textContent).toBe(t("rc3_review_unplaced_no_id"));
    expect(approveWithReason(c)).toBeTruthy();
    expect(runAgain(c)).toBeTruthy();
    openReview();
    const attention = within(footer()).getByTestId("approval-attention");
    expect(within(attention).getByTestId("approval-attention-UNKNOWN_LOCATION").textContent).toContain(t("rc3_review_unplaced_no_id"));
    expect(approveWithReason(attention)).toBeTruthy();
    expect(runAgain(attention)).toBeTruthy();
  });

  it("R5: beside a code no reason clears, no 'Approve with a reason' anywhere; the place card says why", () => {
    renderWorkspace(
      readyRun({ checkErrors: ["UNKNOWN_LOCATION", "DUPLICATE_SCENE"], checkErrorRefs: { UNKNOWN_LOCATION: ["S02"], DUPLICATE_SCENE: ["S01"] } }),
      { onRunAgain: vi.fn() }
    );
    expect(screen.queryByTestId("rc3-review-approve-with-reason")).toBeNull();
    expect(within(card("UNKNOWN_LOCATION")).getByTestId("rc3-review-check-why").textContent).toContain(t("rc3_review_reason_after_others"));
    expect(runAgain(card("UNKNOWN_LOCATION"))).toBeTruthy();
    expect(runAgain(card("DUPLICATE_SCENE"))).toBeTruthy();
    openReview();
    expect(screen.queryByTestId("rc3-review-approve-with-reason")).toBeNull();
    expect(within(footer()).getAllByTestId("rc3-review-run-again")).toHaveLength(1);
  });

  it("R6: a code only a new script clears says so and offers only that", () => {
    renderWorkspace(readyRun({ checkErrors: ["DUPLICATE_SCENE"], checkErrorRefs: { DUPLICATE_SCENE: ["S01"] } }), { onRunAgain: vi.fn() });
    const c = card("DUPLICATE_SCENE");
    expect(within(c).getByTestId("rc3-review-check-why").textContent).toBe(t("rc3_review_check_why_rerun"));
    expect(within(c).queryByTestId("rc3-review-go-to-line")).toBeNull();
    expect(approveWithReason(c)).toBeNull();
    expect(runAgain(c)).toBeTruthy();
  });

  it("R7: a code editing fixes is unchanged: 'Go to line', and no new action", () => {
    renderWorkspace(readyRun({ checkErrors: ["DUPLICATE_ACTOR"], checkErrorRefs: { DUPLICATE_ACTOR: ["S01_B02"] } }), { onRunAgain: vi.fn() });
    const c = card("DUPLICATE_ACTOR");
    expect(within(c).getByTestId("rc3-review-check-why").textContent).toBe(t("rc3_review_check_why_blocking"));
    expect(within(c).getByTestId("rc3-review-go-to-line")).toBeTruthy();
    expect(approveWithReason(c)).toBeNull();
    expect(runAgain(c)).toBeNull();
  });

  it("R8: 'Write the script again' is the toolbar's action, off when it is", () => {
    const onRunAgain = vi.fn();
    const run = readyRun({ checkErrors: ["DUPLICATE_SCENE"], checkErrorRefs: { DUPLICATE_SCENE: ["S01"] } });
    renderWorkspace(run, { onRunAgain, runAgainDisabled: true });
    expect(runAgain(card("DUPLICATE_SCENE"))!.disabled).toBe(true);
    expect(runAgain(card("DUPLICATE_SCENE"))!.title).toBe(t("rc3_review_run_again_hint"));
    cleanup();
    renderWorkspace(run, { onRunAgain });
    fireEvent.click(runAgain(card("DUPLICATE_SCENE"))!);
    expect(onRunAgain).toHaveBeenCalledTimes(1);
  });

  it("R9: without the workflow contract, a warning that does not say approval is blocked, and no reason box", () => {
    config.value = { workflowContract: false };
    renderWorkspace(readyRun({ checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["S02"] } }), { onRunAgain: vi.fn() });
    const c = card("UNKNOWN_LOCATION");
    expect(c.dataset.severity).toBe("warning");
    expect(within(c).getByTestId("rc3-review-check-why").textContent).toBe(t("rc3_review_check_why_noedit_warning"));
    expect(runAgain(c)).toBeTruthy();
    expect(screen.queryByTestId("rc3-review-approve-with-reason")).toBeNull();
  });

  it.each([
    ["approved", { approval }, {}],
    ["outdated", {}, { sourceMatch: "outdated" as const, outdatedReason: "story_changed" as const }],
  ])("R11: an %s run shows none of the new actions", (_name, runExtra, props) => {
    renderWorkspace(readyRun({ checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["S02"] }, ...runExtra }), {
      onRunAgain: vi.fn(),
      ...props,
    });
    expect(screen.queryByTestId("rc3-review-approve-with-reason")).toBeNull();
    expect(screen.queryByTestId("rc3-review-run-again")).toBeNull();
    // Sandbox 2026-12-07: the card asked to "approve with a reason, or write again" with no button to do either.
    expect(within(card("UNKNOWN_LOCATION")).queryByTestId("rc3-review-check-why")).toBeNull();
    expect(card("UNKNOWN_LOCATION").textContent).toContain(t("rc3_review_check_UNKNOWN_LOCATION"));
    expect(within(card("UNKNOWN_LOCATION")).getByTestId("rc3-review-location")).toBeTruthy();
  });

  it("R11: an outdated run with mixed codes promises nothing, not even a reason 'after the others'", () => {
    renderWorkspace(
      readyRun({ checkErrors: ["UNKNOWN_LOCATION", "DUPLICATE_SCENE"], checkErrorRefs: { UNKNOWN_LOCATION: ["S02"], DUPLICATE_SCENE: ["S01"] } }),
      { onRunAgain: vi.fn(), sourceMatch: "outdated", outdatedReason: "story_changed" }
    );
    expect(screen.queryByText(t("rc3_review_reason_after_others"), { exact: false })).toBeNull();
    expect(screen.queryByTestId("rc3-review-check-why")).toBeNull();
  });

  it("a place that is not a link reads as text, not as a chip that looks pressable", () => {
    renderWorkspace(readyRun({ checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["S01", "S02"] } }), { onRunAgain: vi.fn() });
    const places = within(card("UNKNOWN_LOCATION")).getAllByTestId("rc3-review-location");
    expect(places).toHaveLength(2);
    for (const place of places) {
      expect(place.tagName).toBe("SPAN");
      expect(place.className).not.toMatch(/\bborder\b|rounded-full/);
    }
    expect(places[0].textContent).toMatch(/,$/);
    expect(places[1].textContent).not.toMatch(/,$/);
  });
});

function interpolate2(template: string, n: number) {
  return template.replace("{n}", String(n));
}

describe("#1093: a blocked run says why no script was written and offers a new one", () => {
  const issue = (code: string, path: string, message: string) => ({ code, path, message, repair_owner: "storypack" });
  // eslint-disable-next-line mithril/no-raw-hangul -- test fixture: the model's own message, shown verbatim, not UI text
  const LOCATION_MESSAGE = "StoryPack에 정의된 장소가 없습니다.";
  // The sandbox shape: 02 blocked after a story reading with no places.
  const scriptBlocked = (extra: Partial<Rc3Run> = {}) =>
    toRc3Run("run-b", {
      status: "blocked",
      storyPack: { locations: [], unknowns: ["the specific place name", "  "] },
      scriptIssues: [issue("MISSING_LOCATION_DATA", "StoryPack.locations", LOCATION_MESSAGE)],
      ...extra,
    } as Partial<Rc3Run>);
  const storyBlocked = () =>
    toRc3Run("run-s", { status: "blocked", storyIssues: [issue("NO_STORY", "source", "Nothing to read.")] } as Partial<Rc3Run>);

  it("R4, R9: the panel gives the reason, the unknowns, the help and the action; the checks do not repeat it", () => {
    const onRunAgain = vi.fn();
    renderWorkspace(
      scriptBlocked({
        scriptIssues: [
          issue("MISSING_LOCATION_DATA", "StoryPack.locations", LOCATION_MESSAGE),
          issue("CANNOT_ADAPT_SOURCE", "", "Too little happens."),
        ],
      }),
      { onRunAgain }
    );
    const panel = screen.getByTestId("rc3-blocked-panel");
    expect(panel.dataset.step).toBe("script");
    expect(within(screen.getByTestId("script-blocked-scroll")).getByTestId("rc3-blocked-panel")).toBe(panel);
    expect(panel.textContent).toContain(t("rc3_blocked_title_script"));
    const issues = within(panel).getAllByTestId("rc3-blocked-issue");
    expect(issues).toHaveLength(2);
    expect(issues[0].textContent).toContain(LOCATION_MESSAGE);
    expect(issues[0].textContent).toContain("MISSING_LOCATION_DATA · StoryPack.locations");
    expect(issues[1].textContent).toContain("Too little happens.");
    expect(issues[1].textContent).toContain("CANNOT_ADAPT_SOURCE");
    expect(issues[1].textContent).not.toContain(" · ");
    const unknowns = within(panel).getByTestId("rc3-blocked-unknowns");
    expect(within(unknowns).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["the specific place name"]);
    expect(within(panel).getByTestId("rc3-blocked-help").textContent).toBe(t("rc3_blocked_help"));
    expect(within(panel).getByTestId("rc3-review-run-again")).toBeTruthy();

    expect(screen.getByText(t("rc3_script_status_blocked"))).toBeTruthy();
    expect(screen.queryByTestId("rc3-review-scriptNote")).toBeNull();
    expect(screen.getByTestId("rc3-review-summary").textContent).toContain(t("rc3_review_summary_no_script"));
    expect(screen.queryByTestId("script-approval-footer")).toBeNull();
  });

  it("R5: a run stopped at the story reading names it, has no unknowns, and never reads 'no issues'", () => {
    renderWorkspace(storyBlocked(), { onRunAgain: vi.fn() });
    const panel = screen.getByTestId("rc3-blocked-panel");
    expect(panel.dataset.step).toBe("story");
    expect(panel.textContent).toContain(t("rc3_blocked_title_story"));
    expect(panel.textContent).toContain("Nothing to read.");
    expect(within(panel).queryByTestId("rc3-blocked-unknowns")).toBeNull();
    expect(screen.queryByTestId("rc3-review-storyNote")).toBeNull();
    const summary = screen.getByTestId("rc3-review-summary").textContent;
    expect(summary).toContain(t("rc3_review_summary_no_script"));
    expect(summary).not.toContain(t("rc3_review_summary_clear"));
  });

  it("R6: the story reading's note stays a card; the script writer's reason is only in the panel", () => {
    renderWorkspace(scriptBlocked({ storyIssues: [issue("READ_NOTE", "", "A note from the reading.")] }));
    expect(screen.getAllByTestId("rc3-review-storyNote")).toHaveLength(1);
    expect(screen.queryByTestId("rc3-review-scriptNote")).toBeNull();
    expect(screen.getByTestId("rc3-blocked-panel").textContent).not.toContain("A note from the reading.");
  });

  it("R7: 'Write the script again' runs once per press, is off when the toolbar's is, and is absent without the action", () => {
    const onRunAgain = vi.fn();
    renderWorkspace(scriptBlocked(), { onRunAgain });
    fireEvent.click(screen.getByTestId("rc3-review-run-again"));
    expect(onRunAgain).toHaveBeenCalledTimes(1);
    cleanup();

    renderWorkspace(scriptBlocked(), { onRunAgain, runAgainDisabled: true });
    expect((screen.getByTestId("rc3-review-run-again") as HTMLButtonElement).disabled).toBe(true);
    cleanup();

    renderWorkspace(scriptBlocked());
    expect(screen.getByTestId("rc3-blocked-panel")).toBeTruthy();
    expect(screen.queryByTestId("rc3-review-run-again")).toBeNull();
  });

  it("R10: more than five unknowns show five and how many more", () => {
    renderWorkspace(scriptBlocked({ storyPack: { locations: [], unknowns: ["u1", "u2", "u3", "u4", "u5", "u6", "u7"] } }));
    const unknowns = screen.getByTestId("rc3-blocked-unknowns");
    expect(within(unknowns).getAllByRole("listitem")).toHaveLength(5);
    expect(unknowns.textContent).toContain(interpolate2(t("rc3_blocked_unknowns_more"), 2));
  });

  it("a ready run has no panel", () => {
    renderWorkspace(readyRun(), { onRunAgain: vi.fn() });
    expect(screen.queryByTestId("rc3-blocked-panel")).toBeNull();
    expect(screen.queryByTestId("script-blocked-scroll")).toBeNull();
  });
});

describe("#1100: a run that did not finish, in the workspace", () => {
  const failedRun = () =>
    toRc3Run("f", { status: "failed", error: { stage: "rc3_adaptation_script", message: "schema broke" } } as Partial<Rc3Run>);
  const stoppedRun = () => toRc3Run("s", { status: "failed", error: { stage: null, message: "cancelled" } } as Partial<Rc3Run>);

  it("R9: a failed run shows the yellow pill and the failed panel in the no-script body, the error only under Details", () => {
    const onRunAgain = vi.fn();
    renderWorkspace(failedRun(), { onRunAgain });
    const editor = screen.getByTestId("script-editor");
    expect(within(editor).getByText(t("rc3_script_status_failed")).className).toContain("text-status-draft");
    const panel = within(screen.getByTestId("script-blocked-scroll")).getByTestId("rc3-failed-panel");
    expect(panel.dataset.kind).toBe("failed");
    expect(panel.textContent).toContain(t("rc3_failed_title"));
    expect(panel.textContent).toContain(t("rc3_failed_body"));
    const details = within(panel).getByTestId("rc3-failed-details") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(details.textContent).toContain("schema broke");
    expect(details.textContent).toContain("rc3_adaptation_script");
    expect(editor.querySelector('[class*="status-failed"]')).toBeNull();
    fireEvent.click(within(panel).getByTestId("rc3-review-run-again"));
    expect(onRunAgain).toHaveBeenCalledTimes(1);
  });

  it("R10: a stopped run shows a grey \"Stopped\" and the stopped panel, never \"cancelled\"", () => {
    renderWorkspace(stoppedRun(), { onRunAgain: vi.fn(), runAgainDisabled: true });
    expect(screen.getByText(t("rc3_script_status_stopped")).className).toContain("text-ink-muted");
    const panel = screen.getByTestId("rc3-failed-panel");
    expect(panel.dataset.kind).toBe("stopped");
    expect(panel.textContent).toContain(t("rc3_stopped_title"));
    expect(panel.textContent).toContain(t("rc3_stopped_body"));
    expect((within(panel).getByTestId("rc3-review-run-again") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByTestId("rc3-failed-details")).toBeNull();
    expect(screen.queryByText(/cancelled/)).toBeNull();
  });

  it("keeps a ready run's look: green pill, no failed panel", () => {
    renderWorkspace(readyRun());
    expect(screen.getByText(t("rc3_script_status_ready")).className).toContain("text-status-completed");
    expect(screen.queryByTestId("rc3-failed-panel")).toBeNull();
  });
});

describe("what the video leaves out (19 Dec 2026)", () => {
  const story = "Long ago there was a vow.\nShe opened the gate.\nThe winter ended.";
  const beats = (...refs: string[]) => refs.map((ref, i) => ({ beat_id: `S01_B0${i + 1}`, text: "x", actor_refs: [], source_refs: [ref] }));
  const source = { partIndex: 0, textDigest: "t", paragraphCount: 3, paragraphSplit: "line" as const };
  const written = (refs: string[], extra: Partial<Rc3Run> = {}) =>
    readyRun({ source, script: { scenes: [{ scene_id: "S01", location_ref: "L1", beats: beats(...refs) }] }, ...extra } as Partial<Rc3Run>);
  const approve = () => within(footer()).getByRole("button", { name: t("rc3_script_approve") }) as HTMLButtonElement;

  it("a lost opening stands above the script, and approving waits for the person's yes", () => {
    const onApprove = renderWorkspace(written(["P0002", "P0003"]), { sourceText: story });
    const panel = within(screen.getByTestId("script-editor-scroll")).getByTestId("left-out");
    expect(panel.parentElement?.firstElementChild).toBe(panel);
    expect(panel.closest("details")).toBeNull();
    expect(panel.textContent).toContain(t("rc3_left_out_opening"));
    expect(panel.textContent).toContain("Long ago there was a vow.");
    openReview();
    expect(approve().disabled).toBe(true);
    fireEvent.click(screen.getByTestId("left-out-consent"));
    expect(approve().disabled).toBe(false);
    fireEvent.click(approve());
    expect(onApprove).toHaveBeenCalledTimes(1);
  });

  it("a lost part in the middle is shown and asks for nothing", () => {
    renderWorkspace(written(["P0001", "P0003"]), { sourceText: story });
    expect(screen.getByTestId("left-out").textContent).toContain("She opened the gate.");
    openReview();
    expect(screen.queryByTestId("left-out-consent")).toBeNull();
    expect(approve().disabled).toBe(false);
  });

  it("the reason box is no way around the yes", async () => {
    const run = written(["P0002"], { checkErrors: ["UNKNOWN_LOCATION"], checkErrorRefs: { UNKNOWN_LOCATION: ["S01"] } });
    const onApprove = renderWorkspace(run, { sourceText: story });
    fireEvent.click(within(screen.getByTestId("rc3-review-check-UNKNOWN_LOCATION")).getByTestId("rc3-review-approve-with-reason"));
    fireEvent.change(screen.getByTestId("script-approve-anyway-reason"), { target: { value: "The place is set later" } });
    fireEvent.click(screen.getByTestId("script-approve-anyway-button"));
    expect(await screen.findByText(t("rc3_left_out_consent_needed"))).toBeTruthy();
    expect(onApprove).not.toHaveBeenCalled();
  });

  it("an approved script shows none of it", () => {
    const approval = { scriptDigest: "d1", approvedBy: { id: "u1", name: "PD" }, approvedAt: { toDate: () => new Date(0) } as never };
    renderWorkspace(written(["P0002"], { approval }), { sourceText: story });
    expect(screen.queryByTestId("left-out")).toBeNull();
  });
});
