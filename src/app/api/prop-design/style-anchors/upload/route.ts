import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { S3Client, PutObjectCommand } from "@aws-sdk/client-s3";

import * as Sentry from "@sentry/nextjs";
const AWS_S3_ACCESS_KEY = process.env.AWS_S3_ACCESS_KEY;
const AWS_S3_SECRET_ACCESS_KEY = process.env.AWS_S3_SECRET_ACCESS_KEY;
const S3_BUCKET = process.env.AWS_S3_BUCKET || "toonyzbucket";
const AWS_REGION = process.env.NEXT_PUBLIC_AWS_REGION || "ap-northeast-2";

const s3Client =
  AWS_S3_ACCESS_KEY && AWS_S3_SECRET_ACCESS_KEY
    ? new S3Client({
        region: AWS_REGION,
        credentials: {
          accessKeyId: AWS_S3_ACCESS_KEY,
          secretAccessKey: AWS_S3_SECRET_ACCESS_KEY,
        },
      })
    : null;

interface AnchorUploadRequest {
  projectId: string;
  image: string; // base64 with optional data URL prefix
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    if (!s3Client) {
      return NextResponse.json(
        { error: "S3 not configured — set AWS_S3_ACCESS_KEY and AWS_S3_SECRET_ACCESS_KEY" },
        { status: 503 }
      );
    }

    const body: AnchorUploadRequest = await request.json();

    if (!body.projectId || !body.image) {
      return NextResponse.json({ error: "projectId and image are required" }, { status: 400 });
    }

    const base64Clean = body.image.includes("base64,")
      ? body.image.split("base64,")[1]
      : body.image;

    let mimeType = "image/png";
    if (body.image.includes("data:image/jpeg")) mimeType = "image/jpeg";
    else if (body.image.includes("data:image/webp")) mimeType = "image/webp";

    const extension = mimeType.split("/")[1];
    const buffer = Buffer.from(base64Clean, "base64");
    const timestamp = Date.now();
    const s3Key = `props/${body.projectId}/style-anchors/anchor_${timestamp}.${extension}`;

    await s3Client.send(
      new PutObjectCommand({
        Bucket: S3_BUCKET,
        Key: s3Key,
        Body: buffer,
        ContentType: mimeType,
      })
    );

    const url = `https://${S3_BUCKET}.s3.amazonaws.com/${s3Key}`;
    return NextResponse.json({ url });
  } catch (error) {
    Sentry.captureException(error);
    console.error("[StyleAnchorUpload] Error:", error);
    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }
    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
