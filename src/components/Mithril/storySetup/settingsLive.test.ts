import { describe, expect, it } from "vitest";
import { followsSavedSettingsLive, settingsFromServer } from "./settingsLive";

describe("followsSavedSettingsLive (UX follow-up, 21 Nov)", () => {
  it("is on for RC3 projects only; the old workflow keeps its one read on open", () => {
    expect(followsSavedSettingsLive("text-to-video-rc3")).toBe(true);
    expect(followsSavedSettingsLive("webnovel-trailer-rc3")).toBe(true);
    for (const type of ["text-to-video", "webnovel-trailer", "image-to-video", undefined, null] as const) {
      expect(followsSavedSettingsLive(type)).toBe(false);
    }
  });
});

describe("settingsFromServer", () => {
  it("reads an old genre spelling as the current id, like the read on open, without writing", () => {
    expect(settingsFromServer({ genreHint: "Sci-Fi", targetDuration: "60s" }).genreHint).not.toBe("Sci-Fi");
    expect(settingsFromServer({ genreHint: "romance_fantasy" })).toEqual({ genreHint: "romance_fantasy" });
  });

  it("leaves 'Fantasy' for the producer to choose, as on open", () => {
    expect(settingsFromServer({ genreHint: "Fantasy" }).genreHint).toBe("Fantasy");
  });
});
