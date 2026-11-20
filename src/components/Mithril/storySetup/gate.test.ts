import { describe, expect, it } from "vitest";
import { isStageLockedBySetup, storySetupBlock, type StorySetupFacts } from "./gate";

const ready: StorySetupFacts = {
  loaded: true,
  hasStory: true,
  step: "completed",
  uploadType: "novel",
  splitPartCount: 3,
  splitRunning: false,
  targetDuration: "60s",
  genreHint: "romance_fantasy",
};

describe("storySetupBlock", () => {
  it("is null when the story is prepared, the settings are chosen and a novel is split", () => {
    expect(storySetupBlock(ready)).toBeNull();
  });

  it("waits for the saved data before deciding", () => {
    expect(storySetupBlock({ ...ready, loaded: false })).toBe("loading");
  });

  it("needs a story first", () => {
    expect(storySetupBlock({ ...ready, hasStory: false, step: null })).toBe("no_story");
  });

  it("blocks while the story is being prepared", () => {
    expect(storySetupBlock({ ...ready, step: "upload" })).toBe("preparing");
    expect(storySetupBlock({ ...ready, step: "analysis" })).toBe("preparing");
    expect(storySetupBlock({ ...ready, step: "processing" })).toBe("preparing");
  });

  it("needs a video length and a known genre", () => {
    expect(storySetupBlock({ ...ready, targetDuration: undefined })).toBe("settings_missing");
    expect(storySetupBlock({ ...ready, genreHint: undefined })).toBe("settings_missing");
    expect(storySetupBlock({ ...ready, genreHint: "not-a-genre" })).toBe("settings_missing");
  });

  it("needs a finished split for a whole novel", () => {
    expect(storySetupBlock({ ...ready, splitRunning: true })).toBe("split_running");
    expect(storySetupBlock({ ...ready, splitPartCount: 0 })).toBe("split_missing");
  });

  it("never asks a single chapter for a split", () => {
    expect(storySetupBlock({ ...ready, uploadType: "chapter", splitPartCount: 0 })).toBeNull();
  });
});

describe("isStageLockedBySetup", () => {
  const stageIds = [1, 40, 41, 42];
  const lock = (currentStage: number, targetStage: number, block: ReturnType<typeof storySetupBlock>) =>
    isStageLockedBySetup({ stageIds, setupStageId: 1, currentStage, targetStage, block });

  it("locks every later stage while Story setup is unfinished and open", () => {
    expect(lock(1, 40, "settings_missing")).toBe(true);
    expect(lock(1, 42, "split_missing")).toBe(true);
    expect(lock(1, 41, "loading")).toBe(true);
  });

  it("never locks Story setup itself, so it can always be revisited", () => {
    expect(lock(41, 1, "no_story")).toBe(false);
    expect(lock(1, 1, "settings_missing")).toBe(false);
  });

  it("locks later stages from anywhere when there is no story at all", () => {
    expect(lock(41, 42, "no_story")).toBe(true);
  });

  it("does not trap a user already past Story setup on other blocks", () => {
    expect(lock(41, 42, "settings_missing")).toBe(false);
  });

  it("locks nothing once Story setup is done, or when the project has no Story setup stage", () => {
    expect(lock(1, 42, null)).toBe(false);
    expect(isStageLockedBySetup({ stageIds, setupStageId: null, currentStage: 1, targetStage: 40, block: "no_story" })).toBe(false);
  });

  it("ignores stages that are not in the stepper", () => {
    expect(lock(1, 99, "settings_missing")).toBe(false);
  });
});
