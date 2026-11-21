import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { sha256Hex } from "@/lib/digest";
import { briefFormFromSetup, DEFAULT_BRIEF_FORM, durationSecondsFromSetting } from "./brief";
import { canonicalJson, glossaryDigest, runSourceMatch, withoutOutdated } from "./sourceVersion";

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

describe("audit F5: the glossary a run was made with, and a removed story", () => {
  const state = (over: Record<string, unknown> = {}) => ({
    digests: ["d1"], revision: "rev", appliedAt: null, glossaryDigest: "g1", loaded: true, ...over,
  });
  const withGlossary = { source: { sourceRevision: "rev", textDigest: "d1", glossaryDigest: "g1" } };

  it("is outdated when the run was made with another glossary", () => {
    expect(runSourceMatch(withGlossary, state({ glossaryDigest: "g2" }))).toBe("outdated");
    expect(runSourceMatch(withGlossary, state())).toBe("current");
  });

  it("judges a run with no glossary record, or a glossary not read yet, as before", () => {
    expect(runSourceMatch({ source: { sourceRevision: "rev", textDigest: "d1" } }, state({ glossaryDigest: "g2" }))).toBe("current");
    expect(runSourceMatch(withGlossary, state({ glossaryDigest: null }))).toBe("current");
  });

  it("is outdated after a reset, but only once the story state has loaded", () => {
    const run = { source: { sourceRevision: "rev", textDigest: "d1" } };
    expect(runSourceMatch(run, { digests: null, revision: null, appliedAt: null, loaded: true })).toBe("outdated");
    expect(runSourceMatch(run, { digests: null, revision: null, appliedAt: null, loaded: false })).toBe("unknown");
    expect(runSourceMatch(run, { digests: null, revision: null, appliedAt: null })).toBe("unknown");
  });

  it("writes canonical JSON the way the backend's json.dumps(sort_keys=True, separators=(',', ':')) does", () => {
    expect(canonicalJson({ b: 1, a: ["x", null, true], c: { z: "\"q\"\n", y: "한글 🌙" } })).toBe(
      '{"a":["x",null,true],"b":1,"c":{"y":"한글 🌙","z":"\\"q\\"\\n"}}'
    );
  });

  it("computes the same glossary digest as the backend (shared values in test_rc3_source_version.py)", async () => {
    const SAMPLE = [
      { name: "나린", type: "CHARACTER", tags: ["주인공", "🌙"],
        variants: [{ id: "C_NARIN_PRESENT", gender: "female", description: "\"따옴표\"와 \\ 백슬래시\n줄바꿈\t탭" }] },
      { type: "LOCATION", name: "역", variants: [{ id: "L_STATION", description: "plain" }] },
    ];
    expect(await glossaryDigest(SAMPLE)).toBe("775147398c336d0966d39c2dac7a21897d711d5e201047d9fc92baa34bb32487");
    expect(await glossaryDigest([])).toBe("4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945");
    expect(await glossaryDigest(null)).toBe("4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945");
    const fixture = JSON.parse(readFileSync(new URL(
      "../../../../../mithril-backend/tests/fixtures/rc3_source_checks/sabangsin_runtime_444b36b9.json", import.meta.url
    ), "utf8")).glossary;
    expect(await glossaryDigest(fixture)).toBe("709bd7200539de83c8089e6ec7586d5b6cce543f77d39ee21ef87dd56df43fae");
  });
});

// UX follow-up to the final E2E (21 Nov): the page says why a run is outdated.
import { runOutdatedReason } from "./sourceVersion";

describe("runOutdatedReason", () => {
  const story = { digests: ["d1"], revision: "rev-2", appliedAt: 2000, glossaryDigest: "g2", loaded: true };
  const run = (source: Record<string, unknown>, createdAt: number | null = 3000) => ({ source, createdAt });

  it("names a glossary-only change", () => {
    expect(runOutdatedReason(run({ sourceRevision: "rev-2", textDigest: "d1", glossaryDigest: "g1" }), story)).toBe("glossary_changed");
  });

  it("names a story change first, even when the glossary changed too", () => {
    expect(runOutdatedReason(run({ sourceRevision: "rev-1", textDigest: "d1", glossaryDigest: "g1" }), story)).toBe("story_changed");
    expect(runOutdatedReason(run({ textDigest: "d0" }, 1000), { ...story, digests: null })).toBe("story_changed");
  });

  it("names a removed story and a changed part", () => {
    expect(runOutdatedReason(run({ sourceRevision: "rev-1" }), { digests: null, revision: null, appliedAt: null, loaded: true })).toBe("story_removed");
    expect(runOutdatedReason(run({ sourceRevision: "rev-2", textDigest: "d0" }), story)).toBe("part_changed");
  });

  it("is null for a current run, or one nothing can place", () => {
    expect(runOutdatedReason(run({ sourceRevision: "rev-2", textDigest: "d1", glossaryDigest: "g2" }), story)).toBeNull();
    expect(runOutdatedReason(run({}, null), { digests: null, revision: null, appliedAt: null })).toBeNull();
  });

  it("gives a reason exactly when runSourceMatch says outdated", () => {
    const cases: Array<[Record<string, unknown>, number | null]> = [
      [{ sourceRevision: "rev-2", textDigest: "d1", glossaryDigest: "g1" }, 3000],
      [{ sourceRevision: "rev-1" }, 3000],
      [{ sourceRevision: "rev-2", textDigest: "d0" }, 3000],
      [{ textDigest: "d0" }, 1000],
      [{ sourceRevision: "rev-2", textDigest: "d1" }, 3000],
      [{}, null],
    ];
    for (const state of [story, { ...story, digests: null }, { digests: null, revision: null, appliedAt: null, loaded: true }]) {
      for (const [source, made] of cases) {
        const r = run(source, made);
        expect(runOutdatedReason(r, state) !== null).toBe(runSourceMatch(r, state) === "outdated");
      }
    }
  });
});
