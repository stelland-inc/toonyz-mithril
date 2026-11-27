import { NextRequest, NextResponse } from "next/server";
import { s3Client } from "@/utils/s3";
import { DeleteObjectsCommand, ListObjectsV2Command } from "@aws-sdk/client-s3";
import * as Sentry from "@sentry/nextjs";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { canWriteProject } from "@/lib/projectAccess";
import {
  ClearProjectRequest,
  ClearProjectResponse,
  getProjectPrefix,
} from "@/components/Mithril/services/s3/types";
import { PROJECT_DELETION_AVAILABLE, PROJECT_DELETION_UNAVAILABLE_MESSAGE } from "@/lib/projectDeletion";

export const dynamic = 'force-dynamic';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME || "toonyzvideosbucket";
const PICTURES_BUCKET_NAME = process.env.NEXT_PUBLIC_AWS_BUCKET_NAME;

/**
 * DELETE /api/mithril/s3/clear-project
 * Clear all project files from both S3 buckets (images and videos)
 * Used when deleting a project to clean up all associated files.
 *
 * While project deletion is unavailable (D-4, src/lib/projectDeletion.ts) it refuses every request with 403
 * first, before the session check, the body or any S3 call, so this route can no longer wipe a project's media.
 * (Other S3 delete routes, for single images and videos, are separate and not changed here.)
 *
 * When deletion comes back, the checks below still apply: signed in, and only for a project the user owns (or as an
 * admin). Clear the files while the project's document still exists, so the owner is still known here.
 */
export async function DELETE(request: NextRequest): Promise<NextResponse<ClearProjectResponse>> {
  if (!PROJECT_DELETION_AVAILABLE) {
    return NextResponse.json(
      { success: false, deletedCount: 0, error: PROJECT_DELETION_UNAVAILABLE_MESSAGE },
      { status: 403 }
    );
  }
  try {
    if (!PICTURES_BUCKET_NAME) {
      return NextResponse.json(
        { success: false, deletedCount: 0, error: "S3 bucket not configured" },
        { status: 500 }
      );
    }

    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ success: false, deletedCount: 0, error: "Authentication required" }, { status: 401 });
    }

    const body: ClearProjectRequest = await request.json();
    const { projectId } = body;

    if (!projectId) {
      return NextResponse.json(
        { success: false, deletedCount: 0, error: "Missing required field: projectId" },
        { status: 400 }
      );
    }
    if (!(await canWriteProject(session, projectId))) {
      return NextResponse.json(
        { success: false, deletedCount: 0, error: "You do not have access to this project" },
        { status: 403 }
      );
    }

    const prefix = getProjectPrefix(projectId);
    let deletedCount = 0;

    // Delete from pictures bucket (characters, backgrounds, storyboard images)
    const picturesListResponse = await s3Client.send(
      new ListObjectsV2Command({
        Bucket: PICTURES_BUCKET_NAME,
        Prefix: prefix,
      })
    );

    if (picturesListResponse.Contents && picturesListResponse.Contents.length > 0) {
      await s3Client.send(
        new DeleteObjectsCommand({
          Bucket: PICTURES_BUCKET_NAME,
          Delete: {
            Objects: picturesListResponse.Contents.map(obj => ({ Key: obj.Key! })),
          },
        })
      );
      deletedCount += picturesListResponse.Contents.length;
    }

    // Delete from videos bucket
    const videosListResponse = await s3Client.send(
      new ListObjectsV2Command({
        Bucket: VIDEOS_BUCKET_NAME,
        Prefix: prefix,
      })
    );

    if (videosListResponse.Contents && videosListResponse.Contents.length > 0) {
      await s3Client.send(
        new DeleteObjectsCommand({
          Bucket: VIDEOS_BUCKET_NAME,
          Delete: {
            Objects: videosListResponse.Contents.map(obj => ({ Key: obj.Key! })),
          },
        })
      );
      deletedCount += videosListResponse.Contents.length;
    }

    return NextResponse.json({
      success: true,
      deletedCount,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error clearing project from S3:", error);
    return NextResponse.json(
      { success: false, deletedCount: 0, error: "Failed to clear project from S3" },
      { status: 500 }
    );
  }
}