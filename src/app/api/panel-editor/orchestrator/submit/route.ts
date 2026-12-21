import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface PanelJobSubmitRequest {
  projectId: string; // Project ID for S3 storage path
  sessionId: string; // Unique session identifier for real-time tracking
  panelId: string;
  fileName: string;
  imageBase64?: string; // Base64 encoded source image (empty for inpaint mode)
  mimeType: string;
  targetAspectRatio: "1:1" | "16:9" | "9:16" | "4:3" | "3:4";
  refinementMode: "default" | "zoom" | "expand" | "inpaint" | "background";
  apiKey?: string;
  provider?: "gemini" | "gemini_flash" | "grok" | "z_image_turbo" | "flux2_dev";
  // Inpaint fields
  inpaintPrompt?: string;
  inpaintMaskBase64?: string;
  inpaintSourceUrl?: string;
  inpaintStrength?: number;
  inpaintWidth?: number;
  inpaintHeight?: number;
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

    const body: PanelJobSubmitRequest = await request.json();

    // Validate required fields
    if (!body.projectId || !body.sessionId || !body.panelId) {
      return NextResponse.json(
        { error: "Missing required fields: projectId, sessionId, panelId" },
        { status: 400 }
      );
    }
    if (body.refinementMode === "inpaint") {
      console.log('[panel-jobs/submit] inpaint request — panelId:', body.panelId);
      console.log('[panel-jobs/submit] inpaint — inpaintSourceUrl:', body.inpaintSourceUrl);
      console.log('[panel-jobs/submit] inpaint — inpaintMaskBase64 length:', body.inpaintMaskBase64?.length, '| dimensions:', body.inpaintWidth, 'x', body.inpaintHeight);
      console.log('[panel-jobs/submit] inpaint — prompt:', body.inpaintPrompt, '| strength:', body.inpaintStrength);
    }
    if (body.refinementMode === "inpaint" && (!body.inpaintSourceUrl || !body.inpaintMaskBase64 || !body.inpaintPrompt)) {
      return NextResponse.json(
        { error: "Missing inpaint fields: inpaintSourceUrl, inpaintMaskBase64, inpaintPrompt" },
        { status: 400 }
      );
    }
    if (body.refinementMode !== "inpaint" && !body.imageBase64) {
      return NextResponse.json(
        { error: "Missing required field: imageBase64" },
        { status: 400 }
      );
    }

    // Forward to orchestrator backend

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/panel-jobs/submit`, {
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
        image_base64: body.imageBase64 ?? "",
        mime_type: body.mimeType,
        target_aspect_ratio: body.targetAspectRatio,
        refinement_mode: body.refinementMode,
        api_key: body.apiKey,
        provider: body.provider ?? "gemini",
        inpaint_prompt: body.inpaintPrompt,
        inpaint_mask_base64: body.inpaintMaskBase64,
        inpaint_source_url: body.inpaintSourceUrl,
        inpaint_strength: body.inpaintStrength,
        inpaint_width: body.inpaintWidth,
        inpaint_height: body.inpaintHeight,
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
        { error: data.detail || "Failed to submit panel job" },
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
    console.error("Error submitting to panel orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
