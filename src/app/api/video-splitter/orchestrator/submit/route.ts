import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { assertSafePathSegment } from "@/utils/urlSafety";
import { s3Client } from "@/utils/s3";
import { PutObjectCommand } from "@aws-sdk/client-s3";
import { randomUUID } from "crypto";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";
const VIDEOS_BUCKET = process.env.VIDEOS_BUCKET_NAME || "toonyzvideosbucket";
const VIDEOS_CDN = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT || "";

export const maxDuration = 60; // Large file upload

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    if (!VIDEOS_CDN) {
      return NextResponse.json(
        { error: "Video CDN hostname is not configured" },
        { status: 500 }
      );
    }

    const formData = await request.formData();
    const projectId = formData.get("projectId");
    const audioMode = formData.get("audioMode");
    const aspectRatio = formData.get("aspectRatio");
    const clip = formData.get("clip");
    const stylePrompt = formData.get("stylePrompt");

    if (typeof projectId !== "string" || !projectId) {
      return NextResponse.json({ error: "projectId is required" }, { status: 400 });
    }
    const safeProjectId = assertSafePathSegment(projectId);
    if (audioMode !== "original" && audioMode !== "seedance") {
      return NextResponse.json({ error: "audioMode must be 'original' or 'seedance'" }, { status: 400 });
    }
    if (aspectRatio !== "16:9" && aspectRatio !== "9:16") {
      return NextResponse.json({ error: "aspectRatio must be '16:9' or '9:16'" }, { status: 400 });
    }
    if (!(clip instanceof File) || clip.size === 0) {
      return NextResponse.json({ error: "clip file is required" }, { status: 400 });
    }

    // Upload the clip directly to S3 (avoids Vercel's JSON body size limit)
    const buffer = Buffer.from(await clip.arrayBuffer());
    const s3Key = `projects/${safeProjectId}/source_clips/${randomUUID()}.mp4`;

    await s3Client.send(
      new PutObjectCommand({
        Bucket: VIDEOS_BUCKET,
        Key: s3Key,
        Body: buffer,
        ContentType: clip.type || "video/mp4",
      })
    );

    const s3VideoUrl = `https://${VIDEOS_CDN}/${s3Key}`;

    // Forward to orchestrator backend
    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/video-splitter-jobs/submit`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
        },
        body: JSON.stringify({
          project_id: safeProjectId,
          s3_video_url: s3VideoUrl,
          audio_mode: audioMode,
          aspect_ratio: aspectRatio,
          ...(typeof stylePrompt === "string" && stylePrompt.trim() ? { style_prompt: stylePrompt.trim() } : {}),
        }),
      }
    );

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch {
      return NextResponse.json(
        { error: `Backend returned invalid JSON: ${responseText.substring(0, 200)}` },
        { status: 502 }
      );
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || "Failed to submit job" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
      s3VideoUrl,
    });
  } catch (error) {
    console.error("Error submitting to video-splitter orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
