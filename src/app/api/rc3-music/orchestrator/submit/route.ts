import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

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
}

export async function POST(request: NextRequest) {
  try {
    // #1044 R1: with the flag off there is no music endpoint at all.
    if (process.env.NEXT_PUBLIC_RC3_MUSIC_ENABLED !== "true") {
      return NextResponse.json({ error: "Not found" }, { status: 404 });
    }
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
      }),
    });

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        { error: `Backend returned invalid JSON: ${responseText.substring(0, 200)}` },
        { status: 502 }
      );
    }

    if (!response.ok) {
      // A 422 detail is a list of validation errors; show a string either way.
      const detail = typeof data.detail === "string" ? data.detail : null;
      return NextResponse.json(
        { error: detail || "Failed to submit RC3 music job" },
        { status: response.status }
      );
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
