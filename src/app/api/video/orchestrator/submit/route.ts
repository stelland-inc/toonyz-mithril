import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { s3Client } from "@/utils/s3";
import { PutObjectCommand } from "@aws-sdk/client-s3";
import { randomUUID } from "crypto";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";
const BUCKET_NAME = process.env.NEXT_PUBLIC_AWS_BUCKET_NAME || "";
const CDN_HOST = process.env.NEXT_PUBLIC_PICTURES_S3 || "";

/**
 * If the given URL is a data URL (from a browser file upload), upload the image
 * to S3 and return the CDN URL. Otherwise return the URL unchanged.
 * This prevents Firestore from rejecting large field values (limit ~1 MB).
 */
async function resolveImageUrl(dataOrUrl: string, s3Prefix: string): Promise<string> {
  if (!dataOrUrl.startsWith("data:")) return dataOrUrl;

  const [header, base64] = dataOrUrl.split(",", 2);
  const mimeMatch = header.match(/data:([^;]+)/);
  const mimeType = mimeMatch ? mimeMatch[1] : "image/jpeg";
  const ext = mimeType.split("/")[1] ?? "jpg";

  const buffer = Buffer.from(base64, "base64");
  const s3Key = `${s3Prefix}/${randomUUID()}.${ext}`;

  await s3Client.send(
    new PutObjectCommand({
      Bucket: BUCKET_NAME,
      Key: s3Key,
      Body: buffer,
      ContentType: mimeType,
    })
  );

  return `https://${CDN_HOST}/${s3Key}`;
}

export const maxDuration = 30; // Job submission should be quick

interface OrchestratorSubmitRequest {
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
  providerId: "sora" | "veo3" | "seedance" | "grok_i2v" | "grok_imagine_i2v" | "wan_i2v" | "wan22_i2v";
  prompt: string;
  imageUrl?: string;
  imageEndUrl?: string;
  referenceImageUrls?: string[];
  // Glossary ID per reference image (`C_X` for a sheet, null for uploads), parallel to referenceImageUrls (#963).
  referenceIds?: (string | null)[];
  // Character reference format of the clip's Direction Analysis; the backend treats anything but `id_only` as default (#978).
  characterRefFormat?: "id_only" | "id_appearance";
  // Where `prompt` came from (#987); tracing only, stored as `prompt_source` on the job.
  promptSource?: {
    kind: string;
    format?: "beat" | "legacy" | "multi_shot";
    daPromptVersion?: string | null;
    daJobId?: string | null;
    translatedFromKo?: boolean;
    visualStyleId?: string;
    projectStyle?: boolean;
    movementStyleId?: string;
  };
  duration: number;
  aspectRatio: "16:9" | "9:16";
  apiKey?: string;
  // Correlation ID for end-to-end tracing (optional)
  correlationId?: string;
  // True when submitted from the WebnovelTrailer stage (#676 Gate 10 scoping)
  isTrailerMode?: boolean;
  // Render provenance — the storyboard clip this video is generated from.
  // Not derivable from sceneIndex/clipIndex, which are this job's own addressing.
  originPartIndex?: number;
  originSceneIndex?: number;
  originClipIndex?: number;
  originVariant?: "a" | "b" | "c" | "d";
  originClipUid?: string;
  originSceneUid?: string;
  // #971: hash of the Direction Analysis text the hard-scene badge was looked up by.
  hardSceneTextHash?: string;
  // #799 Seedance re-voicing: the clip's dialogue, its assigned voice, and the
  // content hash that lets the worker reuse the #800 prewarmed TTS.
  revoiceDialogue?: string;
  revoiceVoiceId?: string;
  revoiceDialogueHash?: string;
  // #1009: the PD's delivery tag for the spoken line.
  revoiceDelivery?: string;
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

    const body: OrchestratorSubmitRequest = await request.json();

