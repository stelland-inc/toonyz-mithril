import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Fact authority, Slice 5: the owner accepts, with a reason, a keyframe whose fact check failed (or could not run), as
 * it is; the video may then start from that very picture. No model call, no cost. The backend checks the access and
 * that the picture is still the shot's current one (`imageKey`, the optimistic lock).
 */
interface Rc3FrameAcceptFactsBody {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  shotId: string;
  /** The frame's `imageKey` as the page saw it. */
  imageKey: string;
  reason: string;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3FrameAcceptFactsBody = await request.json();
    if (
      !body.projectId ||
      !body.runId ||
      !body.directionId ||
      !body.storyboardId ||
      !body.shotId ||
      !body.imageKey ||
      !body.reason?.trim()
    ) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, storyboardId, shotId, imageKey and reason are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-frame-jobs/accept-facts`, {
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
        shot_id: body.shotId,
        image_key: body.imageKey,
        reason: body.reason.trim(),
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
      // The backend's detail is `{code, message}`: the code lets the card say it in the reader's language.
      const detail = data.detail;
      if (detail && typeof detail === "object") {
        return NextResponse.json(
          { error: detail.message || detail.code || "Failed to accept the picture", code: detail.code },
          { status: response.status }
        );
      }
      return NextResponse.json({ error: detail || "Failed to accept the picture" }, { status: response.status });
    }

    return NextResponse.json({ ownerAccepted: data.ownerAccepted ?? null });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error accepting an RC3 first frame against its fact checks:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
