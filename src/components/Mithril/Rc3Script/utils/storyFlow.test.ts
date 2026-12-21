/**
 * Stream C: the story plan's notes on a direction (story flow, time per shot), read for the Direction review. Missing,
 * partial and skipped records read as nothing or as plainly as they can; nothing throws. Invented stories only.
 */
import { describe, expect, it } from "vitest";
import { interpolate, translate, type TranslationKey } from "@/lib/i18n";
import type { Rc3Direction } from "../../services/firestore/types";
import { groupStoryFlow, readShotTime, readStoryFlow, shotTimeLabel, shotTimeVerdict, storyFlowGroup, storyFlowText } from "./storyFlow";

const en = (key: TranslationKey) => translate(key, "en");
const ko = (key: TranslationKey) => translate(key, "ko");

const shots = [
  { shot_id: "S01_SH01", scene_id: "S01_ORCHARD", primary_beat_ids: ["S01_B01"] },
  { shot_id: "S02_SH01", scene_id: "S02_DAM", primary_beat_ids: ["S02_B01", "S02_B02"] },
  { shot_id: "S02_SH02", scene_id: "S02_DAM", primary_beat_ids: ["S02_B03"] },
];

const dir = (over: Partial<Rc3Direction>) =>
  ({ direction: { shots }, ...over }) as unknown as Pick<Rc3Direction, "continuity" | "direction" | "beatAllocation">;

/** A backend record of an invented orchard story (the shape `continuity.Reader.record` stores). */
const continuity = {
  version: "rc4.continuity.v1",
  warnings: [
    {
      code: "KNOWLEDGE_BEFORE_LEARNED", level: "warning", ref: "S02_B02",
      detail: { characterId: "mira", name: "Mira", fact: "The dam will flood the orchard.", learnedIn: "B004", sceneId: "S02_DAM", source: "script" },
      message: { ko: "미라 …", en: "Mira …" },
    },
    {
      code: "KNOWLEDGE_BEFORE_LEARNED", level: "warning", ref: "S02_SH02",
      detail: { name: "Mira", fact: "The dam will flood the orchard.", sceneId: "S02_DAM", source: "direction" },
      message: { ko: "", en: "" },
    },
    { code: "TRANSITION_WITHOUT_REASON", ref: "S02_DAM", detail: { from: "S01_ORCHARD", to: "S02_DAM" }, message: { ko: "장면 2", en: "Scene 2" } },
    {
      code: "PAYOFF_SETUP_MISSING", ref: "B006",
      detail: { setup: "B002", payoff: "B006", setupEvent: "Mira hides the key.", payoffEvent: "Mira opens the gate.", sceneIds: ["S02_DAM"] },
    },
    // An older record: no event in the detail, the scene from the emotions list, the backend's sentence.
    { code: "EMOTION_WITHOUT_CAUSE", ref: "B003", detail: { beatId: "B003" }, message: { ko: "감정이 갑자기 커집니다.", en: "The emotion jumps." } },
    { code: "PLACE_DRIFT", ref: "S01_SH01", detail: { sceneId: "S01_ORCHARD" }, message: { ko: "장소가 바뀌었어요.", en: "The place changed." } },
    { code: "SOMETHING_NEW", ref: null, detail: {}, message: { ko: "", en: "" } },
    "not a note",
    { level: "warning" },
  ],
  emotions: [{ beatId: "B003", sceneIds: ["S01_ORCHARD"] }],
};

describe("readStoryFlow", () => {
  it("reads nothing from a direction without the record, or with a broken one", () => {
    expect(readStoryFlow(dir({}))).toEqual([]);
    expect(readStoryFlow(dir({ continuity: null }))).toEqual([]);
    expect(readStoryFlow(dir({ continuity: { warnings: "nope" } as never }))).toEqual([]);
    expect(readStoryFlow({ continuity: { warnings: [] }, direction: null } as never)).toEqual([]);
  });

  it("finds the scene and the shots each note concerns, by kind", () => {
    const notes = readStoryFlow(dir({ continuity: continuity as never }));
    expect(notes.map((n) => [n.code, n.group, n.sceneIds, n.shotIds])).toEqual([
      ["KNOWLEDGE_BEFORE_LEARNED", "knowledge", ["S02_DAM"], ["S02_SH01"]], // the script line's beat is in shot 1
      ["KNOWLEDGE_BEFORE_LEARNED", "knowledge", ["S02_DAM"], ["S02_SH02"]], // an acting note names its shot
      ["TRANSITION_WITHOUT_REASON", "scene_change", ["S02_DAM"], []],
      ["PAYOFF_SETUP_MISSING", "setup_payoff", ["S02_DAM"], []],
      ["EMOTION_WITHOUT_CAUSE", "emotion", ["S01_ORCHARD"], []],
      ["PLACE_DRIFT", "place", ["S01_ORCHARD"], ["S01_SH01"]],
      ["SOMETHING_NEW", "other", [], []],
    ]);
  });

  it("works on a direction whose shots are missing", () => {
    const notes = readStoryFlow({ continuity, direction: null } as never);
    expect(notes[0].shotIds).toEqual([]);
    expect(notes[0].sceneIds).toEqual(["S02_DAM"]);
  });

  it("groups codes by kind", () => {
    expect(storyFlowGroup("LOCATION_JUMP")).toBe("place");
    expect(storyFlowGroup("PAYOFF_BEFORE_SETUP")).toBe("setup_payoff");
    expect(storyFlowGroup("ANYTHING")).toBe("other");
  });
});