    // Upload data URLs to S3 so Firestore doesn't hit its ~1 MB field size limit
    const s3Prefix = `mithril/temp/video-frames/${body.projectId}`;
    const imageUrl = body.imageUrl
      ? await resolveImageUrl(body.imageUrl, s3Prefix)
      : undefined;
    const imageEndUrl = body.imageEndUrl
      ? await resolveImageUrl(body.imageEndUrl, s3Prefix)
      : undefined;

    // Extra reference images: data URLs go to S3 like the start image, at most 9 (Seedance's limit).
    // Each ID travels with its URL through the filter, so the two arrays stay parallel (#963).
    const references = Array.isArray(body.referenceImageUrls)
      ? body.referenceImageUrls
          .map((url, i) => ({ url, id: body.referenceIds?.[i] ?? null }))
          .filter((r): r is { url: string; id: string | null } => typeof r.url === "string" && r.url.length > 0)
          .slice(0, 9)
      : [];
    const referenceImageUrls = await Promise.all(references.map((r) => resolveImageUrl(r.url, s3Prefix)));
    const referenceIds = Array.isArray(body.referenceIds) ? references.map((r) => r.id) : [];

    // Forward to orchestrator backend
    const correlationId = body.correlationId ?? "";

    if (process.env.NODE_ENV === 'development') {
      console.log(JSON.stringify({
        type: 'proxy_submission',
        route: 'video/orchestrator/submit',
        correlationId,
        projectId: body.projectId,
      }));
    }

    // Backend contract: mithril-backend preserves X-Correlation-ID in worker logs and job metadata

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/jobs/submit`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-Correlation-ID": correlationId,
      },
      body: JSON.stringify({
        project_id: body.projectId,
        scene_index: body.sceneIndex,
        clip_index: body.clipIndex,
        provider_id: body.providerId,
        prompt: body.prompt,
        image_url: imageUrl,
        image_end_url: imageEndUrl,
        reference_image_urls: referenceImageUrls,
        reference_ids: referenceIds,
        character_ref_format: body.characterRefFormat ?? null,
        prompt_source: body.promptSource
          ? {
              kind: body.promptSource.kind,
              format: body.promptSource.format ?? null,
              da_prompt_version: body.promptSource.daPromptVersion ?? null,
              da_job_id: body.promptSource.daJobId ?? null,
              translated_from_ko: body.promptSource.translatedFromKo ?? false,
              visual_style_id: body.promptSource.visualStyleId ?? null,
              project_style: body.promptSource.projectStyle ?? false,
              movement_style_id: body.promptSource.movementStyleId ?? null,
            }
          : null,
        duration: body.duration,
        aspect_ratio: body.aspectRatio,
        api_key: body.apiKey,
        // Correlation ID forwarded for end-to-end tracing
        correlation_id: correlationId,
        is_trailer_mode: body.isTrailerMode ?? false,
        // Render provenance (#867). Forwarded unconditionally; null where the
        // caller has no storyboard origin to name.
        origin_part_index: body.originPartIndex ?? null,
        origin_scene_index: body.originSceneIndex ?? null,
        origin_clip_index: body.originClipIndex ?? null,
        origin_variant: body.originVariant ?? null,
        origin_clip_uid: body.originClipUid ?? null,
        origin_scene_uid: body.originSceneUid ?? null,
        hard_scene_text_hash: body.hardSceneTextHash ?? null,
        // #799 Seedance re-voicing inputs. Forwarded unconditionally; the worker
        // acts on them only when dialogue_lipsync_enabled is on.
        revoice_dialogue: body.revoiceDialogue ?? null,
        revoice_voice_id: body.revoiceVoiceId ?? null,
        revoice_dialogue_hash: body.revoiceDialogueHash ?? null,
        revoice_delivery: body.revoiceDelivery ?? null,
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
      return NextResponse.json(
        { error: data.detail || "Failed to submit job" },
        { status: response.status }
      );
    }

    // Transform response to camelCase
    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
      resolvedImageUrl: imageUrl || null,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}