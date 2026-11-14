import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3ClipSubmitRequest {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  // The ready plan; the backend re-checks the plan and the storyboard approval.
  planId: string;
  shotId: string;
  // Generate (queue the rest of the plan and chain) vs Redo (this shot only).
  chain?: boolean;
  // Audio V5: re-voice the finished clip's line onto its stored raw render (no Seedance).
  revoice?: boolean;
  revoiceReason?: string;
  // Audit P0.1: the PD's explicit choice to render without voice.
  audioMode?: "voiced" | "silent_draft";
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3ClipSubmitRequest = await request.json();

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-clip-jobs/submit`, {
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
        shot_id: body.shotId,
        chain: Boolean(body.chain),
        // Audio V5: only a re-voice carries these, so every other submit is unchanged.
        ...(body.revoice ? { revoice: true, revoice_reason: body.revoiceReason } : {}),
        ...(body.audioMode ? { audio_mode: body.audioMode } : {}),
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
      // A refusal is a string, or {code, message, ...} (audit P0.1); the page gets both.
      const detail = data.detail;
      const typed = detail && typeof detail === "object" ? detail : null;
      return NextResponse.json(
        {
          error: (typed ? typed.message : detail) || "Failed to submit RC3 clip job",
          ...(typed?.code ? { code: typed.code } : {}),
        },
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
    console.error("Error submitting to RC3 clip orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
