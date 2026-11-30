import { NextRequest, NextResponse } from "next/server";
import { s3Client } from "@/utils/s3";
import { GetObjectCommand } from "@aws-sdk/client-s3";
import JSZip from "jszip";
import { processWithConcurrency } from "@/utils/concurrency";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { mayReadVideo } from "@/lib/proxyReadAccess";
import { attachmentHeader, safeFileName } from "@/lib/downloadName";

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300; // 5 minutes max for large collections

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME;
/** At most this many clips per ZIP, refused before any lookup (as R-1's delete cap). */
const MAX_CLIPS = 200;

interface ClipInfo {
  s3FileName: string;
  sceneIndex: number;
  clipIndex: number;
  downloadFileName?: string;
}

interface ZipRequest {
  clips: ClipInfo[];
  zipFileName?: string;
}

/** Every answer that is not the ZIP: a fixed message, never cached. */
function failure(status: number, error: string) {
  return NextResponse.json({ error }, { status, headers: { "Cache-Control": "no-store" } });
}

/**
 * SR-2 containment (Phase 0, P0-4): a signed-in user zips only videos they may read, each checked on its own key
 * (`mayReadVideo`). Owner's choice (2026-11-28): the user's own files go in; any other file is never read,
 * only counted (`X-Skipped-Files`); when none is the user's, the answer is 403.
 */
export async function POST(request: NextRequest) {
  const session = await getCurrentSession();
  if (!session) return failure(401, "Authentication required");

  try {
    const body: ZipRequest = await request.json();
    const { clips, zipFileName } = body ?? ({} as ZipRequest);

    // Validation
    if (!clips || !Array.isArray(clips) || clips.length === 0) {
      return failure(400, "clips array is required");
    }
    if (clips.length > MAX_CLIPS) {
      return failure(400, `At most ${MAX_CLIPS} clips per ZIP`);
    }

    // Validate all clips have s3FileName and are video files
    const validClips = clips.filter(
      (clip) =>
        clip &&
        typeof clip.s3FileName === "string" &&
        clip.s3FileName.length <= 1024 &&
        clip.s3FileName.endsWith(".mp4")
    );

    if (validClips.length === 0) {
      return failure(400, "No valid video files provided");
    }

    // SR-2: one decision per distinct key, in order; a refused file is never read.
    const decisions = new Map<string, boolean>();
    for (const clip of validClips) {
      if (!decisions.has(clip.s3FileName)) decisions.set(clip.s3FileName, await mayReadVideo(session, clip.s3FileName));
    }
    const allowedClips = validClips.filter((clip) => decisions.get(clip.s3FileName) === true);
    const skipped = validClips.length - allowedClips.length;
    if (allowedClips.length === 0) {
      console.warn(`[video-zip] refused (no access to any of ${validClips.length} files) user=${session.userId}`);
      return failure(403, "Forbidden");
    }
    if (skipped > 0) console.warn(`[video-zip] skipped ${skipped} of ${validClips.length} files (no access) user=${session.userId}`);

    // Create JSZip instance
    const zip = new JSZip();

    // Fetch videos from S3 with controlled concurrency (3 at a time)
    // Balances speed vs memory usage
    await processWithConcurrency(
      allowedClips,
      async (clip) => {
        const command = new GetObjectCommand({
          Bucket: VIDEOS_BUCKET_NAME,
          Key: clip.s3FileName,
        });

        const response = await s3Client.send(command);

        if (response.Body) {
          const arrayBuffer = await response.Body.transformToByteArray();
          // SR-2 (owner's choice): the page's entry name is sanitized (no folders, no `..`).
          const fileName = safeFileName(
            clip.downloadFileName,
            `scene_${Number(clip.sceneIndex) + 1}_clip_${Number(clip.clipIndex) + 1}.mp4`,
            "clip.mp4"
          );
          zip.file(fileName, arrayBuffer, { compression: "STORE" });
        }
      },
      {
        concurrency: 3,
        onError: (error) => {
          console.error("Failed to fetch a clip for the ZIP:", error instanceof Error ? error.message : error);
        },
      }
    );

    // Generate ZIP as ArrayBuffer
    const zipBuffer = await zip.generateAsync({
      type: "arraybuffer",
      compression: "STORE", // No compression for videos (already compressed)
    });

    return new NextResponse(zipBuffer, {
      status: 200,
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": attachmentHeader(zipFileName, "videos.zip"),
        "Content-Length": zipBuffer.byteLength.toString(),
        "X-Skipped-Files": String(skipped),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
      },
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error creating ZIP:", error);
    return failure(500, "Failed to create ZIP file");
  }
}
