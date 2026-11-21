import { NextRequest, NextResponse } from "next/server";
import { GetObjectCommand } from "@aws-sdk/client-s3";
import { s3Client } from "@/utils/s3";
import { assertAllowedUrl } from "@/utils/urlSafety";

import * as Sentry from "@sentry/nextjs";
const VIDEOS_CLOUDFRONT = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT;
/** The bucket `/api/mithril/s3/text` writes Story setup's texts to. */
const TEXT_BUCKET = process.env.NEXT_PUBLIC_AWS_BUCKET_NAME;
/**
 * Audit D: Story setup's story texts that keep their address when a story is replaced (getIdConverterTextKey,
 * getIdConverterPendingTextKey). Every other stored text gets a new address per job or upload.
 */
const FIXED_STORY_TEXT_KEY = /^mithril\/[^/]+\/id-converter\/(source|pending)\.txt$/;

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

type StoryTextLocation = { bucket: string | undefined; key: string };

/**
 * Audit D (MITH-AUD-48): a fixed story text, in either address form a caller may hold: the CDN address (the sandbox's
 * NEXT_PUBLIC_PICTURES_S3) or the bucket's own S3 address (production's). Null for every other request.
 */
function storyTextLocation(parsedUrl: URL, isDirectS3: boolean, cdnHost: string | null): StoryTextLocation | null {
  let key: string;
  try {
    key = decodeURIComponent(parsedUrl.pathname.slice(1));
  } catch {
    return null;
  }
  if (!FIXED_STORY_TEXT_KEY.test(key)) return null;
  if (isDirectS3) return { bucket: parsedUrl.hostname.split(".")[0], key };
  if (cdnHost && parsedUrl.hostname.toLowerCase() === cdnHost) return { bucket: TEXT_BUCKET, key };
  return null;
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
  return NextResponse.json({ error: message, code }, { status, headers: { "Cache-Control": "no-store", ...CORS_HEADERS } });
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
      "Content-Type": contentType,
      "Content-Length": buffer.byteLength.toString(),
      "Cache-Control": "no-store",
      ...CORS_HEADERS,
    },
  });
}

// OPTIONS - Handle CORS preflight requests
export async function OPTIONS() {
  return new NextResponse(null, {
    status: 204,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Access-Control-Max-Age": "86400",
    },
  });
}

// GET - Proxy fetch for S3/CloudFront resources to avoid CORS issues
export async function GET(request: NextRequest) {
  const url = request.nextUrl.searchParams.get("url");
  // Audit D (MITH-AUD-48): `fresh=1` asks for the stored version now: the upstream fetch skips Next.js 14's data cache
  // and the browser is told not to keep the answer. Opt-in for every other request. The two fixed story texts are
  // always read from the bucket, with or without it (`readStoryText`).
  const fresh = request.nextUrl.searchParams.get("fresh") === "1";

  if (!url) {
    return NextResponse.json({ error: "URL parameter is required" }, { status: 400 });
  }

  try {
    const normalizedVideosCloudfrontHost = VIDEOS_CLOUDFRONT
      ? new URL(
          VIDEOS_CLOUDFRONT.startsWith("http://") || VIDEOS_CLOUDFRONT.startsWith("https://")
            ? VIDEOS_CLOUDFRONT
            : `https://${VIDEOS_CLOUDFRONT}`
        ).hostname.toLowerCase()
      : null;

    const allowedHostnames = new Set([
      "s3.amazonaws.com",
      "s3.ap-northeast-2.amazonaws.com",
      ...(normalizedVideosCloudfrontHost ? [normalizedVideosCloudfrontHost] : []),
    ]);

    const parsedUrl = await assertAllowedUrl(url, {
      allowedHostSuffixes: [
        ".s3.amazonaws.com",
        ".s3.ap-northeast-2.amazonaws.com",
      ],
      allowedHostnames,
    });

    // For direct S3 URLs (private bucket), use the SDK; for CloudFront, plain fetch is fine
    const isDirectS3 = parsedUrl.hostname.endsWith(".amazonaws.com") &&
      parsedUrl.hostname.includes(".s3.");

    const storyText = storyTextLocation(parsedUrl, isDirectS3, normalizedVideosCloudfrontHost);
    if (storyText) return await readStoryText(storyText);

    let contentType: string;
    let buffer: ArrayBuffer;

    if (isDirectS3) {
      // URL format: https://<bucket>.s3.<region>.amazonaws.com/<key>
      // Extract bucket from hostname and key from pathname
      const bucket = parsedUrl.hostname.split(".")[0];
      const s3Key = parsedUrl.pathname.slice(1);
      console.log(`[s3-proxy] Fetching private S3 object: bucket=${bucket} key=${s3Key}`);
      const cmd = new GetObjectCommand({ Bucket: bucket, Key: s3Key });
      const s3Response = await s3Client.send(cmd);
      const bytes = await s3Response.Body!.transformToByteArray();
      contentType = s3Response.ContentType || "application/octet-stream";
      buffer = bytes.buffer as ArrayBuffer;
    } else {
      const normalizedHost = parsedUrl.hostname.toLowerCase();
      if (!allowedHostnames.has(normalizedHost)) {
        throw new Error(`Disallowed hostname for proxy fetch: ${normalizedHost}`);
      }
      const canonicalUrl = new URL(`https://${normalizedHost}`);
      canonicalUrl.pathname = parsedUrl.pathname;
      canonicalUrl.search = parsedUrl.search;
      const response = await fetch(canonicalUrl.toString(), { redirect: "error", ...(fresh ? { cache: "no-store" as const } : {}) }); // codeql[js/server-side-request-forgery]
      if (!response.ok) {
        return NextResponse.json(
          { error: `Failed to fetch resource: ${response.status}` },
          { status: response.status }
        );
      }
      contentType = response.headers.get("content-type") || "application/octet-stream";
      buffer = await response.arrayBuffer();
    }

    // Return the resource with proper headers
    return new NextResponse(buffer, {
      status: 200,
      headers: {
        "Content-Type": contentType,
        "Content-Length": buffer.byteLength.toString(),
        // Use shorter cache for text files, longer for media
        "Cache-Control": fresh
          ? "no-store"
          : contentType.startsWith("text/")
            ? "public, max-age=3600"
            : "public, max-age=31536000, immutable",
        // Ensure CORS headers are set
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
      },
    });
  } catch (error) {
    Sentry.captureException(error);
    const message = error instanceof Error ? error.message : String(error);
    console.error("[s3-proxy] Error:", message);
    return NextResponse.json(
      { error: message },
      { status: 500 }
    );
  }
}
