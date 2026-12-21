import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface ModelsLabStyleConverterJobSubmitRequest {
  projectId: string;
  sessionId: string;
  panelId: string;
  fileName: string;
  imageBase64: string;
  mimeType: string;
  prompts: string;
  targetAspectRatio: "1:1" | "16:9" | "9:16" | "4:3" | "3:4";
  apiKey?: string;
  referenceImageUrls?: string[];
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: ModelsLabStyleConverterJobSubmitRequest = await request.json();

    if (!body.projectId || !body.sessionId || !body.panelId || !body.imageBase64) {
      return NextResponse.json(
        { error: "Missing required fields: projectId, sessionId, panelId, imageBase64" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/modelslab-style-converter-jobs/submit`, {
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
        session_id: body.sessionId,
        panel_id: body.panelId,
        file_name: body.fileName,
        image_base64: body.imageBase64,
        mime_type: body.mimeType,
        prompts: body.prompts,
        target_aspect_ratio: body.targetAspectRatio,
        api_key: body.apiKey ?? null,
        reference_image_urls: body.referenceImageUrls ?? [],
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
      console.error('[modelslab-style-converter/submit] Backend error:', response.status, data);
      return NextResponse.json(
        { error: data.detail || data.error || "Backend error" },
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
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error('[modelslab-style-converter/submit] Caught exception:', error);
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
