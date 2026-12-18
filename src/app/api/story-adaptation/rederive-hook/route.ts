import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import * as Sentry from "@sentry/nextjs";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/** #945: stateless proxy. Recomputes sceneTier + clip durations after a hookType edit; writes nothing. */
export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body = await request.json();
    if (!Array.isArray(body?.scenes)) {
      return NextResponse.json({ error: "scenes is required" }, { status: 400 });
    }

    const response = await fetch(
      buildInternalServiceUrl(ORCHESTRATOR_URL, "/api/v1/story-adaptation-jobs/rederive-hook"),
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
          ...correlationHeaders(),
        },
        body: JSON.stringify(body),
      }
    );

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
        { error: data.detail || "Failed to re-derive hook values" },
        { status: response.status }
      );
    }

    return NextResponse.json(data);
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error re-deriving hook values:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
