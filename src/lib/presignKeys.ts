/**
 * The S3 keys a browser may upload to directly (`POST /api/mithril/s3/presign`) or delete (`DELETE`), and nothing else.
 *
 * Every other key is refused, and with it everything the server writes for itself: the conversion's chunks, tag reports
 * and converted text (`mithril/{project}/id-converter/{job}/…`), the story's original (`…/id-converter/source.txt`, the
 * chapter files: the text route writes those, for the project's owner), and any other project's or the app's files.
 * One pattern per caller in `src/components/Mithril/services/s3/images.ts` and the 3D screenshot tool; a new caller
 * adds its pattern here.
 */

const PROJECT = "([A-Za-z0-9_-]{1,128})";

/** Uploads under a project, one pattern per caller (named beside it). */
const PROJECT_UPLOADS: ReadonlyArray<RegExp> = [
  new RegExp(`^mithril/${PROJECT}/i2v/pages/\\d{1,6}\\.webp$`), // uploadI2VPageImage
  new RegExp(`^mithril/${PROJECT}/webtoon/slices/slice_\\d{1,6}\\.(png|webp)$`), // uploadWebtoonSliceImage
  new RegExp(`^mithril/${PROJECT}/webtoon/preview-cache/page_\\d{1,6}\\.png$`), // uploadWebtoonPreviewPageImage
  new RegExp(`^mithril/${PROJECT}/webtoon/reframe-framed/page_\\d{1,6}/panel_\\d{1,6}_w\\d{1,3}h\\d{1,3}\\.png$`), // uploadWebtoonReframeFramedImage
];

/** Deletes under a project: the preview cache only (deleteWebtoonPreviewPageImage). */
const PROJECT_DELETES: ReadonlyArray<RegExp> = [
  new RegExp(`^mithril/${PROJECT}/webtoon/preview-cache/page_\\d{1,6}\\.png$`),
];

/** The 3D screenshot tool's temporary files, which belong to no project (its own sanitized file name). */
const SHARED = /^mithril\/3d-screenshots\/\d{1,16}-[A-Za-z0-9._-]{1,200}$/;

export type PresignTarget = { kind: "project"; projectId: string } | { kind: "shared" } | null;

function target(key: unknown, projectPatterns: ReadonlyArray<RegExp>): PresignTarget {
  if (typeof key !== "string") return null; // every pattern bounds the length (a project ID is at most 128)
  for (const pattern of projectPatterns) {
    const match = pattern.exec(key);
    if (match) return { kind: "project", projectId: match[1] };
  }
  if (SHARED.test(key) && !key.includes("..")) return { kind: "shared" };
  return null;
}

/** What an upload key belongs to, or null when no browser may upload to it. */
export function uploadTarget(key: unknown): PresignTarget {
  return target(key, PROJECT_UPLOADS);
}

/**
 * Whether ``key`` may be a ``raw`` image key of ``projectId`` (the image route's overwrite, thumbnail and speech-bubble
 * uploads and its raw deletes; the keys come from the project's own image URLs): one of the project's image files, never
 * anything under its ``id-converter/`` (the story's originals, a conversion's chunks and tag reports) and never a text or
 * JSON file.
 */
export function isRawImageKey(projectId: unknown, key: unknown): boolean {
  if (typeof projectId !== "string" || typeof key !== "string") return false;
  const prefix = `mithril/${projectId}/`;
  if (!new RegExp(`^${PROJECT}$`).test(projectId) || !key.startsWith(prefix)) return false;
  const segments = key.slice(prefix.length).split("/");
  if (segments[0] === "id-converter") return false;
  if (segments.some((s) => s === "" || s === "." || s === ".." || /[\u0000-\u001f\u007f]/.test(s))) return false;
  return /\.(webp|png|jpe?g|gif)$/i.test(segments[segments.length - 1]);
}

/** What a delete key belongs to, or null when no browser may delete it. */
export function deleteTarget(key: unknown): PresignTarget {
  return target(key, PROJECT_DELETES);
}
