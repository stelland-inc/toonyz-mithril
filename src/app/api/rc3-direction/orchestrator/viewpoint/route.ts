import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Slice 3: where the camera stands in one shot, chosen by the owner (`stand`: a zone or a person of the shot's
 * staged scene; null clears it). The backend checks who may choose and that the stand is real; nothing is generated.
 */
interface Rc3ViewpointBody {
  projectId: string;
  runId: string;
  directionId: string;
  baseDigest: string;
  shotId: string;
  stand: string | null;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3ViewpointBody = await request.json();
    if (!body.projectId || !body.runId || !body.directionId || !body.baseDigest || !body.shotId) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, baseDigest and shotId are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-direction-jobs/viewpoint`, {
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
        base_digest: body.baseDigest,
        shot_id: body.shotId,
        stand: typeof body.stand === "string" && body.stand ? body.stand : null,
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
          { error: detail.message || detail.code || "Failed to set the viewpoint", code: detail.code },
          { status: response.status }
        );
      }
      return NextResponse.json({ error: detail || "Failed to set the viewpoint" }, { status: response.status });
    }

    return NextResponse.json({ viewpoints: data.viewpoints ?? {}, viewpointsDigest: data.viewpointsDigest ?? null });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error setting an RC3 viewpoint:", error);
    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }
    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
