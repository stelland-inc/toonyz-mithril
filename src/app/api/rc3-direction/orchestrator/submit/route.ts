import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { autoField, submitError } from "../../../rc3-script/orchestrator/autoStart";
import { step3OverrideField } from "../step3Override";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3DirectionSubmitRequest {
  projectId: string;
  // The run whose script the PD approved; the backend re-checks the approval.
  runId: string;
  // Set when the page starts this right after the script approval (#1023).
  auto?: { trigger: string };
  // E-04b (S3-110): a manual start past the character approval check, with a written reason.
  step3Override?: { reason: string; ids: string[] };
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3DirectionSubmitRequest = await request.json();

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-direction-jobs/submit`, {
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
        auto: autoField(body.auto),
        step3_override: step3OverrideField(body.step3Override),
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
      return NextResponse.json(submitError(data.detail, "Failed to submit RC3 direction job"), { status: response.status });
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
      // E-04b: present only when the approval check ran and found characters not approved yet.
      ...(data.step3_gate && typeof data.step3_gate === "object" ? { step3Gate: data.step3_gate } : {}),
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to RC3 direction orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
