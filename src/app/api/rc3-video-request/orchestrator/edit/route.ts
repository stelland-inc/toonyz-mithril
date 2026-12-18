import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * The client never sends `editor`: the backend records who edited, so it comes from the
 * session (#998, as #995 / #996 / #997). Any `editor` in the body is dropped.
 */
interface Rc3PromptEditBody {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  planId: string;
  baseRevision: number;
  shotId?: string;
  prompt?: string;
  /** The PD's Korean original of the prompt, kept as a reading copy (#1010 D6). */
  sourceKo?: string;
  reason?: string;
  /** `keep`: keep this shot's prompt as it is and clear its "frame text changed" note (#1026). */
  reset?: "shot" | "all" | "keep";
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3PromptEditBody = await request.json();
    if (
      !body.projectId ||
      !body.runId ||
      !body.directionId ||
      !body.storyboardId ||
      !body.planId ||
      typeof body.baseRevision !== "number"
    ) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, storyboardId, planId and baseRevision are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-video-request-jobs/edit`, {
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
        base_revision: body.baseRevision,
        shot_id: body.shotId,
        prompt: body.prompt,
        source_ko: body.sourceKo,
        reason: body.reason,
        reset: body.reset,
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
      // The backend's detail is `{code, message, errors}`; keep the code and the check error
      // codes so the editor can show them on the shot.
      const detail = data.detail;
      if (detail && typeof detail === "object") {
        return NextResponse.json(
          {
            error: detail.message || detail.code || "Failed to edit RC3 video prompt",
            code: detail.code,
            errors: Array.isArray(detail.errors) ? detail.errors : [],
          },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: detail || "Failed to edit RC3 video prompt" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      promptRevision: data.prompt_revision,
      editsAppended: data.edits_appended,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error editing RC3 video prompt:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
