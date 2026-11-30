import { NextRequest, NextResponse } from "next/server";
import { s3Client } from "@/utils/s3";
import { GetObjectCommand } from "@aws-sdk/client-s3";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { mayReadVideo } from "@/lib/proxyReadAccess";
import { attachmentHeader } from "@/lib/downloadName";

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 60;

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME;

/** Every answer that is not the file: a fixed message, never cached. */
function failure(status: number, error: string) {
  return NextResponse.json({ error }, { status, headers: { "Cache-Control": "no-store" } });
}

/**
 * SR-2 containment (Phase 0, P0-4): a signed-in user downloads only a video they may read (`mayReadVideo`: a project's
 * key for its owner or an admin; a root-level video for the owner of the project whose job made it; anything else admins
 * only), checked on exactly the key that is read.
 */
export async function GET(request: NextRequest) {
  const session = await getCurrentSession();
  if (!session) return failure(401, "Authentication required");

  const { searchParams } = new URL(request.url);
  const s3FileName = searchParams.get("s3FileName");
  const downloadFileName = searchParams.get("downloadFileName");

  if (!s3FileName || s3FileName.length > 1024 || !(s3FileName.endsWith(".mp4") || s3FileName.endsWith(".mov"))) {
    return failure(400, "Invalid s3FileName");
  }

  try {
    if (!(await mayReadVideo(session, s3FileName))) {
      console.warn(`[video-download] refused (no access to this key) user=${session.userId}`);
      return failure(403, "Forbidden");
    }

    const command = new GetObjectCommand({
      Bucket: VIDEOS_BUCKET_NAME,
      Key: s3FileName,
    });

    const response = await s3Client.send(command);

    if (!response.Body) {
      return failure(404, "Video not found");
    }

    const stream = response.Body.transformToWebStream();

    return new NextResponse(stream, {
      status: 200,
      headers: {
        "Content-Type": s3FileName.endsWith(".mov") ? "video/quicktime" : "video/mp4",
        // SR-2 (owner's choice): the page's name is sanitized, and so is the fallback (the key's last segment).
        "Content-Disposition": attachmentHeader(downloadFileName, s3FileName.split("/").pop(), "video.mp4"),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        ...(response.ContentLength && {
          "Content-Length": response.ContentLength.toString(),
        }),
      },
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error downloading video:", error);
    return failure(500, "Failed to download video");
  }
}
