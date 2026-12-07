import { describe, expect, it } from "vitest";
import { buildReviewItems, indexScript, locate, reviewCounts } from "./reviewItems";
import type { Rc3GlossaryGap } from "./sheets";

/** Step 2 UX: the Review panel's findings, built from what a run already carries; no rule is changed. */

const script = {
  scenes: [
    {
      scene_id: "S01",
      location_ref: "L_STATION",
      beats: [
        { beat_id: "S01_B01", text: "Rain on the platform.", actor_refs: [] },
        { beat_id: "S01_B02", text: "\"The last train.\"", actor_refs: [] },
      ],
    },
    {
      scene_id: "S02",
      location_ref: "L_ROOF",
      beats: [
        { beat_id: "S02_B01", text: "A stranger waits.", actor_refs: ["C_STRANGER"] },
        { beat_id: "S02_B02", text: "\"You came back.\"", actor_refs: ["C_STRANGER"] },
      ],
    },
  ],
};

const run = (extra: Record<string, unknown> = {}) =>
  ({
    status: "ready",
    views: { story: "s", screenplay: "p", scriptDigest: "d" },
    script,
    checkErrors: [],
    checkErrorRefs: {},
    unnamedSpeakerRepairs: [],
    storyIssues: [],
    scriptIssues: [],
    ...extra,
  }) as never;

const build = (extra: Record<string, unknown> = {}, more: Partial<Parameters<typeof buildReviewItems>[0]> = {}) =>
  buildReviewItems({ run: run(extra), gaps: [], outdated: false, workflowContract: true, ...more });

describe("buildReviewItems", () => {
  it("a clean ready run has nothing to review", () => {
    const items = build();
    expect(items).toEqual([]);
    expect(reviewCounts(items)).toEqual({ blocking: 0, review: 0, notes: 0 });
  });

  it("lines shown as narration are worth a look, each with its place", () => {
    const [item] = build({ unnamedSpeakerRepairs: [{ beatId: "S01_B02" }, { beatId: "S09_B09" }] });
    expect(item).toMatchObject({ kind: "unnamedSpeaker", severity: "warning", unplaced: ["S09_B09"] });
    expect(item.kind === "unnamedSpeaker" && item.locations).toEqual([{ beatId: "S01_B02", scene: 1, line: 2 }]);
  });

  it("with the workflow contract on, check errors need attention before approval; off, they are worth a look", () => {
    const refs = { checkErrors: ["VOICEOVER_DISABLED", "UNKNOWN_LOCATION", "SCHEMA:x"], checkErrorRefs: { VOICEOVER_DISABLED: ["S02_B02"], UNKNOWN_LOCATION: ["S02"] } };
    const strict = build(refs);
    expect(strict.map((i) => i.severity)).toEqual(["blocking", "blocking", "blocking"]);
    expect(strict[0]).toMatchObject({ code: "VOICEOVER_DISABLED", locations: [{ beatId: "S02_B02", scene: 2, line: 2 }] });
    // A scene ref opens the scene's first line, said as "scene 2".
    expect(strict[1]).toMatchObject({ code: "UNKNOWN_LOCATION", locations: [{ beatId: "S02_B01", scene: 2, line: null }] });
    expect(strict[2]).toMatchObject({ code: "SCHEMA:x", locations: [], unplaced: [] });

    expect(build(refs, { workflowContract: false }).map((i) => i.severity)).toEqual(["warning", "warning", "warning"]);
  });

  it("a script of an earlier story blocks approval; only for a ready run", () => {
    expect(build({}, { outdated: true, outdatedReason: "glossary_changed" })).toEqual([
      { kind: "outdated", severity: "blocking", reason: "glossary_changed" },
    ]);
    expect(build({ status: "blocked" }, { outdated: true })).toEqual([]);
  });

  it("new names come with every line that uses them and the first line's text; a place at its scenes", () => {
    const gaps: Rc3GlossaryGap[] = [
      { kind: "character", id: "C_STRANGER", name: "Stranger", facts: "" },
      { kind: "background", id: "L_ROOF", name: "Roof", facts: "" },
      { kind: "item", id: "I_LETTER", name: "I_LETTER", facts: "" },
    ];
    const [item] = build({}, { gaps });
    expect(item.kind).toBe("newNames");
    if (item.kind !== "newNames") return;
    expect(item.severity).toBe("warning");
    expect(item.names[0]).toMatchObject({ context: "A stranger waits.", locations: [{ beatId: "S02_B01" }, { beatId: "S02_B02" }] });
    expect(item.names[1].locations).toEqual([{ beatId: "S02_B01", scene: 2, line: null }]);
    expect(item.names[2]).toMatchObject({ locations: [], context: "" });
  });

  it("notes are informational, placed when their path names a line", () => {
    const items = build({
      storyIssues: [{ code: "AMBIGUOUS", path: "events[2]", message: "m1", repair_owner: "input" }],
      scriptIssues: [{ code: "PACING", path: "scenes/S02_B01/text", message: "m2", repair_owner: "pd" }],
    });
    expect(items.map((i) => [i.kind, i.severity])).toEqual([
      ["storyNote", "info"],
      ["scriptNote", "info"],
    ]);
    expect(items[0].kind === "storyNote" && items[0].location).toBeNull();
    expect(items[1].kind === "scriptNote" && items[1].location).toEqual({ beatId: "S02_B01", scene: 2, line: 1 });
  });

  it("a run blocked at the story reading lists nothing: its reason is not a note (#1093)", () => {
    const items = build({ status: "blocked", views: null, checkErrors: ["X"], unnamedSpeakerRepairs: [{ beatId: "S01_B01" }], storyIssues: [{ code: "M", path: "", message: "", repair_owner: "" }] });
    expect(items).toEqual([]);
  });

  it("a run blocked at the script writer keeps the story reading's notes, not the reason (#1093)", () => {
    const items = build({
      status: "blocked",
      views: null,
      script: null,
      storyPack: { locations: [] },
      storyIssues: [{ code: "NOTE", path: "", message: "", repair_owner: "" }],
      scriptIssues: [{ code: "MISSING_LOCATION_DATA", path: "StoryPack.locations", message: "", repair_owner: "storypack" }],
    });
    expect(items.map((i) => i.kind)).toEqual(["storyNote"]);
  });

  it("counts blocking items, items to review (with the story checks' warnings) and notes", () => {
    const items = build(
      { checkErrors: ["UNKNOWN_ACTOR"], unnamedSpeakerRepairs: [{ beatId: "S01_B01" }], scriptIssues: [{ code: "P", path: "", message: "", repair_owner: "" }] },
      { outdated: true }
    );
    expect(reviewCounts(items, { warnings: 2, notes: 1 })).toEqual({ blocking: 2, review: 3, notes: 2 });
  });
});

describe("locate", () => {
  it("finds lines and scenes, and nothing else", () => {
    const index = indexScript(script as never);
    expect(locate(index, "S01_B01")).toEqual({ beatId: "S01_B01", scene: 1, line: 1 });
    expect(locate(index, "S01")).toEqual({ beatId: "S01_B01", scene: 1, line: null });
    expect(locate(index, "S07_B01")).toBeNull();
    expect(locate(indexScript(null), "S01_B01")).toBeNull();
  });
});
