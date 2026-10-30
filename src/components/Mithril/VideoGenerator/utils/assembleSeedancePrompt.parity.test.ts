import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import type { DirectionAnalysis } from "../../services/firestore/types";
import { assembleSeedanceVariantPrompt, hasBeats } from "./assembleSeedancePrompt";

/**
 * Golden file shared with the backend (`mithril-backend/tests/test_video_prompt.py`): the Python
 * `assemble_video_prompts` must reproduce this assembler's output byte for byte (#987).
 * `UPDATE_GOLDEN=1 npx vitest run assembleSeedancePrompt.parity` rewrites the expected strings.
 */
const FIXTURE = path.resolve(process.cwd(), "mithril-backend/tests/fixtures/video_prompt_parity.json");

const VARIANTS = ["A", "B", "C", "D"] as const;

interface ParityCase {
  name: string;
  doc: DirectionAnalysis;
  expected?: { format: "beat" | "legacy"; A: string; B: string; C: string; D: string };
}

const actualFor = (doc: DirectionAnalysis) => ({
  format: hasBeats(doc) ? ("beat" as const) : ("legacy" as const),
  A: assembleSeedanceVariantPrompt(doc, "A"),
  B: assembleSeedanceVariantPrompt(doc, "B"),
  C: assembleSeedanceVariantPrompt(doc, "C"),
  D: assembleSeedanceVariantPrompt(doc, "D"),
});

const fixture = JSON.parse(fs.readFileSync(FIXTURE, "utf-8")) as { cases: ParityCase[] };

if (process.env.UPDATE_GOLDEN === "1") {
  for (const c of fixture.cases) c.expected = actualFor(c.doc);
  fs.writeFileSync(FIXTURE, JSON.stringify(fixture, null, 2) + "\n", "utf-8");
}

describe("assembleSeedanceVariantPrompt golden parity", () => {
  it("has cases", () => {
    expect(fixture.cases.length).toBeGreaterThan(0);
  });

  for (const c of fixture.cases) {
    it(c.name, () => {
      expect(c.expected).toBeDefined();
      const actual = actualFor(c.doc);
      expect(actual.format).toBe(c.expected!.format);
      for (const v of VARIANTS) expect(actual[v]).toBe(c.expected![v]);
    });
  }
});
