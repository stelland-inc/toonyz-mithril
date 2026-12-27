import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { placeText, type PlaceTextHome } from "./placeLines";

interface Case {
  name: string;
  input: {
    prompt: string;
    negatives?: string;
    connected_places?: string[];
    home?: PlaceTextHome;
    home_used?: boolean;
  };
  expected: string;
}

// One file, read by the backend's tests too: the worker's text and the page's cannot drift apart.
const CASES: Case[] = JSON.parse(
  readFileSync(join(process.cwd(), "mithril-backend/tests/fixtures/place_text_cases.json"), "utf8"),
);

describe("placeText (shared with the worker, #1161)", () => {
  it("has cases", () => expect(CASES.length).toBeGreaterThan(0));
  for (const c of CASES) {
    it(c.name, () => expect(placeText(c.input)).toBe(c.expected));
  }
});
