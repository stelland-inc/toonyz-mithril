import { collection, getDocs, query, where } from "firebase/firestore";
import { db } from "@/lib/firestore";
import { canWriteProject, PROJECT_ID, type ProjectUser } from "@/lib/projectAccess";

/**
 * SR-1 containment (Phase 0, P0-3): what the S3 read proxy (`/api/mithril/s3/proxy`) may read, and for whom.
 *
 * - **Where:** only the app's own buckets (pictures, videos, props), at the two direct S3 host forms the app stores, and
 *   the videos CDN. No other bucket the server's credentials can read, and no path-style S3 address.
 * - **What:** every key is placed by its prefix. A key holding a project is readable by that project's owner or an admin
 *   (`canWriteProject`: the page's one access rule, `hasProjectAccess`). A root-level video file is the project's whose
 *   job made it (`job_queue`). The anime-background tool's files, which have no owner yet, need a sign-in only (owner's
 *   choice, 2026-11-28; binding them to a user is SR-5, Phase 3). Everything else is for admins only.
 * - **Which key:** exactly the key each branch reads, after the URL parser's normalization. The S3 SDK sends the URL's
 *   path as the key, literally (it escapes `%` itself), so a direct S3 address is checked on that literal key. Behind the
 *   CDN, S3 decodes the request path once, so a CDN address is checked on the path decoded once, and the CDN is sent
 *   the path unchanged. A key with an encoded slash or backslash, an undecodable escape, a control character, or an
 *   empty, `.` or `..` segment is refused.
 *
 * This contains SR-1; it does not fix it. How strong it is depends on the Firestore rules for sessions, `ownerId` and
 * `job_queue`, as `canWriteProject` already does.
 */

export type ReadLocation =
  /** `key`: the literal key the SDK reads, which is also the key checked. */
  | { kind: "s3"; bucket: string; key: string }
  /** `key`: the key S3 reads behind the CDN (the path decoded once), checked; `path`: the path sent to the CDN as is. */
  | { kind: "cdn"; host: string; key: string; path: string };

export type KeyAccess =
  | { kind: "project"; projectId: string }
  | { kind: "video-file"; name: string }
  | { kind: "signed-in" }
  | { kind: "admin" }
  | { kind: "invalid" };

export interface ProxyHosts {
  /** Direct S3 host (lower case) → its bucket. */
  s3: Map<string, string>;
  /** CDN hosts (lower case). */
  cdn: Set<string>;
}

function hostOf(value: string | undefined): string | null {
  if (!value) return null;
  try {
    return new URL(value.startsWith("http://") || value.startsWith("https://") ? value : `https://${value}`).hostname.toLowerCase();
  } catch {
    return null;
  }
}

/** The app's own buckets and the videos CDN, from the environment (read per request, as the route always did). */
export function proxyHosts(env: NodeJS.ProcessEnv = process.env): ProxyHosts {
  // The same fallbacks the app's own routes use (videos: `s3/video`, `copy-project`, `clear-project`; props: `prop-design`).
  const buckets = [env.NEXT_PUBLIC_AWS_BUCKET_NAME, env.VIDEOS_BUCKET_NAME || "toonyzvideosbucket", env.AWS_S3_BUCKET || "toonyzbucket"];
  const s3 = new Map<string, string>();
  for (const bucket of buckets) {
    if (!bucket || !/^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$/.test(bucket)) continue;
    s3.set(`${bucket}.s3.amazonaws.com`, bucket);
    s3.set(`${bucket}.s3.ap-northeast-2.amazonaws.com`, bucket);
  }
  const cdn = new Set<string>();
  const videosCdn = hostOf(env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT);
  if (videosCdn && !s3.has(videosCdn)) cdn.add(videosCdn);
  return { s3, cdn };
}

/** Every host the proxy may fetch from. */
export function allHosts(hosts: ProxyHosts): Set<string> {
  return new Set([...hosts.s3.keys(), ...hosts.cdn]);
}

/** Where a URL points, or null when it is not one of the app's hosts or its key cannot be read safely. */
export function locate(url: URL, hosts: ProxyHosts): ReadLocation | null {
  const host = url.hostname.toLowerCase();
  const rawKey = url.pathname.slice(1);
  if (!rawKey || /%2f|%5c/i.test(rawKey)) return null;
  let key: string;
  try {
    key = decodeURIComponent(rawKey);
  } catch {
    return null;
  }
  const bucket = hosts.s3.get(host);
  if (bucket) return { kind: "s3", bucket, key: rawKey };
  if (hosts.cdn.has(host)) return { kind: "cdn", host, key, path: url.pathname };
  return null;
}

