import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 15;

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body = await request.json();

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/video-inpaint-jobs/signed-upload-url`,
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
          file_name: body.fileName,
          content_type: body.contentType,
          file_type: body.fileType, // "video" | "mask"
        }),
      }
    );

    const data = await response.json();
    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || "Failed to get signed URL" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      signedUrl: data.signed_url,
      gcsUri: data.gcs_uri,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error getting signed URL:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
