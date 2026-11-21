import { NextRequest, NextResponse } from "next/server";
import { GetObjectCommand } from "@aws-sdk/client-s3";
import { s3Client } from "@/utils/s3";
import { assertAllowedUrl } from "@/utils/urlSafety";

import * as Sentry from "@sentry/nextjs";
const VIDEOS_CLOUDFRONT = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT;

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
  // Audit D (MITH-AUD-48): `fresh=1` asks for the stored version now. Story texts keep the same address when they are
  // replaced, and Next.js 14 keeps this route's upstream fetch in its data cache, so a plain read can return the
  // previous story. Opt-in: requests without it are fetched and cached as before.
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
