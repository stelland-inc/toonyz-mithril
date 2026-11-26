import { NextRequest, NextResponse } from "next/server";
import { s3Client } from "@/utils/s3";
import { PutObjectCommand } from "@aws-sdk/client-s3";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { canWriteProject } from "@/lib/projectAccess";
import {
  getIdConverterTextKey,
  getIdConverterPendingTextKey,
  getIdConverterLoadedPreparedTextKey,
  getIdConverterChapterKey,
  getDatasetKey,
} from "@/components/Mithril/services/s3/types";

import * as Sentry from "@sentry/nextjs";
export const dynamic = 'force-dynamic';

const BUCKET_NAME = process.env.NEXT_PUBLIC_AWS_BUCKET_NAME;
const PICTURES_S3 = process.env.NEXT_PUBLIC_PICTURES_S3;

interface UploadTextRequest {
  projectId: string;
  text: string;
  textType?: "id-converter" | "id-converter-pending" | "id-converter-prepared" | "id-converter-chapter" | "dataset-d1" | "dataset-d2";
  partIndex?: number;
  fileId?: string; // required for "id-converter-chapter" (#1035)
}

interface UploadTextResponse {
  success: boolean;
  url: string;
  /** The S3 key written (audit N6: the prepared text's doc records it, as the worker's does). */
  key?: string;
  error?: string;
}

/**
 * POST /api/mithril/s3/text
 * Upload text content to S3 (for IdConverter source text)
 *
 * Signed in, and only for a project the user owns (or as an admin): these are the story's originals a conversion reads.
 */
export async function POST(request: NextRequest): Promise<NextResponse<UploadTextResponse>> {
  try {
    if (!BUCKET_NAME) {
      return NextResponse.json(
        { success: false, url: "", error: "S3 bucket not configured" },
        { status: 500 }
      );
    }

    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ success: false, url: "", error: "Authentication required" }, { status: 401 });
    }

    const body: UploadTextRequest = await request.json();
    const { projectId, text, textType = "id-converter", partIndex, fileId } = body;

    if (!projectId || !text) {
      return NextResponse.json(
        { success: false, url: "", error: "Missing required fields: projectId, text" },
        { status: 400 }
      );
    }
    if (!(await canWriteProject(session, projectId))) {
      return NextResponse.json(
        { success: false, url: "", error: "You do not have access to this project" },
        { status: 403 }
      );
    }

    let s3Key: string;
    let contentType = "text/plain; charset=utf-8";

    if (textType === "dataset-d1") {
      if (partIndex === undefined) {
        return NextResponse.json({ success: false, url: "", error: "partIndex required for dataset uploads" }, { status: 400 });
      }
      s3Key = getDatasetKey(projectId, "d1", partIndex);
      contentType = "application/json";
    } else if (textType === "dataset-d2") {
      if (partIndex === undefined) {
        return NextResponse.json({ success: false, url: "", error: "partIndex required for dataset uploads" }, { status: 400 });
      }
      s3Key = getDatasetKey(projectId, "d2", partIndex);
      contentType = "application/json";
    } else if (textType === "id-converter-pending") {
      s3Key = getIdConverterPendingTextKey(projectId);
    } else if (textType === "id-converter-prepared") {
      // Audit N6: a loaded project file's prepared text, at a new address per load.
      s3Key = getIdConverterLoadedPreparedTextKey(projectId, `file-${crypto.randomUUID()}`);
    } else if (textType === "id-converter-chapter") {
      // Same charset guard the S3 key relies on: ids are nanoid-shaped, never a path.
      if (!fileId || !/^[A-Za-z0-9_-]{1,64}$/.test(fileId)) {
        return NextResponse.json({ success: false, url: "", error: "valid fileId required for chapter uploads" }, { status: 400 });
      }
      s3Key = getIdConverterChapterKey(projectId, fileId);
    } else {
      s3Key = getIdConverterTextKey(projectId);
    }

    // Upload to S3
    await s3Client.send(
      new PutObjectCommand({
        Bucket: BUCKET_NAME,
        Key: s3Key,
        Body: text,
        ContentType: contentType,
      })
    );

    const url = `https://${PICTURES_S3}/${s3Key}`;

    return NextResponse.json({
      success: true,
      url,
      key: s3Key,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error uploading text to S3:", error);
    return NextResponse.json(
      { success: false, url: "", error: "Failed to upload text to S3" },
      { status: 500 }
    );
  }
}
