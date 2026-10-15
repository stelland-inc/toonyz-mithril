import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { WORK_GENRES, planGenreMigration, toWorkGenreId } from "./workGenres";

describe("WORK_GENRES parity with direction_type_rules_v1.1.json", () => {
  it("lists the backend's genres in the same order", () => {
    const spec = JSON.parse(
      readFileSync(
        path.join(process.cwd(), "mithril-backend/app/services/datasets/direction_type_rules_v1.1.json"),
        "utf-8",
      ),
    ) as { types: { genres: string[] }[] };
    const backendGenres = spec.types.flatMap((t) => t.genres);
    expect(WORK_GENRES.map((g) => g.id)).toEqual(backendGenres);
  });
});

describe("toWorkGenreId", () => {
  it.each([
    ["Romance", "romance"],
    ["Sci-Fi", "sci_fi"],
    ["Slice of Life", "slice_of_life"],
    ["slice-of-life", "slice_of_life"],
    ["sci-fi", "sci_fi"],
    ["isekai", "isekai"],
    ["battle_fantasy", "battle_fantasy"],
  ])("maps %s to %s", (raw, expected) => {
    expect(toWorkGenreId(raw)).toBe(expected);
  });

  it.each([["Fantasy"], ["fantasy"], [""], [undefined], [null], ["western"]])(
    "gives null for %s",
    (raw) => {
      expect(toWorkGenreId(raw)).toBeNull();
    },
  );
});

describe("planGenreMigration", () => {
  it.each([
    ["Romance", { kind: "rewrite", id: "romance" }],
    ["Sci-Fi", { kind: "rewrite", id: "sci_fi" }],
    ["Slice of Life", { kind: "rewrite", id: "slice_of_life" }],
    ["slice-of-life", { kind: "rewrite", id: "slice_of_life" }],
    ["romance", { kind: "keep" }],
    ["battle_fantasy", { kind: "keep" }],
    ["Fantasy", { kind: "ask" }],
    ["fantasy", { kind: "ask" }],
    ["", { kind: "keep" }],
    [undefined, { kind: "keep" }],
    ["western", { kind: "keep" }],
  ])("%s -> %o", (raw, expected) => {
    expect(planGenreMigration(raw)).toEqual(expected);
  });
});
