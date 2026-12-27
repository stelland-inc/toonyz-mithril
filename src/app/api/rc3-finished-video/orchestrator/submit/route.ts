import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3FinishedVideoSubmitRequest {
  projectId: string;
  runId: string;
  directionId: string;
  s3VideoUrl: string;
}

/** POST: find the cuts of an uploaded finished video (#1186). */
export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3FinishedVideoSubmitRequest = await request.json();

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-finished-video-jobs/submit`, {
      method: "POST",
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
        s3_video_url: body.s3VideoUrl,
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
      return NextResponse.json(submitError(data.detail, "Failed to submit the finished video"), { status: response.status });
    }

    return NextResponse.json({ jobId: data.job_id, status: data.status, createdAt: data.created_at });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting a finished video:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
