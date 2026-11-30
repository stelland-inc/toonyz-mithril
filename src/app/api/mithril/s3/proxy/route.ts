import { NextRequest, NextResponse } from "next/server";
import { GetObjectCommand } from "@aws-sdk/client-s3";
import { s3Client } from "@/utils/s3";
import { assertAllowedUrl } from "@/utils/urlSafety";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { allHosts, locate, mayRead, proxyHosts, safeContentHeaders, type ReadLocation } from "@/lib/proxyReadAccess";

import * as Sentry from "@sentry/nextjs";
/** The bucket `/api/mithril/s3/text` writes Story setup's texts to. */
const TEXT_BUCKET = process.env.NEXT_PUBLIC_AWS_BUCKET_NAME;
/**
 * Audit D: Story setup's story texts that keep their address when a story is replaced (getIdConverterTextKey,
 * getIdConverterPendingTextKey). Every other stored text gets a new address per job or upload.
 */
const FIXED_STORY_TEXT_KEY = /^mithril\/[^/]+\/id-converter\/(source|pending)\.txt$/;

type StoryTextLocation = { bucket: string | undefined; key: string };

/**
 * Audit D (MITH-AUD-48): a fixed story text, in either address form a caller may hold: the CDN address (the sandbox's
 * NEXT_PUBLIC_PICTURES_S3) or the bucket's own S3 address (production's). Null for every other request.
 */
function storyTextLocation(location: ReadLocation): StoryTextLocation | null {
  if (!FIXED_STORY_TEXT_KEY.test(location.key)) return null;
  return { bucket: location.kind === "s3" ? location.bucket : TEXT_BUCKET, key: location.key };
}

/**
 * SR-1 (Phase 0 containment): a refusal, before any read. Same-origin callers only, so no CORS header; never cached.
 * The key is not echoed or logged.
 */
function refuse(status: 400 | 401 | 403, error: string, reason: string, userId?: string) {
  if (status === 403) console.warn(`[s3-proxy] refused (${reason}) user=${userId ?? "none"}`);
  return failure(status, error);
}

/** Every answer that is not a file: never cached, and a fixed message, never an internal one (SR-1 review L1). */
function failure(status: number, error: string) {
  return NextResponse.json({ error }, { status, headers: { "Cache-Control": "no-store" } });
}

function storyTextError(
  status: number,
  code: "story_text_not_found" | "story_text_unavailable",
  message: string,
  error: unknown,
  where: StoryTextLocation
) {
  Sentry.captureException(error, { tags: { route: "s3-proxy", code }, extra: { bucket: where.bucket, key: where.key } });
  console.error(`[s3-proxy] ${code} (${where.bucket ?? "no bucket"}/${where.key}):`, error instanceof Error ? error.message : error);
  return NextResponse.json({ error: message, code }, { status, headers: { "Cache-Control": "no-store" } });
}

/**
 * Audit D (MITH-AUD-48): a fixed story text is replaced at the same address, so any kept copy can be the previous
 * story: the browser's, the Next.js data cache of an upstream fetch, the CDN's (one per compression type). It is read
 * from the bucket, which returns the version just written, for every caller (`fresh=1` or not), and the browser is told
 * not to keep it. A failed read is a clear error, reported to Sentry, never a possibly older copy.
 */
async function readStoryText(where: StoryTextLocation): Promise<NextResponse> {
  if (!where.bucket) {
    return storyTextError(
      500,
      "story_text_unavailable",
      "Story text storage is not configured.",
      new Error("NEXT_PUBLIC_AWS_BUCKET_NAME is not set"),
      where
    );
  }
  let bytes: Uint8Array;
  let contentType: string;
  try {
    const s3Response = await s3Client.send(new GetObjectCommand({ Bucket: where.bucket, Key: where.key }));
    if (!s3Response.Body) throw new Error("S3 returned no body");
    bytes = await s3Response.Body.transformToByteArray();
    contentType = s3Response.ContentType || "text/plain; charset=utf-8";
  } catch (error) {
    const err = error as { name?: string; $metadata?: { httpStatusCode?: number } };
    return err?.name === "NoSuchKey" || err?.$metadata?.httpStatusCode === 404
      ? storyTextError(404, "story_text_not_found", "The story text is not in storage.", error, where)
      : storyTextError(502, "story_text_unavailable", "The story text could not be read from storage.", error, where);
  }
  // Exactly these bytes: a small read can be a view into a larger shared buffer.
  const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
  return new NextResponse(buffer, {
    status: 200,
    headers: {
      ...safeContentHeaders(contentType),
      "Content-Length": buffer.byteLength.toString(),
      "Cache-Control": "no-store",
    },
  });
}

