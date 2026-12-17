// @vitest-environment jsdom
/**
 * Stream C: the Direction review's "Story flow checks" and "Time per shot" panels. Nothing without data, no crash on a
 * partial record, a plain line when the allocation was skipped, calm notes (never an error look). Invented stories only.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { interpolate, translate, type TranslationKey } from "@/lib/i18n";
import type { Rc3Direction } from "../../services/firestore/types";
import { ShotTimePanel, StoryFlowPanel } from "./StoryFlowPanel";

afterEach(() => {
  cleanup();
  localStorage.removeItem("language_override");
});

const ko = (key: TranslationKey) => translate(key, "ko");
const en = (key: TranslationKey) => translate(key, "en");

const direction = (over: Partial<Rc3Direction> = {}) =>
  ({
    id: "d1",
    direction: { shots: [{ shot_id: "S02_SH01", scene_id: "S02_DAM", primary_beat_ids: ["S02_B02"] }] },
    ...over,
  }) as unknown as Rc3Direction;

const flow = {
  warnings: [
    {
      code: "KNOWLEDGE_BEFORE_LEARNED", ref: "S02_B02",
      detail: { name: "Mira", fact: "The dam will flood the orchard.", sceneId: "S02_DAM", source: "script" },
    },
    { code: "TRANSITION_WITHOUT_REASON", ref: "S02_DAM", detail: { from: "S01_ORCHARD", to: "S02_DAM" } },
  ],
};

const allocation = {
  targetSec: 20,
  totalSec: 20,
  verdict: "fits",
  beats: [{ beatId: "B004", role: "climax" }, { beatId: "B005", role: "resolution" }],
  shots: [
    { slot: "S01_ORCHARD.1", sceneId: "S01_ORCHARD", seconds: 10, beatIds: ["B004"], now: "Mira opens the gate.", climax: true },
    { slot: "S02_END.1", sceneId: "S02_END", seconds: 10, beatIds: ["B005"], now: "The orchard drowns." },
  ],
};

const show = (node: React.ReactNode, language: "ko" | "en" = "en") => {
  localStorage.setItem("language_override", language);
  return render(<LanguageProvider>{node}</LanguageProvider>);
};

describe("StoryFlowPanel", () => {
  it("renders nothing without notes", () => {
    const { container } = show(<StoryFlowPanel direction={direction()} />);
    expect(container.textContent).toBe("");
    cleanup();
    const partial = show(<StoryFlowPanel direction={direction({ continuity: { warnings: [{ code: "SOMETHING_NEW" }, null] } as never })} />);
    expect(partial.container.textContent).toBe("");
  });

  it("groups the notes by kind, each a plain sentence with where it is, in a calm look", () => {
    const open = vi.fn();
    show(<StoryFlowPanel direction={direction({ continuity: flow as never })} onOpenShot={open} />);
    const panel = screen.getByTestId("story-flow-checks");
    expect(panel.textContent).toContain(en("rc4_flow_hint"));
    const knowledge = screen.getByTestId("story-flow-group-knowledge");
    expect(knowledge.textContent).toContain(interpolate(en("rc4_flow_knowledge"), { name: "Mira", fact: "The dam will flood the orchard." }));
    expect(within(knowledge).getByText(interpolate(en("rc3_source_checks_where"), { where: "2 · Dam" }))).toBeTruthy();
    fireEvent.click(within(knowledge).getByRole("button", { name: interpolate(en("rc3_shot_label"), { scene: "2", shot: "1" }) }));
    expect(open).toHaveBeenCalledWith("S02_SH01");
    expect(screen.getByTestId("story-flow-group-scene_change").textContent).toContain(en("rc4_flow_group_scene_change"));
    // No ids, no error colours.
    expect(panel.textContent).not.toMatch(/KNOWLEDGE_|S02_B02|S02_DAM/);
    expect(panel.innerHTML).not.toMatch(/status-failed|status-draft/);
  });

  it("speaks Korean to a Korean reader", () => {
    show(<StoryFlowPanel direction={direction({ continuity: flow as never })} />, "ko");
    expect(screen.getByText(ko("rc4_flow_title"))).toBeTruthy();
    expect(screen.getByTestId("story-flow-group-knowledge").textContent).toContain(ko("rc4_flow_group_knowledge"));
  });
});

describe("ShotTimePanel", () => {
  it("renders nothing without the record or with nothing readable", () => {
    expect(show(<ShotTimePanel direction={direction()} />).container.textContent).toBe("");
    cleanup();
    expect(show(<ShotTimePanel direction={direction({ beatAllocation: { shots: [{ sceneId: "S1" }] } as never })} />).container.textContent).toBe("");
  });

  it("says plainly that a skipped allocation keeps each shot's own length", () => {
    show(<ShotTimePanel direction={direction({ beatAllocation: { skipped: "TOO_MANY_SCENES_FOR_TARGET", targetSec: 20 } as never })} />);
    expect(screen.getByTestId("shot-time-skipped").textContent).toBe(interpolate(en("rc4_shot_time_skipped"), { n: 20 }));
    expect(document.body.textContent).not.toContain("TOO_MANY_SCENES_FOR_TARGET");
  });

  it("lists each shot's time and moment, marks the climax and the ending, and gives the total against the target", () => {
    show(<ShotTimePanel direction={direction({ beatAllocation: allocation as never })} />);
    const rows = screen.getAllByTestId("shot-time-row");
    expect(rows).toHaveLength(2);
    expect(rows[0].getAttribute("data-climax")).toBe("true");
    expect(rows[0].textContent).toContain("Mira opens the gate.");
    expect(rows[0].textContent).toContain(en("rc3_story_plan_part_climax"));
    expect(rows[1].getAttribute("data-resolution")).toBe("true");
    expect(rows[1].textContent).toContain(en("rc3_story_plan_part_resolution"));
    expect(screen.getByTestId("shot-time-total").textContent).toBe(interpolate(en("rc4_shot_time_total"), { total: 20, target: 20 }));
    expect(screen.getByTestId("shot-time-verdict").textContent).toBe(en("rc4_shot_time_fits"));
  });

  it("shows a partial record without a target or a verdict", () => {
    show(<ShotTimePanel direction={direction({ beatAllocation: { shots: [{ sceneId: "S1", seconds: 5 }] } as never })} />, "ko");
    expect(screen.getAllByTestId("shot-time-row")).toHaveLength(1);
    expect(screen.getByTestId("shot-time-total").textContent).toBe(interpolate(ko("rc4_shot_time_total_only"), { total: 5 }));
    expect(screen.queryByTestId("shot-time-verdict")).toBeNull();
  });
});
