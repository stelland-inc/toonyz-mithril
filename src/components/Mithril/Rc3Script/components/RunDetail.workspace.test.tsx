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
        <RunDetail run={run} onApprove={onApprove} projectId="p1" layout="workspace" {...props} />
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
  it("renders the document and the checks as the grid's centre and right cells, each with its own scroll", () => {
    renderWorkspace(readyRun(), { banner: <p>BANNER</p> });
    const editor = screen.getByTestId("script-editor");
    const review = screen.getByTestId("script-review-column");
    expect(editor.className).toContain("[grid-area:center]");
    expect(review.className).toContain("[grid-area:right]");
    expect(review.className).toContain("xl:overflow-y-auto");
    expect(screen.getByTestId("script-editor-scroll").className).toContain("overflow-y-auto");
    // The page's banner sits in the document cell; the document has no scroll of its own inside the editor's.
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
    fireEvent.click(within(footer()).getByText(t("rc3_approve_and_start_direction")));
    expect(onApprove).toHaveBeenCalledTimes(1);
  });

  it("check errors with the workflow contract: what to resolve, with links; the button stays (the server decides)", () => {
    renderWorkspace(readyRun({ checkErrors: ["VOICEOVER_DISABLED", "SCHEMA:x"], checkErrorRefs: { VOICEOVER_DISABLED: ["S01_B02"] } }));
    expect(screen.getByTestId("rc3-review-summary").textContent).toContain(interpolate2(t("rc3_review_summary_blocking_many"), 2));
    openReview();
    const attention = within(footer()).getByTestId("approval-attention");
    expect(attention.textContent).toContain(t("rc3_review_check_VOICEOVER_DISABLED"));
    expect(attention.textContent).toContain(t("rc3_review_check_SCHEMA"));
    fireEvent.click(within(attention).getByRole("button"));
    expect(screen.getByTestId("beat-editor").dataset.focus).toBe("S01_B02");
    expect(within(footer()).getByText(t("rc3_approve_and_start_direction"))).toBeTruthy();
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
    expect(screen.queryByText(t("rc3_approve_and_start_direction"))).toBeNull();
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
    renderWorkspace(readyRun(), { onNext: vi.fn() });
    expect(screen.queryByText(t("rc3_approve_and_start_direction"))).toBeNull();
    expect(screen.queryByText(t("mithril_next"))).toBeNull();
    expect(within(footer()).getByText(t("rc3_script_story_go_review"))).toBeTruthy();
    fireEvent.click(within(footer()).getByRole("button", { name: t("rc3_script_review_tab") }));
    expect(screen.getByTestId("beat-editor")).toBeTruthy();
    expect(within(footer()).getByText(t("rc3_approve_and_start_direction"))).toBeTruthy();
  });

  it("the decision sits under the document, and the right column has no Approval panel", () => {
    renderWorkspace(readyRun());
    openReview();
    expect(screen.getByTestId("script-editor").contains(footer())).toBe(true);
    expect(screen.getByTestId("script-editor-scroll").contains(footer())).toBe(false);
    expect(within(screen.getByTestId("script-review-column")).queryByText(t("rc3_ws_approval"))).toBeNull();
    expect(within(screen.getByTestId("script-review-column")).queryByText(t("rc3_approve_and_start_direction"))).toBeNull();
  });

  it("Next under the rows is off with its reason, and on without one", () => {
    const onNext = vi.fn();
    renderWorkspace(readyRun(), { onNext, nextBlockedReason: "NOT YET" });
    openReview();
    const next = () => within(footer()).getByRole("button", { name: t("mithril_next") }) as HTMLButtonElement;
    expect(next().disabled).toBe(true);
    expect(within(footer()).getByText("NOT YET")).toBeTruthy();
    cleanup();
    renderWorkspace(readyRun(), { onNext });
    openReview();
    fireEvent.click(next());
    expect(onNext).toHaveBeenCalledTimes(1);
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

function interpolate2(template: string, n: number) {
  return template.replace("{n}", String(n));
}
