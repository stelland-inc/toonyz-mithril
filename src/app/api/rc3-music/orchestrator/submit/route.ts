import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3MusicSubmitRequest {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  planId: string;
  // The timeline's current length in seconds; the backend rounds and clamps it.
  lengthSec: number;
  // The timeline's clips in order, sent only while the music follows the story.
  shots?: { shotId: string; sec: number }[];
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3MusicSubmitRequest = await request.json();
    if (typeof body.lengthSec !== "number" || !(body.lengthSec > 0)) {
      return NextResponse.json({ error: "lengthSec is required" }, { status: 400 });
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-music-jobs/submit`, {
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
        storyboard_id: body.storyboardId,
        plan_id: body.planId,
        length_sec: body.lengthSec,
        ...(Array.isArray(body.shots) ? { shots: body.shots.map((s) => ({ shot_id: s.shotId, sec: s.sec })) } : {}),
      }),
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
      return NextResponse.json(submitError(data.detail, "Failed to submit RC3 music job"), { status: response.status });
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to RC3 music orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
