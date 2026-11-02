// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";
import { quickstartTextKey, takeStagedQuickstartText } from "./stagedText";

beforeEach(() => sessionStorage.clear());

describe("takeStagedQuickstartText", () => {
  it("returns the staged story once, then nothing", () => {
    sessionStorage.setItem(quickstartTextKey("p1"), JSON.stringify({ text: "본문", fileName: "novel.txt" }));
    expect(takeStagedQuickstartText("p1")).toEqual({ text: "본문", fileName: "novel.txt" });
    expect(sessionStorage.getItem(quickstartTextKey("p1"))).toBeNull();
    expect(takeStagedQuickstartText("p1")).toBeNull();
  });

  it("defaults the file name and ignores other projects", () => {
    sessionStorage.setItem(quickstartTextKey("p1"), JSON.stringify({ text: "x" }));
    expect(takeStagedQuickstartText("p2")).toBeNull();
    expect(takeStagedQuickstartText("p1")).toEqual({ text: "x", fileName: "Story text" });
  });

  it("returns null for blank or malformed entries", () => {
    sessionStorage.setItem(quickstartTextKey("a"), JSON.stringify({ text: "   " }));
    sessionStorage.setItem(quickstartTextKey("b"), "{not json");
    expect(takeStagedQuickstartText("a")).toBeNull();
    expect(takeStagedQuickstartText("b")).toBeNull();
  });
});
