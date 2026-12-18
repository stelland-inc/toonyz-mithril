import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

type BBox = { x: number; y: number; w: number; h: number };

function isBBox(value: unknown): value is BBox {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  return ["x", "y", "w", "h"].every((key) => typeof candidate[key] === "number");
}

function getReservedRegions(body: Record<string, unknown>): BBox[] {
  if (Array.isArray(body.reservedRegions)) {
    return body.reservedRegions.filter(isBBox);
  }

  if (!Array.isArray(body.bubbles)) {
    return [];
  }

  return body.bubbles
    .map((bubble) => {
      if (!bubble || typeof bubble !== "object") return null;
      const record = bubble as Record<string, unknown>;
      const bboxOnPanel = record.bboxOnPanel ?? record.bbox_on_panel;
      return isBBox(bboxOnPanel) ? bboxOnPanel : null;
    })
    .filter((bbox): bbox is BBox => bbox !== null);
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body = await request.json();
    const reservedRegions = getReservedRegions(body);

    if (!body.projectId || body.panelIndex === undefined || !body.sourceImageRef) {
      return NextResponse.json(
        { error: "Missing required fields: projectId, panelIndex, sourceImageRef" },
        { status: 400 }
      );
    }

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/webtoon-reframe-jobs/submit`,
      {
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
          panel_index: body.panelIndex,
          page_index: body.pageIndex,
          panel_image_ref: body.sourceImageRef,
          target_width: body.targetWidth,
          target_aspect_ratio: body.targetAspectRatio,
          style_prompt: body.stylePrompt,
          reserved_regions: reservedRegions,
          api_key: body.apiKey,
          is_nsfw: body.isNsfw ?? false,
        }),
      }
    );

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
        { error: data.detail || "Failed to submit webtoon reframe job" },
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
    console.error("Error submitting webtoon reframe job:", error);
    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }
    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
