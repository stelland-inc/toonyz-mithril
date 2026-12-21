import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface PanelColorizerJobSubmitRequest {
  projectId: string;
  sessionId: string;
  panelId: string;
  fileName: string;
  imageBase64?: string;
  imageUrl?: string;
  mimeType: string;
  referenceImages: Array<{ base64?: string; mimeType: string; url?: string }>;
  globalPrompt: string;
  targetAspectRatio: "original" | "1:1" | "16:9" | "9:16" | "4:3" | "3:4";
  apiKey?: string;
  provider?: "gemini" | "gemini_flash" | "grok" | "z_image_turbo" | "flux2_dev" | "flux_klein";
  timeOfDay?: string;
  mode?: "colorize" | "remix" | "inpaint" | "cleanup";
  inpaintMaskBase64?: string;
  inpaintPrompt?: string;
  inpaintStrength?: number;
  inpaintWidth?: number;
  inpaintHeight?: number;
  inpaintSourceUrl?: string;
  cascadeImageBase64?: string;
  cascadeImageUrl?: string;
  userCharacters?: {
    name: string;
    description?: string;
    referenceBase64?: string;
    referenceMimeType?: string;
    referenceUrl?: string;
    colors: { role: string; hex: string }[];
  }[];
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

    const body: PanelColorizerJobSubmitRequest = await request.json();

    // Validate required fields
    if (!body.projectId || !body.sessionId || !body.panelId) {
      return NextResponse.json(
        { error: "Missing required fields: projectId, sessionId, panelId" },
        { status: 400 }
      );
    }
    if (body.mode === "inpaint" && (!body.inpaintSourceUrl || !body.inpaintMaskBase64 || !body.inpaintPrompt)) {
      return NextResponse.json(
        { error: "Missing inpaint fields: inpaintSourceUrl, inpaintMaskBase64, inpaintPrompt" },
        { status: 400 }
      );
    }
    if (body.mode !== "inpaint" && !body.imageBase64 && !body.imageUrl) {
      return NextResponse.json(
        { error: "Missing required field: imageBase64 or imageUrl" },
        { status: 400 }
      );
    }

    // Convert reference images to snake_case (base64 or S3 url)
    const referenceImages = (body.referenceImages || []).map((ref) => ({
      base64: ref.base64 ?? "",
      mime_type: ref.mimeType,
      url: ref.url,
    }));

    // Forward to orchestrator backend
    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/panel-colorizer-jobs/submit`, {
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
        image_url: body.imageUrl ?? null,
        mime_type: body.mimeType,
        reference_images: referenceImages,
        global_prompt: body.globalPrompt || "",
        target_aspect_ratio: body.targetAspectRatio,
        api_key: body.apiKey,
        provider: body.provider ?? "flux_klein",
        time_of_day: body.timeOfDay ?? null,
        colorizer_mode: body.mode ?? "colorize",
        inpaint_mask_base64: body.inpaintMaskBase64,
        inpaint_prompt: body.inpaintPrompt,
        inpaint_strength: body.inpaintStrength,
        inpaint_width: body.inpaintWidth,
        inpaint_height: body.inpaintHeight,
        inpaint_source_url: body.inpaintSourceUrl,
        cascade_image_base64: body.cascadeImageBase64 ?? '',
        cascade_image_url: body.cascadeImageUrl ?? null,
        user_characters: (body.userCharacters ?? []).map((c) => ({
          name: c.name,
          description: c.description ?? '',
          reference_base64: c.referenceBase64 ?? null,
          reference_mime_type: c.referenceMimeType ?? 'image/jpeg',
          reference_url: c.referenceUrl ?? null,
          colors: c.colors,
        })),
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
        { error: data.detail || "Failed to submit panel colorizer job" },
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
    console.error("Error submitting to panel colorizer orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
