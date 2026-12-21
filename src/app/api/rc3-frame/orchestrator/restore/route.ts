import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Swap an earlier first frame back in for the current one (#1019). Synchronous: the backend
 * does it in one Firestore transaction, and the card updates from its frame subscription.
 */
interface Rc3FrameRestoreBody {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  shotId: string;
  /** The history entry to bring back. */
  imageKey: string;
  /** The frame's `imageKey` as the page saw it (the optimistic lock). */
  baseImageKey: string;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3FrameRestoreBody = await request.json();
    if (
      !body.projectId ||
      !body.runId ||
      !body.directionId ||
      !body.storyboardId ||
      !body.shotId ||
      !body.imageKey ||
      !body.baseImageKey
    ) {
      return NextResponse.json(
        {
          error:
            "projectId, runId, directionId, storyboardId, shotId, imageKey and baseImageKey are required",
        },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-frame-jobs/restore`, {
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
        base_image_key: body.baseImageKey,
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
      // The backend's detail is `{code, message}`; keep the code so the card can show a
      // localized message for it.
      const detail = data.detail;
      if (detail && typeof detail === "object") {
        return NextResponse.json(
          {
            error: detail.message || detail.code || "Failed to restore the RC3 first frame",
            code: detail.code,
          },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: detail || "Failed to restore the RC3 first frame" },
        { status: response.status }
      );
    }

    return NextResponse.json({ imageKey: data.image_key });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error restoring RC3 first frame:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
