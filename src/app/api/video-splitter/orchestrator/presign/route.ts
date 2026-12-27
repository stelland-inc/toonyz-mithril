import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { canWriteProject } from "@/lib/projectAccess";
import { assertSafePathSegment } from "@/utils/urlSafety";
import { s3Client } from "@/utils/s3";
import { PutObjectCommand } from "@aws-sdk/client-s3";
import { getSignedUrl } from "@aws-sdk/s3-request-presigner";
import { randomUUID } from "crypto";

import * as Sentry from "@sentry/nextjs";
export const dynamic = "force-dynamic";

const VIDEOS_BUCKET = process.env.VIDEOS_BUCKET_NAME || "toonyzvideosbucket";
const VIDEOS_CDN = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT || "";

/**
 * POST /api/video-splitter/orchestrator/presign
 * Generate a presigned S3 PUT URL so the browser can upload the source clip
 * directly to S3, bypassing the serverless request-body size limit (413).
 *
 * Request:  { projectId: string; contentType?: string }
 * Response: { presignedUrl: string; s3VideoUrl: string }
 *
 * Only for the project's owner or an admin.
 */
export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    if (!VIDEOS_CDN) {
      return NextResponse.json(
        { error: "Video CDN hostname is not configured" },
        { status: 500 }
      );
    }

    const { projectId, contentType } = await request.json();
    if (typeof projectId !== "string" || !projectId) {
      return NextResponse.json({ error: "projectId is required" }, { status: 400 });
    }
    const safeProjectId = assertSafePathSegment(projectId);
    if (!(await canWriteProject(session, safeProjectId))) {
      return NextResponse.json({ error: "You do not have access to this project" }, { status: 403 });
    }

    const s3Key = `projects/${safeProjectId}/source_clips/${randomUUID()}.mp4`;
    const command = new PutObjectCommand({
      Bucket: VIDEOS_BUCKET,
      Key: s3Key,
      ContentType: typeof contentType === "string" && contentType ? contentType : "video/mp4",
    });

    const presignedUrl = await getSignedUrl(s3Client, command, { expiresIn: 300 });
    const s3VideoUrl = `https://${VIDEOS_CDN}/${s3Key}`;

    return NextResponse.json({ presignedUrl, s3VideoUrl });
  } catch (error) {
    Sentry.captureException(error);
    console.error("[video-splitter presign] Error:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Failed to generate presigned URL" },
      { status: 500 }
    );
  }
}
