import { NextRequest, NextResponse } from "next/server";
import * as Sentry from "@sentry/nextjs";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { resolveImageUrl } from "@/lib/s3/uploadDataUrl";
import { unreadableBackend } from "@/lib/api/backendReply";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

const MAX_REFERENCES = 8;

interface DirectionTestSubmitBody {
  startImageUrl?: string;
  referenceImageUrls?: string[];
  prompt?: string;
  duration?: number;
  aspectRatio?: "16:9" | "9:16";
}

/** Thin proxy: uploads data URLs under the caller's own prefix, then forwards to the backend. */
export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: DirectionTestSubmitBody = await request.json();
    const prefix = `mithril/direction-test/${session.userId}`;

    const startImageUrl = body.startImageUrl ? await resolveImageUrl(body.startImageUrl, prefix) : undefined;
    const references = Array.isArray(body.referenceImageUrls)
      ? body.referenceImageUrls.filter((u): u is string => typeof u === "string" && u.length > 0).slice(0, MAX_REFERENCES)
      : [];
    const referenceImageUrls = await Promise.all(references.map((u) => resolveImageUrl(u, prefix)));

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/direction-test/submit`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
      },
      body: JSON.stringify({
        start_image_url: startImageUrl,
        reference_image_urls: referenceImageUrls,
        prompt: body.prompt,
        duration: body.duration,
        aspect_ratio: body.aspectRatio,
      }),
    });

    const responseText = await response.text();
    let data: Record<string, unknown>;
    try {
      data = JSON.parse(responseText) as Record<string, unknown>;
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      // `detail` reaches the caller as sent (a 402 carries code, message and the balance figures).
      const detail = data.detail;
      const message =
        typeof detail === "string"
          ? detail
          : detail && typeof detail === "object" && typeof (detail as { message?: unknown }).message === "string"
            ? (detail as { message: string }).message
            : "Failed to submit";
      return NextResponse.json({ error: message, detail }, { status: response.status });
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
