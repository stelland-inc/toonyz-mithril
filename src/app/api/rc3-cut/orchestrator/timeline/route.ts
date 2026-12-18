import { NextRequest, NextResponse } from "next/server";
import { buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface SaveTimelineRequest {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  planId: string;
  timelineEdit?: unknown;
  /** Handoff open item: burn captions into the export (kept on the plan). */
  captionsEnabled?: unknown;
}

/**
 * Handoff P1 (persistence): the PD's Step 7 timeline, saved by the backend. The Firestore rules let a page change only
 * a few named fields of a video plan, and `timelineEdit` is not one of them, so a page write was refused. Free: nothing
 * is drawn, rendered or spoken.
 */
export async function PUT(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: SaveTimelineRequest = await request.json();
    const ids = [body.projectId, body.runId, body.directionId, body.storyboardId, body.planId];
    const hasEdit = Boolean(body.timelineEdit) && typeof body.timelineEdit === "object";
    const hasCaptions = typeof body.captionsEnabled === "boolean";
    if (ids.some((id) => typeof id !== "string" || !id) || (!hasEdit && !hasCaptions) || (body.timelineEdit !== undefined && !hasEdit)) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, storyboardId, planId and timelineEdit or captionsEnabled are required" },
        { status: 400 }
      );
    }

    const response = await fetch(buildInternalServiceUrl(ORCHESTRATOR_URL, "/api/v1/rc3-cut-jobs/timeline"), {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        project_id: body.projectId,
        run_id: body.runId,
        direction_id: body.directionId,
        storyboard_id: body.storyboardId,
        plan_id: body.planId,
        ...(hasEdit ? { timeline_edit: body.timelineEdit } : {}),
        ...(hasCaptions ? { captions_enabled: body.captionsEnabled } : {}),
      }),
    });

    const responseText = await response.text();
    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json({ error: "The timeline could not be saved." }, { status: 502 });
    }

    if (!response.ok) {
      return NextResponse.json(submitError(data.detail, "The timeline could not be saved."), { status: response.status });
    }
    return NextResponse.json({ saved: Boolean(data.saved) });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error saving the RC3 timeline:", error);
    return NextResponse.json({ error: "The timeline could not be saved." }, { status: 500 });
  }
}
