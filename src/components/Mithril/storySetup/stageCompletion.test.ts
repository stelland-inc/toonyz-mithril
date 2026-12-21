import { describe, expect, it } from "vitest";
import { rc3NextBlock } from "./stageCompletion";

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

  it("holds Next while the next step is missing its prerequisite, with that reason", () => {
    const later = { ...facts, onRc3ScriptStep: false, nextPrerequisiteText: "Approve a direction in Direction first." };
    expect(rc3NextBlock(later)).toBe("Approve a direction in Direction first.");
    expect(rc3NextBlock({ ...later, stageReason: "busy" })).toBe("Approve a direction in Direction first.");
    expect(rc3NextBlock({ ...later, nextPrerequisiteText: null, stageReason: "busy" })).toBe("busy");
    // The script's own reason still comes first on the Script step.
    expect(rc3NextBlock({ ...later, onRc3ScriptStep: true })).toBe("approve");
  });
});
