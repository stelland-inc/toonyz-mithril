import { describe, expect, it } from "vitest";
import { attachmentHeader, safeFileName } from "./downloadName";

/** SR-2 (P0-4): a page-chosen file name never shapes a header or a ZIP entry beyond its own name. */
describe("safeFileName", () => {
  it.each([
    ["clip_1.mp4", "clip_1.mp4"],
    ["장면 1 클립 2.mp4", "장면 1 클립 2.mp4"],
    ["../../etc/passwd", "passwd"],
    ["a/b/c.mp4", "c.mp4"],
    ["a\\b\\c.mp4", "c.mp4"],
    ['x"; filename*=UTF-8\'\'evil.html', "x; filename*=UTF-8''evil.html"],
    ["line\r\nX-Injected: 1.mp4", "line X-Injected: 1.mp4"],
    ["tab\tand  spaces.mp4", "tab and spaces.mp4"],
    ["  padded.mp4  ", "padded.mp4"],
    ["nul\u0000.mp4", "nul.mp4"],
    ["c1\u0085.mp4", "c1.mp4"],
    ["clip\u202Egnp.mp4", "clipgnp.mp4"], // a right-to-left override (review L3)
    ["a\u200Bb\uFEFF.mp4", "ab.mp4"], // zero-width characters
    ["...x.mp4", "...x.mp4"],
  ])("%j becomes %j", (name, safe) => {
    expect(safeFileName(name, "fallback.mp4")).toBe(safe);
  });

  it.each([[""], ["   "], ["."], [".."], ["..."], [".. ."], ["..\u200B"], ["a/.."], ["dir/"], [undefined], [null], [42], [{ name: "x" }]])(
    "%j falls back",
    (name) => {
      expect(safeFileName(name, "fallback.mp4")).toBe("fallback.mp4");
    }
  );

  it("the fallback is cleaned the same way; only the last resort is used as it is (review L1)", () => {
    expect(safeFileName(undefined, 'a"; filename*=x.mp4')).toBe("a; filename*=x.mp4");
    expect(safeFileName("..", "scene_../../x1_clip_1.mp4")).toBe("x1_clip_1.mp4");
    expect(safeFileName(undefined, "..", "video.mp4")).toBe("video.mp4");
    expect(safeFileName(undefined, undefined)).toBe("file");
  });

  it("is cut to 150 characters, never inside a character", () => {
    expect(safeFileName("a".repeat(300), "f")).toBe("a".repeat(150));
    const emoji = "😀".repeat(200);
    const cut = safeFileName(emoji, "f");
    expect(Array.from(cut)).toHaveLength(150);
    expect(cut).toBe("😀".repeat(150));
  });

  it("a name cut at a space keeps no space at its end (gate GS-9)", () => {
    expect(safeFileName(`${"a".repeat(149)} bc.mp4`, "f")).toBe("a".repeat(149));
    expect(safeFileName(`${"가".repeat(149)} 나다.mp4`, "f")).toBe("가".repeat(149));
  });

  it("a broken surrogate never makes the name unusable", () => {
    const safe = safeFileName("bad\uD800name.mp4", "f");
    expect(() => encodeURIComponent(safe)).not.toThrow();
    expect(safe).toBe("bad�name.mp4");
  });
});

describe("attachmentHeader", () => {
  it("gives an ASCII filename and the full UTF-8 name", () => {
    expect(attachmentHeader("clip_1.mp4", "f")).toBe(`attachment; filename="clip_1.mp4"; filename*=UTF-8''clip_1.mp4`);
    expect(attachmentHeader("장면 1.mp4", "f")).toBe(
      `attachment; filename="__ 1.mp4"; filename*=UTF-8''%EC%9E%A5%EB%A9%B4%201.mp4`
    );
  });

  it("can never end the quoted name or add a parameter or a header line", () => {
    for (const name of ['x"; y="z', "a\r\nb", 'q\\"r', "100%.mp4", "it's (1)*.mp4", "a;b=c.mp4"]) {
      const header = attachmentHeader(name, "f");
      expect(header).not.toMatch(/[\r\n]/);
      expect(header).toMatch(/^attachment; filename="[^"\\]*"; filename\*=UTF-8''[A-Za-z0-9!#$&+.^_`|~%-]*$/);
      expect(Array.from(header).every((c) => c.charCodeAt(0) <= 0x7e)).toBe(true);
    }
  });

  it("a % in the plain name becomes _ (so it is never read as an escape); the UTF-8 name keeps it", () => {
    expect(attachmentHeader("100%.mp4", "f")).toBe(`attachment; filename="100_.mp4"; filename*=UTF-8''100%25.mp4`);
  });

  it("a quote in the fallback can never end the quoted name (review L1)", () => {
    const header = attachmentHeader(undefined, 'a"; filename*=UTF-8\'\'evil.html; x=".mp4', "video.mp4");
    expect(header).toMatch(/^attachment; filename="[^"\\]*"; filename\*=UTF-8''[A-Za-z0-9!#$&+.^_`|~%-]*$/);
  });

  it("uses the fallback when the page gives no usable name", () => {
    expect(attachmentHeader(undefined, "videos.zip")).toBe(`attachment; filename="videos.zip"; filename*=UTF-8''videos.zip`);
  });
});
