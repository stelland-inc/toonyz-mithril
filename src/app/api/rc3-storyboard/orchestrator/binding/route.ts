import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * R0.3 of the room audit (owner decisions D3, D4): repair one storyboard frame's background, explicitly.
 * `useSceneBackground` puts the scene's own background on the frame; `markNoBackground` records that the
 * shot has no background on purpose (a reason is required). As with the edit proxy, the editor comes from
 * the session, never from the client.
 */
interface Rc3StoryboardBindingBody {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  baseDigest: string;
  shotId: string;
  action: "use_scene_background" | "mark_no_background";
  reason?: string;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3StoryboardBindingBody = await request.json();
    if (
      !body.projectId || !body.runId || !body.directionId || !body.storyboardId || !body.baseDigest ||
      !body.shotId || (body.action !== "use_scene_background" && body.action !== "mark_no_background")
    ) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, storyboardId, baseDigest, shotId and action are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-storyboard-jobs/binding`, {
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
        base_digest: body.baseDigest,
        shot_id: body.shotId,
        action: body.action,
        reason: body.reason,
        editor: { id: session.userId, name: session.displayName || session.email || session.userId },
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
          {
            error: detail.message || detail.code || "Failed to repair the frame's background",
            code: detail.code,
            errors: Array.isArray(detail.errors) ? detail.errors : [],
          },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: detail || "Failed to repair the frame's background" },
        { status: response.status }
      );
    }

    return NextResponse.json({ storyboardDigest: data.storyboard_digest, editsAppended: data.edits_appended });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error repairing an RC3 frame's background:", error);
    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }
    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
