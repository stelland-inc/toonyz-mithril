import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Continue an RC3 direction, storyboard or video plan the model marked "review", with the PD's
 * reason (batch 1, intent rc3-review-is-a-dead-end). Who continued comes from the session, never
 * from the body.
 */
interface Rc3ReviewContinueBody {
  kind: "direction" | "storyboard" | "video";
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId?: string;
  planId?: string;
  reason: string;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3ReviewContinueBody = await request.json();
    if (!body.kind || !body.projectId || !body.runId || !body.directionId || !body.reason) {
      return NextResponse.json(
        { error: "kind, projectId, runId, directionId and reason are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-review/continue`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        // Audit P0.3 (UX-07): the backend lets only the owner or an admin decide.
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        kind: body.kind,
        project_id: body.projectId,
        run_id: body.runId,
        direction_id: body.directionId,
        storyboard_id: body.storyboardId,
        plan_id: body.planId,
        reason: body.reason,
        editor_name: session.displayName || session.email || session.userId,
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
      const detail = data.detail;
      if (detail && typeof detail === "object") {
        return NextResponse.json(
          { error: detail.message || detail.code || "Failed to continue", code: detail.code },
          { status: response.status }
        );
      }
      return NextResponse.json({ error: detail || "Failed to continue" }, { status: response.status });
    }

    return NextResponse.json({
      kind: data.kind,
      status: data.status,
      queuedFrames: data.queued_frames ?? [],
      failedFrames: data.failed_frames ?? [],
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error continuing an RC3 review:", error);
    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }
    return NextResponse.json({ error: "Failed to continue" }, { status: 500 });
  }
}
