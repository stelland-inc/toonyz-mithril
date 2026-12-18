import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Apply a manual edit to the frozen Series Video Guide (spec A.4).
 *
 * Bumps `version` on the backend exactly like a regeneration — a hand edit
 * changes what every later episode inherits, so it cannot be the one mutation
 * that leaves prior episodes looking current.
 */
interface SeriesVideoGuideUpdateRequest {
  seriesId: string;
  seriesTitle?: string;
  genre?: string;
  directingPhilosophy?: string;
  worldTone?: string;
  recurringVisualMotifs?: string[];
  characterDirectingNotes?: Record<string, string>;
  prohibitions?: string[];
}

export async function PATCH(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: SeriesVideoGuideUpdateRequest = await request.json();

    if (!body.seriesId) {
      return NextResponse.json({ error: "seriesId is required" }, { status: 400 });
    }

    const { seriesId, ...edits } = body;
    const endpoint = `${ORCHESTRATOR_URL}/api/v1/series-video-guide/update`;

    const response = await fetch(endpoint, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({ series_id: seriesId, ...edits }),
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
        { error: data.detail || "Failed to update series video guide" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      guide: data.guide,
      previousVersion: data.previous_version ?? null,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error updating series video guide:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
