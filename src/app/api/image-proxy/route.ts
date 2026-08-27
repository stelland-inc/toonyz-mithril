import { NextRequest, NextResponse } from "next/server";
import { assertAllowedUrl } from "@/utils/urlSafety";

import * as Sentry from "@sentry/nextjs";
/**
 * Image Proxy API
 *
 * Fetches an image from a URL (typically S3) and returns it as base64.
 * This bypasses CORS restrictions when the browser needs to read image data.
 */
export async function GET(request: NextRequest) {
  try {
    const url = request.nextUrl.searchParams.get("url");

    if (!url) {
      return NextResponse.json(
        { error: "URL parameter is required" },
        { status: 400 }
      );
    }

    // Validate URL is from expected domains (S3, CloudFront, or allowed hosts)
    const parsedUrl = await assertAllowedUrl(url, {
      allowedHostSuffixes: [
        ".s3.amazonaws.com",
        ".s3.ap-northeast-2.amazonaws.com",
        ".s3.ap-southeast-1.amazonaws.com",
        ".cloudfront.net",
      ],
      allowedHostnames: new Set([
        "s3.amazonaws.com",
        "s3.ap-northeast-2.amazonaws.com",
        "s3.ap-southeast-1.amazonaws.com",
      ]),
    });

    // Basic path hardening to avoid traversal-like payloads in object keys.
    if (parsedUrl.pathname.includes("..")) {
      return NextResponse.json(
        { error: "Disallowed URL path" },
        { status: 400 }
      );
    }

    const normalizedHost = parsedUrl.hostname.toLowerCase();
    const allowedExactHosts = new Set([
      "s3.amazonaws.com",
      "s3.ap-northeast-2.amazonaws.com",
      "s3.ap-southeast-1.amazonaws.com",
    ]);
    const allowedHostSuffixes = [
      ".s3.amazonaws.com",
      ".s3.ap-northeast-2.amazonaws.com",
      ".s3.ap-southeast-1.amazonaws.com",
      ".cloudfront.net",
    ];
    const hostAllowed =
      allowedExactHosts.has(normalizedHost) ||
      allowedHostSuffixes.some((s) => normalizedHost.endsWith(s));
    if (!hostAllowed) {
      return NextResponse.json({ error: "Disallowed hostname" }, { status: 400 });
    }
    const safeFetchUrl = new URL(`https://${normalizedHost}`);
    safeFetchUrl.pathname = parsedUrl.pathname;
    safeFetchUrl.search = parsedUrl.search;
    const response = await fetch(safeFetchUrl.toString(), { redirect: "error" }); // codeql[js/server-side-request-forgery]

    if (!response.ok) {
      return NextResponse.json(
        { error: `Failed to fetch image: ${response.status}` },
        { status: response.status }
      );
    }

    // Convert to base64
    const arrayBuffer = await response.arrayBuffer();
    const base64 = Buffer.from(arrayBuffer).toString("base64");

    // Get content type for proper handling
    const contentType = response.headers.get("content-type") || "image/png";

    return NextResponse.json({
      base64,
      contentType,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Image proxy error:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Failed to proxy image" },
      { status: 500 }
    );
  }
}
