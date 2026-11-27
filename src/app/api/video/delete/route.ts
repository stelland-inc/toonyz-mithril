import { NextRequest, NextResponse } from "next/server";
import { s3Client } from "@/utils/s3";
import { DeleteObjectsCommand } from "@aws-sdk/client-s3";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { canWriteProject } from "@/lib/projectAccess";
import { videoFilesOfProject } from "@/lib/videoFileAccess";

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME;

/** At most this many names per request (each 30 cost one Firestore query; S3 deletes at most 1,000 keys at once). */
const MAX_FILES = 200;

/**
 * POST /api/video/delete
 * Delete a project's generated videos (root-level `sora_…mp4` keys in the videos bucket), when its results are cleared.
 *
 * R-1 (security), all before any S3 call: signed in (401); allowed to write the project, as its owner or an admin
 * (403); and only the files proven to be the output of one of that project's own jobs are deleted
 * (`videoFilesOfProject`). The others are left alone and counted in `rejected`; if no file is proven, nothing is
 * deleted (403).
 */
export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body = await request.json();
    const { projectId, fileNames } = body as { projectId?: unknown; fileNames: string[] };

    if (!fileNames || !Array.isArray(fileNames) || fileNames.length === 0) {
      return NextResponse.json(
        { error: "fileNames array is required" },
        { status: 400 }
      );
    }
    if (fileNames.length > MAX_FILES) {
      return NextResponse.json({ error: `At most ${MAX_FILES} files per request` }, { status: 400 });
    }

    // Filter to only allow video files (sora_ prefix for now, can expand later); each name once.
    const validFileNames = [
      ...new Set(
        fileNames.filter(
          (name) =>
            typeof name === "string" &&
            name.startsWith("sora_") &&
            name.endsWith(".mp4")
        )
      ),
    ];

    if (validFileNames.length === 0) {
      return NextResponse.json(
        { error: "No valid video files to delete" },
        { status: 400 }
      );
    }

    if (!(await canWriteProject(session, projectId))) {
      return NextResponse.json({ error: "You do not have access to this project" }, { status: 403 });
    }

    const owned = await videoFilesOfProject(projectId as string, validFileNames);
    const provenFileNames = validFileNames.filter((name) => owned.has(name));
    const rejected = validFileNames.length - provenFileNames.length;
    if (provenFileNames.length === 0) {
      return NextResponse.json(
        { error: "None of these files belong to this project", rejected },
        { status: 403 }
      );
    }

    // Delete objects from S3: only the proven ones
    const deleteParams = {
      Bucket: VIDEOS_BUCKET_NAME,
      Delete: {
        Objects: provenFileNames.map((fileName) => ({ Key: fileName })),
        Quiet: false,
      },
    };

    const result = await s3Client.send(new DeleteObjectsCommand(deleteParams));


    return NextResponse.json({
      success: true,
      deleted: result.Deleted?.map((d) => d.Key) || [],
      errors: result.Errors || [],
      rejected,
    });
  } catch (error: unknown) {
    console.error("Error deleting videos from S3:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
