import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import type { DirectionAnalysis } from "../../services/firestore/types";
import type { WebnovelTrailerFrame } from "../types";
import { normalize, resolveHardScene, textHash } from "./hardSceneLookup";

type Variant = "A" | "B" | "C" | "D";
type FixtureCase = { name: string; variant: Variant; da: DirectionAnalysis; text: string; normalized: string; hash: string };

// Same fixture as the backend `test_hard_scene_text.py` (#971): both sides must agree on text and hash.
const { cases } = JSON.parse(
  readFileSync(path.join(process.cwd(), "mithril-backend/tests/fixtures/hard_scene_effective_prompt.json"), "utf-8"),
) as { cases: FixtureCase[] };

// The trailer reads the stored `videoPrompts` (#987), so the fixture's text is stored under its variant.
// The other variants hold different text, so a lookup for them misses.
const withStoredPrompts = (c: FixtureCase, ownVariant: Variant = c.variant): DirectionAnalysis => ({
  ...c.da,
  videoPrompts: {
    format: c.da.beats?.length ? "beat" : "legacy",
    ...Object.fromEntries((["A", "B", "C", "D"] as const).map((v) => [v, v === ownVariant ? c.text : `other variant ${v}`])),
  } as NonNullable<DirectionAnalysis["videoPrompts"]>,
});

describe("effective prompt text and hash parity with the backend (#971)", () => {
  it.each(cases.map((c) => [c.name, c] as const))("%s", async (_name, c) => {
    const text = withStoredPrompts(c).videoPrompts![c.variant];
    expect(text).toBe(c.text);
    expect(normalize(text)).toBe(c.normalized);
    expect(await textHash(text)).toBe(c.hash);
  });
});

describe("normalize", () => {
  it("folds NFD to NFC, line endings to LF and trims", () => {
    expect(normalize("  a\r\nb\rc \n")).toBe("a\nb\nc");
    expect(normalize("한")).toBe("한");
  });

  it("hashes the same text to the same value whatever the line endings", async () => {
    expect(await textHash("a\r\nb ")).toBe(await textHash("a\nb"));
    expect(await textHash("a")).not.toBe(await textHash("b"));
  });
});

describe("resolveHardScene", () => {
  const beatCase = cases.find((c) => c.da.beats?.length) ?? cases[0];
  const legacyCase = cases.find((c) => !c.da.beats?.length && c.variant !== beatCase.variant) ?? cases[1];

  const assessed = (level: 0 | 1 | 2) => ({
    status: "assessed" as const,
    level,
    codes: level ? (["A2"] as const) : [],
    evidence: level ? [{ code: "A2" as const, quote: "grabs the wrist" }] : [],
    reviewReasons: [],
  });

  const frameWith = (
    c: FixtureCase,
    byText: Record<string, ReturnType<typeof assessed> | { status: "withheld"; level: null; codes: []; evidence: []; reviewReasons: string[]; withheldReason: "blocked" }>,
    extra: Partial<WebnovelTrailerFrame> = {},
  ) =>
    ({
      id: "f",
      selectedVariant: c.variant,
      veoPrompt: "",
      directionAnalysis: { ...withStoredPrompts(c), hardScene: { policyVersion: "0.1-m1", promptVersion: "v1", model: "m", assessedAt: "", daJobId: "j", dChecked: false, byText } },
      ...extra,
    }) as unknown as WebnovelTrailerFrame;

  it("returns none when the clip has no assessment", async () => {
    const frame = { ...frameWith(beatCase, {}), directionAnalysis: withStoredPrompts(beatCase) } as WebnovelTrailerFrame;
    expect(await resolveHardScene(frame, "seedance", beatCase.variant)).toEqual({ state: "none" });
  });

  it("returns assessed when the effective text hash matches", async () => {
    const frame = frameWith(beatCase, { [beatCase.hash]: assessed(2) });
    expect(await resolveHardScene(frame, "seedance", beatCase.variant)).toMatchObject({ state: "assessed", level: 2, codes: ["A2"] });
  });

  it("returns level 0 as assessed", async () => {
    const frame = frameWith(beatCase, { [beatCase.hash]: assessed(0) });
    expect(await resolveHardScene(frame, "seedance", beatCase.variant)).toMatchObject({ state: "assessed", level: 0 });
  });

  it("returns withheld with the reason", async () => {
    const entry = { status: "withheld" as const, level: null, codes: [] as [], evidence: [] as [], reviewReasons: ["unsure"], withheldReason: "blocked" as const };
    const frame = frameWith(beatCase, { [beatCase.hash]: entry });
    expect(await resolveHardScene(frame, "seedance", beatCase.variant)).toEqual({ state: "withheld", reason: "blocked", reviewReasons: ["unsure"] });
  });

  it("returns stale once the prompt is edited", async () => {
    const frame = frameWith(beatCase, { [beatCase.hash]: assessed(2) }, { [`videoPrompt${beatCase.variant}`]: "A hand-edited prompt." });
    expect(await resolveHardScene(frame, "seedance", beatCase.variant)).toEqual({ state: "stale" });
  });

  it("looks up the text of the selected variant", async () => {
    const frame = frameWith(legacyCase, { [legacyCase.hash]: assessed(1) });
    expect(await resolveHardScene(frame, "seedance", legacyCase.variant)).toMatchObject({ state: "assessed", level: 1 });
    const other = (["A", "B", "C", "D"] as const).find((v) => v !== legacyCase.variant)!;
    expect((await resolveHardScene(frame, "seedance", other)).state).toBe("stale");
  });
});
