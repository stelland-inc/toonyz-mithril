import { describe, expect, it } from "vitest";
import type { Rc3Frame } from "../../services/firestore/types";
import { keyframeQuality, seenHair } from "./keyframeQuality";

// Invented people and shots only. The shapes are the ones the server stores on a frame (rc3_visual_qa.check,
// rc4_visual_facts.verdict): items with kinds, answers by id, findings.

const plan = (over: Record<string, unknown> = {}) => ({
  media: "keyframe",
  model: "m",
  level: "ok",
  asked: 4,
  passed: 4,
  unsure: 0,
  items: [
    { id: "q1", kind: "crowd", severity: "hard" },
    { id: "q2", kind: "record_hair", severity: "soft", about: "C_MINA" },
    { id: "q3", kind: "place", severity: "soft" },
    { id: "q4", kind: "story", severity: "soft" },
  ],
  answers: [
    { id: "q1", answer: "yes" },
    { id: "q2", answer: "yes", hair_colour: "black", hair_length: "medium" },
    { id: "q3", answer: "yes" },
    { id: "q4", answer: "yes" },
  ],
  findings: [],
  ...over,
});

const facts = (over: Record<string, unknown> = {}) => ({
  status: "passed",
  items: [
    { id: "q1", kind: "fact_door_swing", subject: "door_a" },
    { id: "q2", kind: "fact_angle", subject: "camera" },
    { id: "q3", kind: "fact_hair_colour", subject: "C_MINA" },
    { id: "q4", kind: "fact_beyond_hidden", subject: "door_a" },
  ],
  answers: [
    { id: "q1", choice: "toward_camera" },
    { id: "q2", choice: "level" },
    { id: "q3", choice: "black" },
    { id: "q4", choice: "no" },
  ],
  findings: [],
  ...over,
});

const frame = (over: Record<string, unknown> = {}): Rc3Frame =>
  ({ shotId: "S01_SH01", status: "done", imageKey: "k1", visualQa: plan(), visualFacts: facts(), ...over }) as unknown as Rc3Frame;

const statusOf = (f: Rc3Frame, category: string, scene: { shotId: string; frame: Rc3Frame | undefined }[] = []) =>
  keyframeQuality(f, scene).parts.find((p) => p.category === category)!;

describe("keyframeQuality", () => {
  it("gives no verdict before any check is stored", () => {
    expect(keyframeQuality(frame({ visualQa: null, visualFacts: null })).overall).toBeNull();
    expect(keyframeQuality(undefined).overall).toBeNull();
  });

  it("passes what was asked and answered as expected, and leaves unasked parts to a person", () => {
    const report = keyframeQuality(frame());
    expect(report.overall).toBe("pass");
    expect(statusOf(frame(), "character").status).toBe("pass");
    expect(statusOf(frame(), "spatial").status).toBe("pass");
    expect(statusOf(frame(), "camera").status).toBe("pass");
    const visual = statusOf(frame(), "visual");
    expect(visual.status).toBe("needs_review");
    expect(visual.checked).toBe(false);
    expect(visual.reasons[0].kind).toBe("not_checked");
  });

  it("counts a comic's drawn effects as a fault of the picture itself", () => {
    const f = frame({
      visualQa: plan({
        level: "hard",
        findings: [{ id: "q2", kind: "effects", severity: "hard", question: "Is any comic effect mark drawn in?", expected: "no", seen: "shake lines beside the phone", correction: "" }],
      }),
    });
    expect(statusOf(f, "visual").status).toBe("fail");
    expect(statusOf(f, "character").status).toBe("pass");
  });

  it("fails a person whose hair is wrong even where the plan check calls it soft", () => {
    // The real failure: the plan check listed the wrong hair as a soft note and the card read "passed".
    const f = frame({
      visualQa: plan({
        level: "soft",
        findings: [{ id: "q2", kind: "record_hair", severity: "soft", question: "Does Mina's hair look like this?", expected: "yes", seen: "brown long hair", correction: "" }],
      }),
    });
    expect(statusOf(f, "character").status).toBe("fail");
    expect(keyframeQuality(f).overall).toBe("fail");
  });

  it("fails a fact check finding and says the owner accepted it once they did", () => {
    const finding = { id: "q4", kind: "fact_beyond_hidden", severity: "hard", question: "Can you see the bed through it?", seen: "a bed" };
    const failed = frame({ visualFacts: facts({ status: "owner_review", findings: [finding] }) });
    expect(statusOf(failed, "spatial").status).toBe("fail");
    const accepted = frame({
      visualFacts: facts({ status: "owner_review", findings: [finding], ownerAccepted: { imageKey: "k1", reason: "fine" } }),
    });
    expect(statusOf(accepted, "spatial").status).toBe("warning");
    expect(statusOf(accepted, "spatial").reasons[0].kind).toBe("accepted");
    // An acceptance of an older picture does not count for this one.
    const older = frame({
      visualFacts: facts({ status: "owner_review", findings: [finding], ownerAccepted: { imageKey: "k0", reason: "fine" } }),
    });
    expect(statusOf(older, "spatial").status).toBe("fail");
  });

  it("warns on a soft plan finding that is not about who a person is", () => {
    const f = frame({
      visualQa: plan({ level: "soft", findings: [{ id: "q4", kind: "story", severity: "soft", question: "Close enough to talk?", expected: "yes", seen: "far apart", correction: "" }] }),
    });
    expect(statusOf(f, "storytelling").status).toBe("warning");
    expect(keyframeQuality(f).overall).toBe("warning");
  });

  it("needs review when a check could not run or could not tell", () => {
    const notRun = frame({ visualFacts: { status: "unchecked", error: "timeout" } });
    expect(statusOf(notRun, "spatial").status).toBe("needs_review");
    expect(keyframeQuality(notRun).overall).toBe("needs_review");
    const unsure = frame({ visualQa: plan({ answers: [{ id: "q3", answer: "unsure", seen: "dark" }] }) });
    expect(statusOf(unsure, "location").status).toBe("needs_review");
  });

  it("fails continuity when the same person has other hair in another picture of the scene", () => {
    // The real failure: black hair in one shot, brown in the next, each judged alone.
    const here = frame({
      imageKey: "k2",
      visualFacts: facts({ answers: [{ id: "q3", choice: "brown" }] }),
      visualQa: plan({ answers: [{ id: "q2", answer: "no", hair_colour: "brown", hair_length: "long" }] }),
    });
    const before = frame({ shotId: "S01_SH00", imageKey: "k1" });
    const part = statusOf(here, "continuity", [{ shotId: "S01_SH00", frame: before }]);
    expect(part.status).toBe("fail");
    expect(part.reasons[0]).toMatchObject({ kind: "scene_change", shotId: "S01_SH00" });
    expect(part.reasons[0].text).toContain("colour brown here, black there");
    expect(part.reasons[0].text).toContain("length long here, medium there");
    // The same hair in both pictures: continuity checked and passed.
    const same = statusOf(frame({ imageKey: "k3" }), "continuity", [{ shotId: "S01_SH00", frame: before }]);
    expect(same.status).toBe("pass");
    expect(same.checked).toBe(true);
  });

  it("reads hair from the fact check first, then the plan check, never an unsure answer", () => {
    const f = frame({
      visualFacts: facts({ answers: [{ id: "q3", choice: "unsure" }] }),
      visualQa: plan({ answers: [{ id: "q2", answer: "yes", hair_colour: "black", hair_length: "unsure" }] }),
    });
    expect(seenHair(f)).toEqual({ C_MINA: { colour: "black" } });
  });
});

