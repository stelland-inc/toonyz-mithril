import { describe, expect, it } from "vitest";
import {
  MAX_GUIDED_EPISODES,
  buildEpisodeRunOrder,
  clampEpisodeCount,
  episodeNumber,
  nextEpisodeCursor,
} from "./guidedEpisodes";

describe("buildEpisodeRunOrder", () => {
  it("is empty for single-episode projects", () => {
    expect(buildEpisodeRunOrder(1)).toEqual([]);
    expect(buildEpisodeRunOrder(0)).toEqual([]);
  });

  it("lists every part after the first", () => {
    expect(buildEpisodeRunOrder(4)).toEqual([1, 2, 3]);
  });

  it("caps at the maximum", () => {
    expect(buildEpisodeRunOrder(500)).toHaveLength(MAX_GUIDED_EPISODES - 1);
  });

  it("tolerates garbage", () => {
    expect(buildEpisodeRunOrder(Number.NaN)).toEqual([]);
  });
});

describe("clampEpisodeCount", () => {
  it("clamps and floors", () => {
    expect(clampEpisodeCount(8)).toBe(8);
    expect(clampEpisodeCount("8")).toBe(8);
    expect(clampEpisodeCount(0)).toBe(1);
    expect(clampEpisodeCount(999)).toBe(MAX_GUIDED_EPISODES);
    expect(clampEpisodeCount(3.9)).toBe(3);
    expect(clampEpisodeCount("abc")).toBe(1);
    expect(clampEpisodeCount(undefined)).toBe(1);
  });
});

describe("nextEpisodeCursor", () => {
  const order = [1, 2];

  it("goes adaptation -> storyboard of the same episode", () => {
    expect(nextEpisodeCursor(order, { partIndex: 1, stage: "adaptation" })).toEqual({
      partIndex: 1,
      stage: "storyboard",
    });
  });

  it("goes storyboard -> adaptation of the next episode", () => {
    expect(nextEpisodeCursor(order, { partIndex: 1, stage: "storyboard" })).toEqual({
      partIndex: 2,
      stage: "adaptation",
    });
  });

  it("ends after the last storyboard", () => {
    expect(nextEpisodeCursor(order, { partIndex: 2, stage: "storyboard" })).toBeNull();
  });

  describe("adaptationOnly (#930)", () => {
    it("skips the storyboard and goes straight to the next episode's adaptation", () => {
      expect(nextEpisodeCursor(order, { partIndex: 1, stage: "adaptation" }, true)).toEqual({
        partIndex: 2,
        stage: "adaptation",
      });
    });

    it("ends after the last episode's adaptation", () => {
      expect(nextEpisodeCursor(order, { partIndex: 2, stage: "adaptation" }, true)).toBeNull();
    });
  });
});

describe("episodeNumber", () => {
  it("is 1-based", () => {
    expect(episodeNumber(0)).toBe(1);
    expect(episodeNumber(7)).toBe(8);
  });
});
