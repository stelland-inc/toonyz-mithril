import { describe, expect, it } from "vitest";
import { deleteTarget, isRawImageKey, uploadTarget } from "./presignKeys";
import { getI2VPageKey, getIdConverterChapterKey, getIdConverterTextKey } from "@/components/Mithril/services/s3/types";
import {
  getWebtoonPreviewPageKey,
  getWebtoonReframeFramedKey,
  getWebtoonSliceKey,
} from "@/components/Mithril/services/s3/images";

/** M1 U3 (security): which keys a browser may upload to or delete directly. */
describe("uploadTarget", () => {
  it.each([
    ["i2v page", getI2VPageKey("p1", 3)],
    ["webtoon slice png", getWebtoonSliceKey("p1", 12, "png")],
    ["webtoon slice webp", getWebtoonSliceKey("p1", 0, "webp")],
    ["webtoon preview page", getWebtoonPreviewPageKey("p1", 7)],
    ["webtoon reframe", getWebtoonReframeFramedKey("p1", 2, 4, 55.4, 100)],
  ])("every caller's own key is allowed, for its project: %s", (_, key) => {
    expect(uploadTarget(key)).toEqual({ kind: "project", projectId: "p1" });
  });

  it("the 3D screenshot tool's temporary file belongs to no project", () => {
    expect(uploadTarget("mithril/3d-screenshots/1732600000000-scene_1.glb")).toEqual({ kind: "shared" });
  });

  it.each([
    ["a conversion chunk", "mithril/p1/id-converter/0b8e5c1e-1111-4222-8333-944455556666/chunk-0000.txt"],
    ["a tag report", "mithril/p1/id-converter/0b8e5c1e-1111-4222-8333-944455556666/chunk-0000.tags.json"],
    ["a converted text", "mithril/p1/id-converter/0b8e5c1e-1111-4222-8333-944455556666/converted.txt"],
    ["a chapter's converted text", "mithril/p1/id-converter/job/chapter-c1.txt"],
    ["the tag report of a job", "mithril/p1/id-converter/job/tag-report.json"],
    ["the story's original", getIdConverterTextKey("p1")],
    ["a chapter original", getIdConverterChapterKey("p1", "f1")],
    ["the pending story", "mithril/p1/id-converter/pending.txt"],
    ["a run's text", "rc3/p1/run-1/source.txt"],
    ["a character image", "mithril/p1/characters/c1.webp"],
    ["a video", "mithril/p1/videos/clip.mp4"],
    ["another bucket path", "uploads/p1/i2v/pages/1.webp"],
    ["a leading slash", "/mithril/p1/i2v/pages/1.webp"],
    ["a path step", "mithril/p1/i2v/pages/../../id-converter/job/chunk-0000.txt"],
    ["a dot in the project", "mithril/p.1/i2v/pages/1.webp"],
    ["a slash in the project", "mithril/p1/x/i2v/pages/1.webp"],
    ["a trailing extra", "mithril/p1/i2v/pages/1.webp/chunk-0000.txt"],
    ["a suffix after the extension", "mithril/p1/i2v/pages/1.webpx"],
    ["a different extension", "mithril/p1/i2v/pages/1.txt"],
    ["a newline", "mithril/p1/i2v/pages/1.webp\n"],
    ["a screenshot with a path step", "mithril/3d-screenshots/1-..secret"],
    ["a screenshot in a folder", "mithril/3d-screenshots/1-a/b"],
    ["an empty key", ""],
  ])("everything else is refused: %s", (_, key) => {
    expect(uploadTarget(key)).toBeNull();
  });

  it.each([undefined, null, 3, ["mithril/p1/i2v/pages/1.webp"], { key: "x" }])("a key that is not text is refused: %s", (key) => {
    expect(uploadTarget(key)).toBeNull();
  });

  it("an overlong key is refused", () => {
    expect(uploadTarget(`mithril/p1/i2v/pages/1.webp${"x".repeat(1100)}`)).toBeNull();
    expect(uploadTarget(`mithril/${"a".repeat(129)}/i2v/pages/1.webp`)).toBeNull();
    expect(uploadTarget(`mithril/${"a".repeat(128)}/i2v/pages/1.webp`)).toEqual({ kind: "project", projectId: "a".repeat(128) });
  });
});

describe("deleteTarget", () => {
  it("only a preview page or a 3D screenshot may be deleted", () => {
    expect(deleteTarget(getWebtoonPreviewPageKey("p1", 7))).toEqual({ kind: "project", projectId: "p1" });
    expect(deleteTarget("mithril/3d-screenshots/1732600000000-scene_1.glb")).toEqual({ kind: "shared" });
  });

  it.each([
    getI2VPageKey("p1", 3),
    getWebtoonSliceKey("p1", 1, "png"),
    "mithril/p1/id-converter/job/chunk-0000.txt",
    "mithril/p1/id-converter/job/chunk-0000.tags.json",
    getIdConverterTextKey("p1"),
    "mithril/p1/webtoon/preview-cache/",
    "mithril/p1/webtoon/preview-cache/page_1.png/x",
  ])("nothing else: %s", (key) => {
    expect(deleteTarget(key)).toBeNull();
  });
});

describe("isRawImageKey", () => {
  it.each([
    ["p1", "mithril/p1/thumbnail/1.png"],
    ["p1", "mithril/p1/webtoon/bubbles/b_1.png"],
    ["p1", "mithril/p1/a b/c%20d.JPEG"],
    ["p1", "mithril/p1/x.gif"],
  ])("one of the project's image files: %s %s", (projectId, key) => {
    expect(isRawImageKey(projectId, key)).toBe(true);
  });

  it.each([
    ["p1", "mithril/p1/id-converter/job/chunk-0000.txt"],
    ["p1", "mithril/p1/id-converter/job/chunk-0000.tags.json"],
    ["p1", "mithril/p1/id-converter/source.txt"],
    ["p1", "mithril/p1/id-converter/job/x.png"],
    ["p1", "mithril/p1/thumbnail/1.txt"],
    ["p1", "mithril/p1/thumbnail/1.png.json"],
    ["p1", "mithril/p2/thumbnail/1.png"],
    ["p1", "mithril/p1/../p2/thumbnail/1.png"],
    ["p1", "mithril/p1/./x.png"],
    ["p1", "mithril/p1//x.png"],
    ["p1", "mithril/p1/a/../id-converter/x.png"],
    ["p1", "mithril/p1/a/b/../../x.png"],
    ["p1", "mithril/p1/a/./x.png"],
    ["p1", "mithril/p1/a//x.png"],
    ["p1", "mithril/p1/a/b/x\u0000.png"],
    ["p1", "mithril/p1/x\u0007.png"],
    ["p1", "mithril/p1/x.png\n"],
    ["p1", "mithril/p1/"],
    ["p1", "/mithril/p1/x.png"],
    ["p/1", "mithril/p/1/x.png"],
    ["p.1", "mithril/p.1/x.png"],
    ["", "mithril//x.png"],
    [undefined, "mithril/p1/x.png"],
    ["p1", 3],
  ])("anything else is refused: %s %s", (projectId, key) => {
    expect(isRawImageKey(projectId, key)).toBe(false);
  });
});

