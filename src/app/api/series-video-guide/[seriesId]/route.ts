import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Read the frozen Series Video Guide for a series (#702/#703, spec §3.5).
 *
 * A series with no guide is the DEFAULT state while SERIES_VIDEO_GUIDE_ENABLED is
 * OFF, so the backend answers 200 with a null guide and this passes that through.
 * The Video Script view omits the section entirely on null — it is not an error.
 */
export async function GET(
  request: NextRequest,
  { params }: { params: { seriesId: string } }
) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const seriesId = params.seriesId;
    if (!seriesId) {
      return NextResponse.json({ error: "seriesId is required" }, { status: 400 });
    }

    const endpoint = `${ORCHESTRATOR_URL}/api/v1/series-video-guide/${encodeURIComponent(seriesId)}`;

    const response = await fetch(endpoint, {
      method: "GET",
      headers: {
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      cache: "no-store",
    });

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || "Failed to load series video guide" },
        { status: response.status }
      );
    }

    // The guide body is already camelCase (it is the frozen Firestore shape).
    return NextResponse.json({ guide: data.guide ?? null });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error loading series video guide:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
