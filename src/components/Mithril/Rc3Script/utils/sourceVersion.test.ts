import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { sha256Hex } from "@/lib/digest";
import { briefFormFromSetup, DEFAULT_BRIEF_FORM, durationSecondsFromSetting } from "./brief";
import { runSourceMatch, withoutOutdated } from "./sourceVersion";

describe("sha256Hex", () => {
  it("matches the backend's hashlib.sha256(text.encode('utf-8')).hexdigest()", async () => {
    for (const text of ["abc", "나린은 문을 열었다.\n은호가 서 있었다.", ""]) {
      expect(await sha256Hex(text)).toBe(createHash("sha256").update(text, "utf8").digest("hex"));
    }
  });
});

describe("runSourceMatch", () => {
  const digests = ["aaa", "bbb"];
  const run = (partIndex: number | null, textDigest: string | null) => ({ source: { partIndex, textDigest } });

  it("is current when the run's text is its part's text now", () => {
    expect(runSourceMatch(run(1, "bbb"), digests)).toBe("current");
  });

  it("is outdated when no current part has that text (the story or its split changed)", () => {
    expect(runSourceMatch(run(0, "old"), digests)).toBe("outdated");
  });

  it("is current when the same text moved to another part", () => {
    expect(runSourceMatch(run(0, "bbb"), digests)).toBe("current");
  });

  it("is unknown without a digest on either side, so older runs keep working", () => {
    expect(runSourceMatch(run(0, null), digests)).toBe("unknown");
    expect(runSourceMatch({}, digests)).toBe("unknown");
    expect(runSourceMatch(run(0, "aaa"), null)).toBe("unknown");
  });

  it("withoutOutdated drops only the runs known to be from an earlier story", () => {
    const runs = [
      { id: "now", ...run(0, "aaa") },
      { id: "old", ...run(0, "old") },
      { id: "legacy", ...run(0, null) },
    ];
    expect(withoutOutdated(runs, digests).map((r) => r.id)).toEqual(["now", "legacy"]);
    expect(withoutOutdated(runs, null).map((r) => r.id)).toEqual(["now", "old", "legacy"]);
  });
});

describe("brief from Story setup", () => {
  it("reads the Story setup video length in seconds", () => {
    expect(durationSecondsFromSetting("30s")).toBe(30);
    expect(durationSecondsFromSetting("180s")).toBe(180);
    expect(durationSecondsFromSetting(undefined)).toBeNull();
    expect(durationSecondsFromSetting("long")).toBeNull();
  });

  it("starts the brief from the video length and the extra requests", () => {
    const { form, changed } = briefFormFromSetup(DEFAULT_BRIEF_FORM, { targetDuration: "30s", customInstruction: " Keep the outfit " });
    expect(changed).toBe(true);
    expect(form.targetDurationSec).toBe(30);
    expect(form.productionConditions).toBe("Keep the outfit");
    expect(form.style).toBe(DEFAULT_BRIEF_FORM.style);
  });

  it("keeps the 60 s default and the form's own conditions when Story setup has nothing", () => {
    expect(briefFormFromSetup(DEFAULT_BRIEF_FORM, {})).toEqual({ form: DEFAULT_BRIEF_FORM, changed: false });
    const own = { ...DEFAULT_BRIEF_FORM, productionConditions: "mine" };
    expect(briefFormFromSetup(own, { customInstruction: "theirs" }).form.productionConditions).toBe("mine");
  });
});

describe("runSourceMatch with the applied story (audit RC3-03)", () => {
  const state = (over: Partial<{ digests: string[] | null; revision: string | null; appliedAt: number | null }>) => ({
    digests: null,
    revision: null,
    appliedAt: null,
    ...over,
  });
  const run = (source: Record<string, unknown>, createdAt: number | null = null) => ({ source, createdAt });

  it("marks a known revision mismatch outdated, even with no split loaded", () => {
    expect(runSourceMatch(run({ textDigest: "aaa", sourceRevision: "old" }), state({ revision: "new" }))).toBe("outdated");
  });

  it("takes the same revision as current while no split is loaded, and the part text once it is", () => {
    const same = run({ textDigest: "aaa", sourceRevision: "now" });
    expect(runSourceMatch(same, state({ revision: "now" }))).toBe("current");
    expect(runSourceMatch(same, state({ revision: "now", digests: ["bbb"] }))).toBe("outdated");
  });

  it("never takes an old run with no split loaded for current", () => {
    expect(runSourceMatch(run({ textDigest: "aaa" }, 1_000), state({ revision: "now", appliedAt: 5_000 }))).toBe("outdated");
    expect(runSourceMatch(run({ textDigest: "aaa" }, 9_000), state({ revision: "now", appliedAt: 5_000 }))).toBe("unknown");
    expect(runSourceMatch(run({ textDigest: "aaa" }), state({}))).toBe("unknown");
  });

  it("reads a stored timestamp in either form", () => {
    const applied = state({ appliedAt: 5_000 });
    expect(runSourceMatch({ source: { textDigest: "a" }, createdAt: { seconds: 1 } }, applied)).toBe("outdated");
    expect(runSourceMatch({ source: { textDigest: "a" }, createdAt: { toMillis: () => 1_000 } }, applied)).toBe("outdated");
  });

  it("still accepts the part digests alone, as callers before RC3-03 pass them", () => {
    expect(runSourceMatch(run({ partIndex: 0, textDigest: "aaa" }), ["aaa"])).toBe("current");
  });
});
