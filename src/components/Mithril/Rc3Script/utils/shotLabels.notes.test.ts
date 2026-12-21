import { describe, expect, it } from "vitest";
import { translate } from "@/lib/i18n";
import { shotIdIn, shotLabel, withoutIds } from "./shotLabels";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "en");

describe("AI notes as a producer reads them", () => {
  it("names the shot by its label and leaves asset ids out", () => {
    const note = "In S03_SH030 Elisa (CHAR:C_ELISA) faces the door (BG:L_HALL, N), see S03_SHOT031.";
    expect(withoutIds(t, note)).toBe(`In ${shotLabel(t, "S03_SH030")} Elisa faces the door, see ${shotLabel(t, "S03_SHOT031")}.`);
    expect(shotIdIn(note)).toBe("S03_SH030");
    expect(shotIdIn("No shot here")).toBeNull();
  });
});
