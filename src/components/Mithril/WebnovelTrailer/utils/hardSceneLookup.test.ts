import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import type { DirectionAnalysis } from "../../services/firestore/types";
import { assembleSeedanceVariantPrompt } from "../../VideoGenerator/utils/assembleSeedancePrompt";
import { normalize, textHash } from "./hardSceneLookup";

type Variant = "A" | "B" | "C" | "D";
type FixtureCase = { name: string; variant: Variant; da: DirectionAnalysis; text: string; normalized: string; hash: string };

// Same fixture as the backend `test_hard_scene_text.py` (#971): both sides must agree on text and hash.
const { cases } = JSON.parse(
  readFileSync(path.join(process.cwd(), "mithril-backend/tests/fixtures/hard_scene_effective_prompt.json"), "utf-8"),
) as { cases: FixtureCase[] };

describe("effective prompt text and hash parity with the backend (#971)", () => {
  it.each(cases.map((c) => [c.name, c] as const))("%s", async (_name, c) => {
    const text = assembleSeedanceVariantPrompt(c.da, c.variant);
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
