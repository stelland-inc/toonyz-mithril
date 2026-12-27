import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3FinishedVideoCutsRequest {
  projectId: string;
  runId: string;
  directionId: string;
  // Of the video being edited; the backend answers 409 when it was replaced meanwhile.
  jobId: string;
  cuts: number[];
  guessedCuts?: number[];
  // Chosen frames by shot id; left out keeps the saved ones.
  picks?: Record<string, number>;
}

/** PUT: save the cuts (and chosen frames) a person fixed (#1186). */
export async function PUT(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3FinishedVideoCutsRequest = await request.json();

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-finished-video-jobs/cuts`, {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        project_id: body.projectId,
        run_id: body.runId,
        direction_id: body.directionId,
        job_id: body.jobId,
        cuts: body.cuts,
        guessed_cuts: body.guessedCuts,
        picks: body.picks,
      }),
    });

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(unreadableBackend(responseText), { status: 502 });
    }

    if (!response.ok) {
      return NextResponse.json(submitError(data.detail, "Failed to save the cuts"), { status: response.status });
    }

    // The saved values reach the page through its Firestore listener on the direction.
    return NextResponse.json({ success: true });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error saving finished video cuts:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