// OPTIONS: the callers are same-origin pages, so no CORS is granted (SR-1).
export async function OPTIONS() {
  return new NextResponse(null, { status: 204, headers: { Allow: "GET, OPTIONS" } });
}

// GET - Proxy fetch for S3/CloudFront resources to avoid CORS issues
export async function GET(request: NextRequest) {
  // SR-1: signed in first, before the URL is even read.
  const session = await getCurrentSession();
  if (!session) return refuse(401, "Authentication required", "no session");

  const url = request.nextUrl.searchParams.get("url");
  // Audit D (MITH-AUD-48): `fresh=1` asks for the stored version now: the upstream fetch skips Next.js 14's data cache
  // and the browser is told not to keep the answer. Opt-in for every other request. The two fixed story texts are
  // always read from the bucket, with or without it (`readStoryText`).
  const fresh = request.nextUrl.searchParams.get("fresh") === "1";

  if (!url) return failure(400, "URL parameter is required");

  // SR-1: only the app's own buckets and the videos CDN, then only a key this user may read; all before any read.
  const hosts = proxyHosts();
  let candidate: URL;
  try {
    candidate = new URL(url);
  } catch {
    return refuse(400, "Invalid URL", "bad url");
  }
  if (!locate(candidate, hosts)) return refuse(403, "Forbidden", "not an app host or key", session.userId);

  try {
    const parsedUrl = await assertAllowedUrl(url, { allowedHostSuffixes: [], allowedHostnames: allHosts(hosts) });
    const location = locate(parsedUrl, hosts);
    if (!location) return refuse(403, "Forbidden", "not an app host or key", session.userId);
    if (!(await mayRead(session, location.key))) return refuse(403, "Forbidden", "no access to this key", session.userId);

    const storyText = storyTextLocation(location);
    if (storyText) return await readStoryText(storyText);

    let contentType: string;
    let buffer: ArrayBuffer;

    if (location.kind === "s3") {
      // URL format: https://<bucket>.s3.<region>.amazonaws.com/<key>; the key read is the key checked (as before: the
      // URL's own path, which the SDK sends literally).
      const bucket = location.bucket;
      const s3Key = location.key;
      console.log(`[s3-proxy] Fetching private S3 object: bucket=${bucket} key=${s3Key}`);
      const cmd = new GetObjectCommand({ Bucket: bucket, Key: s3Key });
      const s3Response = await s3Client.send(cmd);
      const bytes = await s3Response.Body!.transformToByteArray();
      contentType = s3Response.ContentType || "application/octet-stream";
      buffer = bytes.buffer as ArrayBuffer;
    } else {
      const normalizedHost = location.host;
      const canonicalUrl = new URL(`https://${normalizedHost}`);
      // The path exactly as checked: behind the CDN, S3 decodes it once into the key that was checked.
      canonicalUrl.pathname = location.path;
      canonicalUrl.search = parsedUrl.search;
      const response = await fetch(canonicalUrl.toString(), { redirect: "error", ...(fresh ? { cache: "no-store" as const } : {}) }); // codeql[js/server-side-request-forgery]
      if (!response.ok) return failure(response.status, `Failed to fetch resource: ${response.status}`);
      contentType = response.headers.get("content-type") || "application/octet-stream";
      buffer = await response.arrayBuffer();
    }

    // Return the resource with proper headers
    return new NextResponse(buffer, {
      status: 200,
      headers: {
        ...safeContentHeaders(contentType),
        "Content-Length": buffer.byteLength.toString(),
        // Shorter cache for text files, longer for media. Private (SR-1): an answer behind a session is never kept by a
        // shared cache.
        "Cache-Control": fresh
          ? "no-store"
          : contentType.startsWith("text/")
            ? "private, max-age=3600"
            : "private, max-age=31536000, immutable",
      },
    });
  } catch (error) {
    Sentry.captureException(error);
    const message = error instanceof Error ? error.message : String(error);
    console.error("[s3-proxy] Error:", message);
    // The detail goes to the server's log and Sentry only (SR-1 review L1).
    return failure(500, "The resource could not be read.");
  }
}
