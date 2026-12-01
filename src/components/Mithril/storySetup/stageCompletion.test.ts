import { describe, expect, it } from "vitest";
import type { Rc3Run } from "../services/firestore/types";
import { hasUsableApprovedScript, RC3_SCRIPT_STAGE_ID, rc3NextBlock, stageCompletionRule } from "./stageCompletion";

const story = { digests: ["d-part1"], revision: "rev-2", appliedAt: 2000, loaded: true };
const run = (overrides: Partial<Rc3Run> & { approved?: boolean } = {}): Rc3Run => {
  const { approved = true, ...rest } = overrides;
  return {
    id: "r1",
    views: { scriptDigest: "s1" },
    ...(approved ? { approval: { scriptDigest: "s1" } } : {}),
    source: { partIndex: 0, textDigest: "d-part1", sourceRevision: "rev-2" },
    ...rest,
  } as unknown as Rc3Run;
};

describe("hasUsableApprovedScript (audit F9)", () => {
  it("is true for an approved script of the current story", () => {
    expect(hasUsableApprovedScript([run()], story)).toBe(true);
  });

  it("is false with no approval, or an approval of an earlier edit", () => {
    expect(hasUsableApprovedScript([run({ approved: false })], story)).toBe(false);
    expect(
      hasUsableApprovedScript([run({ approval: { scriptDigest: "old" } } as Partial<Rc3Run>)], story)
    ).toBe(false);
  });

  it("is false when the only approved script is from an earlier story", () => {
    const old = run({ source: { partIndex: 0, textDigest: "d-old", sourceRevision: "rev-1" } } as Partial<Rc3Run>);
    expect(hasUsableApprovedScript([old], story)).toBe(false);
  });

  it("is false with no runs", () => {
    expect(hasUsableApprovedScript([], story)).toBe(false);
  });
});

describe("stageCompletionRule (audit F9)", () => {
  it("gives the old workflow no rule, so its step bar is unchanged", () => {
    for (const type of ["text-to-video", "webnovel-trailer", "image-to-video"] as const) {
      expect(stageCompletionRule(type, { setupStageId: 1, storySetupBlock: "split_missing", scriptDone: false })).toBeUndefined();
    }
  });

  it("marks RC3 Story setup done only when its gate passes", () => {
    const blocked = stageCompletionRule("text-to-video-rc3", { setupStageId: 1, storySetupBlock: "settings_missing", scriptDone: false })!;
    const open = stageCompletionRule("text-to-video-rc3", { setupStageId: 1, storySetupBlock: null, scriptDone: false })!;
    expect(blocked(1)).toBe(false);
    expect(open(1)).toBe(true);
  });

  it("marks the RC3 Script step done only with a usable approved script", () => {
    const none = stageCompletionRule("webnovel-trailer-rc3", { setupStageId: 1, storySetupBlock: null, scriptDone: false })!;
    const done = stageCompletionRule("webnovel-trailer-rc3", { setupStageId: 1, storySetupBlock: null, scriptDone: true })!;
    expect(none(RC3_SCRIPT_STAGE_ID)).toBe(false);
    expect(done(RC3_SCRIPT_STAGE_ID)).toBe(true);
  });

  it("leaves the other RC3 steps to the position rule", () => {
    const rule = stageCompletionRule("text-to-video-rc3", { setupStageId: 1, storySetupBlock: null, scriptDone: true })!;
    expect(rule(41)).toBeUndefined();
    expect(rule(42)).toBeUndefined();
  });
});

describe("rc3NextBlock (#1070)", () => {
  const facts = { setupText: null, onRc3ScriptStep: true, scriptDone: false, needsApprovalText: "approve", stageReason: null };

  it("holds the Script step until the script is approved", () => {
    expect(rc3NextBlock(facts)).toBe("approve");
    expect(rc3NextBlock({ ...facts, scriptDone: true })).toBeNull();
  });

  it("leaves other steps alone", () => {
    expect(rc3NextBlock({ ...facts, onRc3ScriptStep: false })).toBeNull();
    expect(rc3NextBlock({ ...facts, onRc3ScriptStep: false, stageReason: "busy" })).toBe("busy");
  });

  it("puts Story setup first, and passes the stage's reason through once approved", () => {
    expect(rc3NextBlock({ ...facts, setupText: "setup" })).toBe("setup");
    expect(rc3NextBlock({ ...facts, scriptDone: true, stageReason: "busy" })).toBe("busy");
  });
});