/** Prefixes whose second segment is the project. */
const PROJECT_AT_2 = new Set(["projects", "images", "backgrounds", "props", "refs", "rc3", "story-adaptation", "video-splitter"]);
/** `mithril/{segment}` names that are never projects: the app's own folders under `mithril/`. */
const MITHRIL_RESERVED = new Set(["temp", "3d-screenshots", "rc3", "story-splitter", "eval"]);
/** A root-level video file, as the video workers name them (`{provider}_{ms}_{job}.mp4`, `sora_…`, `video_…`). */
const ROOT_VIDEO_FILE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,250}\.mp4$/;

function projectAt(segments: string[], index: number): KeyAccess {
  const projectId = segments[index];
  // The project must hold a file: at least one segment after it.
  if (segments.length <= index + 1 || !PROJECT_ID.test(projectId)) return { kind: "invalid" };
  return { kind: "project", projectId };
}

/** Who may read a key (see the module comment). */
export function keyAccess(key: string): KeyAccess {
  const segments = key.split("/");
  if (segments.some((s) => s === "" || s === "." || s === ".." || s.includes("\\") || /[\u0000-\u001f\u007f]/.test(s))) {
    return { kind: "invalid" };
  }
  const [first, second, third] = segments;
  if (segments.length === 1) return ROOT_VIDEO_FILE.test(first) ? { kind: "video-file", name: first } : { kind: "admin" };
  if (first === "mithril") {
    if (!MITHRIL_RESERVED.has(second)) return projectAt(segments, 1);
    if (second === "rc3") return projectAt(segments, 2);
    if (second === "story-splitter" && (third === "inputs" || third === "results")) return projectAt(segments, 3);
    if (second === "eval" && third === "frames") return projectAt(segments, 3);
    if (second === "temp" && third === "video-frames") return projectAt(segments, 3);
    return { kind: "admin" };
  }
  if (PROJECT_AT_2.has(first)) return projectAt(segments, 1);
  if ((first === "rc3-bible" || first === "voice-bible") && second === "projects") return projectAt(segments, 2);
  if (first === "tools" && second === "anime-bg" && segments.length >= 4) return { kind: "signed-in" };
  return { kind: "admin" };
}

/**
 * The projects whose jobs made a root-level video file (`job_queue.s3_file_name`). Only the backend writes `job_queue`;
 * see `videoFileAccess.ts` for why a forged job cannot claim an existing file.
 */
export async function projectsOfVideoFile(name: string): Promise<string[]> {
  const snapshot = await getDocs(query(collection(db, "job_queue"), where("s3_file_name", "==", name)));
  return snapshot.docs.map((job) => job.data()).filter((data) => data.s3_file_name === name).map((data) => data.project_id);
}

/** Whether this signed-in user may read this key through the proxy. */
export async function mayRead(user: ProjectUser, key: string): Promise<boolean> {
  const access = keyAccess(key);
  switch (access.kind) {
    case "project":
      return canWriteProject(user, access.projectId);
    case "video-file": {
      if (user.role === "admin") return true;
      const projects = await projectsOfVideoFile(access.name);
      // A file with no job cannot be shown to be anyone's (the older video page's files): admins only.
      if (projects.length === 0) return false;
      for (const projectId of new Set(projects)) {
        if (!(await canWriteProject(user, projectId))) return false;
      }
      return true;
    }
    case "signed-in":
      return true;
    case "admin":
      return user.role === "admin";
    default:
      return false;
  }
}

/**
 * SR-10 (Phase 0, fixed with P0-3): a stored file is never served as a page of the app's own origin. Only images,
 * video, audio, plain text and JSON are answered as themselves (the media type alone, parameters normalized); anything
 * else (HTML, XML, scripts, PDFs, no type) is answered as a download. Every answer that carries a file is also
 * unsniffable and sandboxed, so not even an inline type (an SVG, say) can run as the app.
 */
const INLINE_MEDIA_TYPE = /^(?:image|video|audio)\/[a-z0-9][a-z0-9.+-]{0,126}$/;

export function safeContentHeaders(storedType: string | null | undefined): Record<string, string> {
  const mediaType = (storedType ?? "").split(";")[0].trim().toLowerCase();
  const answered =
    mediaType === "text/plain"
      ? "text/plain; charset=utf-8"
      : mediaType === "application/json"
        ? "application/json; charset=utf-8"
        : INLINE_MEDIA_TYPE.test(mediaType)
          ? mediaType
          : null;
  return {
    "Content-Type": answered ?? "application/octet-stream",
    ...(answered ? {} : { "Content-Disposition": "attachment" }),
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox",
  };
}

/**
 * SR-2 (Phase 0, P0-4): what the video download and ZIP routes may read. The read proxy's rule (`mayRead`), except that
 * the anime-background tool's sign-in-only kind is admins only here (owner's decision, 2026-11-28, review L2): those
 * routes serve videos, and every key of no project is admins only there.
 */
export async function mayReadVideo(user: ProjectUser, key: string): Promise<boolean> {
  if (keyAccess(key).kind === "signed-in") return user.role === "admin";
  return mayRead(user, key);
}
