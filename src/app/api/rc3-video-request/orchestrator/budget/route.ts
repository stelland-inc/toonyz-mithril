import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface SavePlanBudgetRequest {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  planId: string;
  budgetUsd: number;
}

const FAILED = "The cost limit could not be saved.";

/** Step 6: change the cost limit of a plan that exists. Free: nothing is made, and every clip still asks first. */
export async function PUT(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: SavePlanBudgetRequest = await request.json();
    const ids = [body.projectId, body.runId, body.directionId, body.storyboardId, body.planId];
    const budget = body.budgetUsd;
    if (ids.some((id) => typeof id !== "string" || !id) || typeof budget !== "number" || !Number.isFinite(budget) || budget <= 0) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, storyboardId, planId and a budgetUsd above 0 are required" },
        { status: 400 }
      );
    }

    const response = await fetch(buildInternalServiceUrl(ORCHESTRATOR_URL, "/api/v1/rc3-video-request-jobs/budget"), {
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
        budget_usd: budget,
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
      return NextResponse.json(submitError(data.detail, FAILED), { status: response.status });
    }
    return NextResponse.json({ saved: Boolean(data.saved) });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error saving the RC3 plan budget:", error);
    return NextResponse.json({ error: FAILED }, { status: 500 });
  }
}
