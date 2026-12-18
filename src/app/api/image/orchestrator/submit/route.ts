import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30; // Job submission should be quick

interface OrchestratorImageSubmitRequest {
  projectId: string;
  frameId: string;
  sceneIndex: number;
  clipIndex: number;
  frameLabel: string;
  prompt: string;
  stylePrompt?: string;
  referenceUrls?: string[];
  referenceLabels?: string[];
  // Role of each reference, parallel to referenceUrls; absent for clients that predate roles (#967)
  referenceRoles?: string[];
  aspectRatio: "16:9" | "9:16" | "1:1";
  apiKey?: string;
  // Correlation ID for end-to-end tracing (optional)
  correlationId?: string;
}

export async function POST(request: NextRequest) {
  try {
    // Validate session
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: OrchestratorImageSubmitRequest = await request.json();

    // Forward to orchestrator backend
    const correlationId = body.correlationId ?? "";

    if (process.env.NODE_ENV === 'development') {
      console.log(JSON.stringify({
        type: 'proxy_submission',
        route: 'image/orchestrator/submit',
        correlationId,
        projectId: body.projectId,
      }));
    }

    // Backend contract: mithril-backend preserves X-Correlation-ID in worker logs and job metadata

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/image-jobs/submit`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-Correlation-ID": correlationId,
      },
      body: JSON.stringify({
        project_id: body.projectId,
        frame_id: body.frameId,
        scene_index: body.sceneIndex,
        clip_index: body.clipIndex,
        frame_label: body.frameLabel,
        prompt: body.prompt,
        style_prompt: body.stylePrompt,
        reference_urls: body.referenceUrls || [],
        reference_labels: body.referenceLabels || [],
        reference_roles: body.referenceRoles || [],
        aspect_ratio: body.aspectRatio,
        api_key: body.apiKey,
        // Correlation ID forwarded for end-to-end tracing
        correlation_id: correlationId,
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
      return NextResponse.json(
        { error: data.detail || "Failed to submit image job" },
        { status: response.status }
      );
    }

    // Transform response to camelCase
    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to image orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
