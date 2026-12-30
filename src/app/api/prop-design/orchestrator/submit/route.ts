import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { S3Client, PutObjectCommand } from "@aws-sdk/client-s3";
import { getStyleProfile } from "@/components/Mithril/services/firestore/propDesigner";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
import { FLOW_HEADER, TEXT_TO_VIDEO } from "@/lib/ai/openaiImage";
import { submitError } from "@/app/api/rc3-script/orchestrator/autoStart";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

// S3 client for uploading reference images
const AWS_S3_ACCESS_KEY = process.env.AWS_S3_ACCESS_KEY;
const AWS_S3_SECRET_ACCESS_KEY = process.env.AWS_S3_SECRET_ACCESS_KEY;
const S3_BUCKET = process.env.AWS_S3_BUCKET || "toonyzbucket";
const AWS_REGION = process.env.NEXT_PUBLIC_AWS_REGION || "ap-northeast-2";

// Only initialize S3 client if credentials are available
const s3Client = AWS_S3_ACCESS_KEY && AWS_S3_SECRET_ACCESS_KEY ? new S3Client({
  region: AWS_REGION,
  credentials: {
    accessKeyId: AWS_S3_ACCESS_KEY,
    secretAccessKey: AWS_S3_SECRET_ACCESS_KEY,
  },
}) : null;

export const maxDuration = 60; // Allow more time for uploading reference images

interface PropDesignSubmitRequest {
  projectId: string;
  propId: string;
  propName: string;
  category: "character" | "object";
  prompt: string;
  genre?: string;
  styleKeyword?: string;
  referenceImages?: string[]; // Base64 images to be uploaded to S3
  referenceUrls?: string[]; // Already uploaded S3 URLs
  identityAnchorImages?: string[]; // Canonical sheet(s) of this character (base64 or URL)
  aspectRatio?: "16:9" | "9:16" | "1:1";
  apiKey?: string;
  /** #1071: edit this picture from the text change instead of drawing from the prompt alone. */
  editBase?: { url: string; before: string; after: string };
  /** #1071: the project style an edit names. */
  styleText?: string;
  /** #1209: the identity pictures include comic panels. */
  fromPanels?: boolean;
}

const isText = (value: unknown): value is string => typeof value === "string" && value.trim() !== "";

/** An https picture and both texts. Which hosts may be fetched is the worker's allowlist (`download_image`). */
function isEditBase(value: unknown): boolean {
  if (typeof value !== "object" || value === null) return false;
  const { url, before, after } = value as Record<string, unknown>;
  if (!isText(url) || !isText(before) || !isText(after)) return false;
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}

/**
 * Upload a base64 image to S3 and return the URL
 */
async function uploadBase64ToS3(
  base64Data: string,
  projectId: string,
  propId: string,
  index: number
): Promise<string> {
  if (!s3Client) {
    throw new Error("S3 client not initialized - AWS credentials missing");
  }

  // Remove data URL prefix if present
  const base64Clean = base64Data.includes("base64,")
    ? base64Data.split("base64,")[1]
    : base64Data;

  // Determine mime type
  let mimeType = "image/png";
  if (base64Data.includes("data:image/jpeg")) {
    mimeType = "image/jpeg";
  } else if (base64Data.includes("data:image/webp")) {
    mimeType = "image/webp";
  }

  const extension = mimeType.split("/")[1];
  const buffer = Buffer.from(base64Clean, "base64");
  const timestamp = Date.now();
  const s3Key = `props/${projectId}/${propId}/ref_${index}_${timestamp}.${extension}`;

  await s3Client.send(
    new PutObjectCommand({
      Bucket: S3_BUCKET,
      Key: s3Key,
      Body: buffer,
      ContentType: mimeType,
    })
  );

  // Return S3 URL (CDN is only used for videos, not images)
  return `https://${S3_BUCKET}.s3.amazonaws.com/${s3Key}`;
}

