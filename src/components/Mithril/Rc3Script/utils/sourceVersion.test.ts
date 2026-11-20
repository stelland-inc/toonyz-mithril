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
