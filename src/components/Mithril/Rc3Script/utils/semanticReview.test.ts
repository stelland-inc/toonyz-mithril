import { describe, expect, it } from "vitest";
import type { Rc3SemanticFinding, Rc3SemanticReview } from "../../services/firestore/types";
import { toRc3SemanticReview } from "../../services/firestore/rc3Runs";
import { findLocations, groupFindings, newestReview, REVIEW_STUCK_SECONDS, semanticReviewView } from "./semanticReview";

const NOW = 1_000_000;
const at = (seconds: number) => ({ seconds }) as Rc3SemanticReview["createdAt"];
const review = (extra: Partial<Rc3SemanticReview> = {}) =>
  toRc3SemanticReview(extra.id ?? "r1", { status: "done", replyStatus: "ready", scriptDigest: "d1", createdAt: at(NOW), ...extra });
const finding = (severity: Rc3SemanticFinding["severity"], observation: string): Rc3SemanticFinding => ({
  artifact_id: "script", location: "", observation, severity, repair_stage: "script", suggested_fix: "f",
});

const script = {
  scenes: [
    { scene_id: "S01", beats: [{ beat_id: "S01_B01" }, { beat_id: "S01_B02" }] },
    { scene_id: "S02", beats: [{ beat_id: "S02_B01" }] },
  ],
};

describe("newestReview", () => {
  it("takes the newest, and one whose server time has not landed as the newest", () => {
    const old = review({ id: "old", createdAt: at(1) });
    const newer = review({ id: "new", createdAt: at(2) });
    expect(newestReview([old, newer])?.id).toBe("new");
    expect(newestReview([newer, review({ id: "pending", createdAt: null }), old])?.id).toBe("pending");
    expect(newestReview([])).toBeNull();
  });
});

describe("semanticReviewView", () => {
  it.each([
    [null, "loading"],
    [[], "never"],
    [[review()], "done"],
    [[review({ replyStatus: "blocked" })], "blocked"],
    [[review({ status: "failed" })], "failed"],
    [[review({ status: "not_run" })], "notRun"],
    [[review({ status: "superseded" })], "superseded"],
    [[review({ status: "running" })], "running"],
    [[review({ status: "running", createdAt: null })], "running"],
    [[review({ status: "running", createdAt: at(NOW - REVIEW_STUCK_SECONDS - 1) })], "lost"],
  ] as const)("%#: %s", (reviews, kind) => {
    expect(semanticReviewView(reviews as Rc3SemanticReview[] | null, "d1", NOW).kind).toBe(kind);
  });

  it("is out of date when its digest is not the script's", () => {
    expect(semanticReviewView([review()], "d1", NOW).outdated).toBe(false);
    expect(semanticReviewView([review()], "d2", NOW).outdated).toBe(true);
  });
});

describe("groupFindings", () => {
  it("orders by severity, keeps the model's order inside, and drops empty groups", () => {
    const groups = groupFindings([finding("minor", "a"), finding("critical", "b"), finding("minor", "c")]);
    expect(groups.map((g) => [g.severity, g.findings.map((f) => f.observation)])).toEqual([
      ["critical", ["b"]],
      ["minor", ["a", "c"]],
    ]);
  });
});

describe("findLocations", () => {
  const ids = (text: string) => findLocations(script, text).map((p) => [p.beatId, p.line]);
  it("finds lines and scenes written into free text, next to Korean particles too", () => {
    expect(ids("S01_B02의 대사, S02 전체")).toEqual([["S01_B02", 2], ["S02_B01", null]]);
  });
  it("leaves out a scene whose own line is named, and repeats", () => {
    expect(ids("scene_id=S01, beat_id=S01_B01, S01_B01")).toEqual([["S01_B01", 1]]);
  });
  it("finds nothing for an ID the script does not have", () => {
    expect(ids("S09_B01, S01_B99, P0003")).toEqual([]);
    expect(findLocations(null, "S01")).toEqual([]);
  });
});
