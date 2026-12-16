import { describe, expect, it } from "vitest";
import { blockedReason } from "./blockedRun";

/** #1093: which model call stopped a blocked run, and why. */

const issue = (code: string) => ({ code, path: "", message: `${code} message`, repair_owner: "" });

const run = (extra: Record<string, unknown> = {}) =>
  ({
    status: "blocked",
    views: null,
    storyPack: null,
    storyIssues: [],
    scriptIssues: [],
    ...extra,
  }) as never;

describe("blockedReason", () => {
  it("is null for runs that are not blocked (R1)", () => {
    for (const status of ["ready", "running", "failed"]) {
      expect(blockedReason(run({ status, storyIssues: [issue("A")] }))).toBeNull();
    }
  });

  it("is null for a blocked run that has views (R1)", () => {
    expect(blockedReason(run({ views: { story: "s", screenplay: "p" }, storyIssues: [issue("A")] }))).toBeNull();
  });

  it("names the story reading when there is no story reading (R2)", () => {
    expect(blockedReason(run({ storyIssues: [issue("NO_STORY")] }))).toEqual({
      step: "story",
      issues: [issue("NO_STORY")],
      unknowns: [],
    });
  });

  it("names the script writer after a story reading, leaving 01's notes out (R3)", () => {
    const reason = blockedReason(
      run({
        storyPack: { locations: [], unknowns: ["  the place name  ", "", "   ", 3, null, "the battle"] },
        storyIssues: [issue("REVIEW_NOTE")],
        scriptIssues: [issue("MISSING_LOCATION_DATA")],
      })
    );
    expect(reason).toEqual({
      step: "script",
      issues: [issue("MISSING_LOCATION_DATA")],
      unknowns: ["the place name", "the battle"],
    });
  });

  it("has no unknowns when the story reading has none, or not as a list", () => {
    expect(blockedReason(run({ storyPack: { locations: [] }, scriptIssues: [issue("X")] }))?.unknowns).toEqual([]);
    expect(blockedReason(run({ storyPack: { unknowns: "the place" }, scriptIssues: [issue("X")] }))?.unknowns).toEqual([]);
  });
});