describe("storyFlowText", () => {
  const notes = readStoryFlow(dir({ continuity: continuity as never }));
  const t = en;

  it("words each note in the page's own sentence when the record has what it needs", () => {
    expect(storyFlowText(t, notes[0], "en")).toBe(interpolate(en("rc4_flow_knowledge"), { name: "Mira", fact: "The dam will flood the orchard." }));
    expect(storyFlowText(ko, notes[3], "ko")).toBe(
      interpolate(ko("rc4_flow_payoff_missing"), { setup: "Mira hides the key.", payoff: "Mira opens the gate." }),
    );
    expect(storyFlowText(t, notes[2], "en")).toContain("Dam");
    expect(storyFlowText(t, notes[2], "en")).not.toContain("S02_DAM");
  });

  it("falls back to the backend's sentence in the reader's language, and never shows a bare code", () => {
    expect(storyFlowText(ko, notes[4], "ko")).toBe("감정이 갑자기 커집니다.");
    expect(storyFlowText(t, notes[4], "en")).toBe("The emotion jumps.");
    expect(storyFlowText(t, notes[6], "en")).toBe("");
    const grouped = groupStoryFlow(t, notes, "en");
    expect(grouped.map((g) => g.group)).toEqual(["knowledge", "emotion", "scene_change", "setup_payoff", "place"]);
    expect(grouped.flatMap((g) => g.notes).some((n) => n.code === "SOMETHING_NEW")).toBe(false);
  });
});

/** The allocation record of an invented 30 s story (the shape `allocation.allocate` stores). */
const allocation = {
  version: "rc4.beat_alloc.v1",
  targetSec: 30,
  totalSec: 30,
  verdict: "fits",
  climax: { beatId: "B004", sceneIds: ["S02_DAM"] },
  beats: [
    { beatId: "B001", role: "setup", event: "Mira tends the trees." },
    { beatId: "B004", role: "climax", event: "Mira opens the gate." },
    { beatId: "B005", role: "resolution", event: "The orchard drowns." },
  ],
  shots: [
    { slot: "S01_ORCHARD.1", sceneId: "S01_ORCHARD", seconds: 8, beatIds: ["B001"], now: "Mira tends the trees.", climax: false },
    { slot: "S02_DAM.1", sceneId: "S02_DAM", seconds: 6, beatIds: ["B004"], now: "Mira opens the gate.", climax: true },
    { slot: "S02_DAM.2", sceneId: "S02_DAM", seconds: 6, beatIds: ["B004"], now: "Mira opens the gate.", climax: true },
    { slot: "S03_END.1", sceneId: "S03_END", seconds: 10, beatIds: ["B005"], now: "The orchard drowns." },
  ],
};

describe("readShotTime", () => {
  it("reads nothing without the record or without a readable shot", () => {
    expect(readShotTime({})).toBeNull();
    expect(readShotTime({ beatAllocation: null })).toBeNull();
    expect(readShotTime({ beatAllocation: { targetSec: 30 } as never })).toBeNull();
    expect(readShotTime({ beatAllocation: { shots: [{ sceneId: "S1" }, null, { seconds: 4 }] } as never })).toBeNull();
  });

  it("says plainly when the allocation was skipped", () => {
    const time = readShotTime({ beatAllocation: { skipped: "TOO_MANY_SCENES_FOR_TARGET", targetSec: 20, sceneCount: 6 } as never });
    expect(time).toEqual({ kind: "skipped", reason: "TOO_MANY_SCENES_FOR_TARGET", targetSec: 20 });
  });

  it("lists each shot with its time, its part of the story, the climax and the ending", () => {
    const time = readShotTime({ beatAllocation: allocation as never });
    if (time?.kind !== "plan") throw new Error("expected a plan");
    expect(time.rows.map((r) => [r.sceneId, r.number, r.seconds, r.part, r.climax, r.resolution])).toEqual([
      ["S01_ORCHARD", 1, 8, "setup", false, false],
      ["S02_DAM", 1, 6, "climax", true, false],
      ["S02_DAM", 2, 6, "climax", true, false],
      ["S03_END", 1, 10, "resolution", false, true],
    ]);
    expect(time.totalSec).toBe(30);
    expect(shotTimeVerdict(en, time)).toBe(en("rc4_shot_time_fits"));
    expect(shotTimeLabel(en, time.rows[2])).toBe(interpolate(en("rc4_shot_time_shot"), { scene: "2 · Dam", n: 2 }));
  });

  it("reads a partial record: no beats, no total, no verdict, no target", () => {
    const time = readShotTime({ beatAllocation: { shots: [{ sceneId: "S1", seconds: 5 }, { sceneId: "S1", seconds: "x" }, { sceneId: "S2", seconds: 4, climax: true }] } as never });
    if (time?.kind !== "plan") throw new Error("expected a plan");
    expect(time.rows.map((r) => [r.sceneId, r.seconds, r.part, r.climax, r.moment])).toEqual([["S1", 5, null, false, ""], ["S2", 4, null, true, ""]]);
    expect(time.totalSec).toBe(9);
    expect(time.targetSec).toBeNull();
    expect(shotTimeVerdict(en, time)).toBe("");
  });

  it("says how far over or under the chosen length", () => {
    const over = readShotTime({ beatAllocation: { ...allocation, totalSec: 36, verdict: "over" } as never });
    if (over?.kind !== "plan") throw new Error("expected a plan");
    expect(shotTimeVerdict(en, over)).toBe(interpolate(en("rc4_shot_time_over"), { sec: 6 }));
    const under = readShotTime({ beatAllocation: { ...allocation, totalSec: 24, verdict: undefined } as never });
    if (under?.kind !== "plan") throw new Error("expected a plan");
    expect(shotTimeVerdict(en, under)).toBe(interpolate(en("rc4_shot_time_under"), { sec: 6 }));
  });
});