describe("keyframeQuality: the plan's own continuity note", () => {
  it("warns when the plan had to stand someone elsewhere than in the previous shot", () => {
    const f = frame({
      worldModel: { findings: [{ code: "WORLD_MOVED_SINCE_PREVIOUS", entityIds: ["C_MINA"], previousShot: "S01_SH00" }] },
    });
    const part = keyframeQuality(f, [], (id) => (id === "C_MINA" ? "Mina" : id)).parts.find((p) => p.category === "continuity")!;
    expect(part.status).toBe("warning");
    expect(part.reasons[0]).toMatchObject({ kind: "moved", text: "Mina", shotId: "S01_SH00" });
    // other plan findings are not continuity notes
    const other = frame({ worldModel: { findings: [{ code: "WORLD_NO_PICTURE" }] } });
    expect(keyframeQuality(other).parts.find((p) => p.category === "continuity")!.status).toBe("needs_review");
  });
});

describe("keyframeQuality: review findings H-3, M-4, M-6", () => {
  it("reads the fact check's unverified questions as the server stores them (objects), and as bare IDs", () => {
    const asObjects = frame({
      visualFacts: facts({ status: "owner_review", unverified: [{ id: "q3", kind: "fact_hair_colour", seen: "hard to tell" }] }),
    });
    const people = statusOf(asObjects, "character");
    expect(people.status).toBe("needs_review");
    expect(people.reasons).toContainEqual({ kind: "unsure", text: "hard to tell" });
    const asIds = frame({ visualFacts: facts({ status: "owner_review", unverified: ["q4"] }) });
    expect(statusOf(asIds, "spatial").status).toBe("needs_review");
  });

  it("shows the plan check's 'could not tell' as needs review, never as a fail", () => {
    const f = frame({
      visualQa: plan({ findings: [{ id: "q1", kind: "crowd", severity: "soft", question: "Two people?", unsure: true }] }),
    });
    const people = statusOf(f, "character");
    expect(people.status).toBe("needs_review");
    expect(people.reasons[0].kind).toBe("unsure");
  });

  it("ignores a fact check of an earlier picture after a redraw", () => {
    const stale = frame({
      imageKey: "k2",
      visualFacts: facts({ imageKey: "k1", findings: [{ id: "q1", kind: "fact_door_swing", question: "Which way?" }] }),
    });
    expect(statusOf(stale, "spatial").status).not.toBe("fail");
    const current = frame({
      imageKey: "k2",
      visualFacts: facts({ imageKey: "k2", findings: [{ id: "q1", kind: "fact_door_swing", question: "Which way?" }] }),
    });
    expect(statusOf(current, "spatial").status).toBe("fail");
    // the earlier picture's hair answer is not this picture's: only the plan check's answer is left
    expect(seenHair(frame({ imageKey: "k2", visualQa: null, visualFacts: facts({ imageKey: "k1" }) }))).toEqual({});
    expect(seenHair(frame({ imageKey: "k2", visualQa: null, visualFacts: facts({ imageKey: "k2" }) })).C_MINA?.colour).toBe("black");
  });
});
