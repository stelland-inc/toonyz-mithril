import { NextRequest, NextResponse } from "next/server";
import { s3Client } from "@/utils/s3";
import { PutObjectCommand, DeleteObjectsCommand } from "@aws-sdk/client-s3";
import { assertAllowedUrl } from "@/utils/urlSafety";
import * as Sentry from "@sentry/nextjs";
import {
  UploadVideoRequest,
  UploadVideoResponse,
  DeleteVideoRequest,
  DeleteVideoResponse,
  getVideoKey,
} from "@/components/Mithril/services/s3/types";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { canWriteProject } from "@/lib/projectAccess";

export const dynamic = 'force-dynamic';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME || "toonyzvideosbucket";
const VIDEOS_S3 = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT;

/** A clip ID inside the key `mithril/{project}/videos/{clip}.mp4`: no slash, no dot, nothing to escape. */
const CLIP_ID = /^[A-Za-z0-9_-]{1,128}$/;

/** The largest video this route copies (it holds the whole file in memory). */
const MAX_VIDEO_BYTES = 512 * 1024 * 1024;

/**
 * POST /api/mithril/s3/video
 * Download video from URL and upload to S3 with project-based key structure
 *
 * R-1 (security), before the download or any S3 call: signed in (401), a clip ID that stays inside the project's
 * videos folder (400), and allowed to write the project, as its owner or an admin (403).
 */
export async function POST(request: NextRequest): Promise<NextResponse<UploadVideoResponse>> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ success: false, s3Key: "", url: "", error: "Authentication required" }, { status: 401 });
    }

    const body: UploadVideoRequest = await request.json();
    const { projectId, clipId, videoUrl } = body;

    if (!projectId || !clipId || !videoUrl) {
      return NextResponse.json(
        { success: false, s3Key: "", url: "", error: "Missing required fields: projectId, clipId, videoUrl" },
        { status: 400 }
      );
    }
    if (typeof clipId !== "string" || !CLIP_ID.test(clipId)) {
      return NextResponse.json({ success: false, s3Key: "", url: "", error: "Invalid clipId" }, { status: 400 });
    }
    if (!(await canWriteProject(session, projectId))) {
      return NextResponse.json(
        { success: false, s3Key: "", url: "", error: "You do not have access to this project" },
        { status: 403 }
      );
    }

    if (!VIDEOS_S3) {
      return NextResponse.json(
        { success: false, s3Key: "", url: "", error: "Video CDN hostname is not configured" },
        { status: 500 }
      );
    }

    const configuredVideoHost = (() => {
      const trimmed = VIDEOS_S3.trim();
      try {
        return new URL(trimmed).hostname.toLowerCase();
      } catch {
        return trimmed.replace(/^https?:\/\//i, "").split("/")[0].toLowerCase();
      }
    })();

    // Awaited (R-1): the check resolves the host and is asynchronous; unawaited, it never ran and the download failed.
    let safeVideoUrl: URL;
    try {
      safeVideoUrl = await assertAllowedUrl(videoUrl, {
        allowedHostSuffixes: [],
        allowedHostnames: new Set([configuredVideoHost]),
      });
    } catch {
      return NextResponse.json({ success: false, s3Key: "", url: "", error: "Video URL is not allowed" }, { status: 400 });
    }

    // Download video from URL: the checked host only (no redirect elsewhere), and not more than MAX_VIDEO_BYTES.
    const response = await fetch(safeVideoUrl.toString(), { redirect: "error" });
    if (!response.ok) {
      return NextResponse.json(
        { success: false, s3Key: "", url: "", error: `Failed to download video: ${response.statusText}` },
        { status: 500 }
      );
    }
    const declaredLength = Number(response.headers?.get("content-length") ?? 0);
    if (declaredLength > MAX_VIDEO_BYTES) {
      return NextResponse.json({ success: false, s3Key: "", url: "", error: "Video is too large" }, { status: 413 });
    }

    const videoBlob = await response.arrayBuffer();
    if (videoBlob.byteLength > MAX_VIDEO_BYTES) {
      return NextResponse.json({ success: false, s3Key: "", url: "", error: "Video is too large" }, { status: 413 });
    }
    const videoBuffer = Buffer.from(videoBlob);

    const s3Key = getVideoKey(projectId, clipId);

    // Upload to S3
    await s3Client.send(
      new PutObjectCommand({
        Bucket: VIDEOS_BUCKET_NAME,
        Key: s3Key,
        Body: videoBuffer,
        ContentType: "video/mp4",
      })
    );

    const url = `https://${VIDEOS_S3}/${s3Key}`;

    return NextResponse.json({
      success: true,
      s3Key,
      url,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error uploading video to S3:", error);
    return NextResponse.json(
      { success: false, s3Key: "", url: "", error: "Failed to upload video to S3" },
      { status: 500 }
    );
  }
}

/**
 * DELETE /api/mithril/s3/video
 * Delete video from S3
 *
 * R-1 (security), before any S3 call: signed in (401), a clip ID that stays inside the project's videos folder (400),
 * and allowed to write the project, as its owner or an admin (403).
 */
export async function DELETE(request: NextRequest): Promise<NextResponse<DeleteVideoResponse>> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ success: false, deletedKey: "", error: "Authentication required" }, { status: 401 });
    }

    const body: DeleteVideoRequest = await request.json();
    const { projectId, clipId } = body;

    if (!projectId || !clipId) {
      return NextResponse.json(
        { success: false, deletedKey: "", error: "Missing required fields: projectId, clipId" },
        { status: 400 }
      );
    }
    if (typeof clipId !== "string" || !CLIP_ID.test(clipId)) {
      return NextResponse.json({ success: false, deletedKey: "", error: "Invalid clipId" }, { status: 400 });
    }
    if (!(await canWriteProject(session, projectId))) {
      return NextResponse.json(
        { success: false, deletedKey: "", error: "You do not have access to this project" },
        { status: 403 }
      );
    }

    const s3Key = getVideoKey(projectId, clipId);

    await s3Client.send(
      new DeleteObjectsCommand({
        Bucket: VIDEOS_BUCKET_NAME,
        Delete: {
          Objects: [{ Key: s3Key }],
        },
      })
    );

    return NextResponse.json({
      success: true,
      deletedKey: s3Key,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error deleting video from S3:", error);
    return NextResponse.json(
      { success: false, deletedKey: "", error: "Failed to delete video from S3" },
      { status: 500 }
    );
  }
}
