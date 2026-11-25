import { describe, expect, it } from "vitest";
import { isHeadingLine, isSceneBreak, toParagraphs } from "./storyText";

describe("story reader text layout", () => {
  it("splits on line breaks and drops blank lines", () => {
    expect(toParagraphs("첫 문단\n\n둘째 문단\r\n  \n셋째")).toEqual(["첫 문단", "둘째 문단", "셋째"]);
  });

  it("recognises scene breaks", () => {
    for (const line of ["*", "***", "＊ ＊ ＊", "- - -"]) expect(isSceneBreak(line)).toBe(true);
    for (const line of ["*강조*", "그래", ""]) expect(isSceneBreak(line)).toBe(false);
  });

  it("recognises chapter and section headings, and nothing else", () => {
    for (const line of ["사방신의 수호자 1화", "1. 대리성전이", "제3장", "12화", "Chapter 2", "EP 4", "프롤로그"]) {
      expect(isHeadingLine(line)).toBe(true);
    }
    for (const line of ["“정말? 정말 내가 제일 좋아?”", "그래서 그는 문을 열었다. 아주 오래 망설인 끝에, 마침내.", "응."]) {
      expect(isHeadingLine(line)).toBe(false);
    }
  });
});