export async function POST(request: NextRequest) {
  try {
    // Validate session
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: PropDesignSubmitRequest = await request.json();

    // Before any upload: a bad edit request goes nowhere.
    if (body.editBase !== undefined && !isEditBase(body.editBase)) {
      return NextResponse.json(
        { error: "editBase needs an https url and the before and after text" },
        { status: 400 }
      );
    }

    const styleProfile = await getStyleProfile(body.projectId);
    // #1209 E19: the panels already show the style, and style images show other characters.
    const anchorUrls: string[] = body.fromPanels === true ? [] : (styleProfile?.anchors ?? []);
    const styleRules: string = styleProfile?.styleRules ?? "";

    // Upload base64 reference images to S3 if provided
    let uploadedReferenceUrls: string[] = body.referenceUrls || [];

    if (body.referenceImages && body.referenceImages.length > 0) {
      
      if (!s3Client) {
        console.warn("[PropDesignOrchestrator] AWS credentials not configured, skipping reference image upload");
        console.warn("[PropDesignOrchestrator] Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in .env.local");
        // Continue without reference images
      } else {
        const uploadPromises = body.referenceImages.map((img, index) =>
          uploadBase64ToS3(img, body.projectId, body.propId, index)
        );

        try {
          const uploadedUrls = await Promise.all(uploadPromises);
          uploadedReferenceUrls = [...uploadedReferenceUrls, ...uploadedUrls];
        } catch (uploadError) {
          console.error("[PropDesignOrchestrator] Failed to upload reference images:", uploadError);
          // Continue without reference images rather than failing
        }
      }
    }

    // Identity anchors travel in their own bucket so the worker can label them as the
    // character's canonical appearance rather than as generic prop references.
    let identityAnchorUrls: string[] = [];
    if (body.identityAnchorImages && body.identityAnchorImages.length > 0) {
      const alreadyUrls = body.identityAnchorImages.filter((img) => img.startsWith("http"));
      const toUpload = body.identityAnchorImages.filter((img) => !img.startsWith("http"));
      identityAnchorUrls = [...alreadyUrls];
      if (toUpload.length > 0) {
        if (!s3Client) {
          console.warn("[PropDesignOrchestrator] AWS credentials not configured, skipping identity anchor upload");
        } else {
          try {
            const uploaded = await Promise.all(
              toUpload.map((img, index) =>
                uploadBase64ToS3(img, body.projectId, body.propId, 1000 + index)
              )
            );
            identityAnchorUrls = [...identityAnchorUrls, ...uploaded];
          } catch (uploadError) {
            console.error("[PropDesignOrchestrator] Failed to upload identity anchors:", uploadError);
          }
        }
      }
    }

    // Build the full prompt with genre and style if provided
    let fullPrompt = body.prompt;
    if (body.genre || body.styleKeyword) {
      const prefix = [
        body.genre ? `Genre: ${body.genre}` : "",
        body.styleKeyword ? `Style: ${body.styleKeyword}` : "",
      ].filter(Boolean).join(". ");
      fullPrompt = prefix ? `${prefix}.\n\n${body.prompt}` : body.prompt;
    }

    // Forward to orchestrator backend

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/prop-design-jobs/submit`, {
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
        prop_id: body.propId,
        prop_name: body.propName,
        category: body.category,
        prompt: fullPrompt,
        reference_urls: [...anchorUrls, ...identityAnchorUrls, ...uploadedReferenceUrls],
        run_id: crypto.randomUUID(),
        style_anchor_urls: anchorUrls,
        identity_anchor_urls: identityAnchorUrls,
        style_rules: styleRules,
        max_style_retries: 2,
        aspect_ratio: body.aspectRatio || "1:1",
        api_key: body.apiKey,
        ...(body.editBase && {
          edit_base_url: body.editBase.url,
          edit_before: body.editBase.before,
          edit_after: body.editBase.after,
        }),
        ...(body.styleText && { style_text: body.styleText }),
        ...(body.fromPanels === true && { from_panels: true }),
        // 12-17: the text-to-video flow's sheets (its page sends the X-Mithril-Flow header) may be drawn by OpenAI.
        ...(request.headers.get(FLOW_HEADER) === TEXT_TO_VIDEO && { draw_flow: TEXT_TO_VIDEO }),
      }),
    });

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      // Its {code, message, jobId} (already_running, a spend refusal) reaches the page whole, as for the RC3 submits.
      return NextResponse.json(submitError(data.detail, "Failed to submit prop design job"), { status: response.status });
    }

    // Transform response to camelCase
    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to prop design orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
