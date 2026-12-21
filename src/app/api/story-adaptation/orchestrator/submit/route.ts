import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * The frontend duration pickers use a "Ns" shorthand (e.g. "30s") that the backend's
 * `parse_target_seconds` (mithril-backend/app/core/clip_duration.py) doesn't recognize —
 * it only parses "MM:SS", Korean "N분"/"N초", or a bare number, and silently no-ops the
 * clip-duration budgeting step for anything else. Strip a trailing "s" here so the value
 * reaches the backend as a bare number of seconds; every other format passes through
 * unchanged.
 */
function normalizeTargetDuration(value: string | undefined): string {
  // `body` is cast from unvalidated JSON, so a malformed client request can send
  // a non-string (e.g. a bare number) here despite the `string | undefined` type.
  if (typeof value !== "string" || !value) return "";
  const match = /^(\d+)s$/i.exec(value.trim());
  return match ? match[1] : value;
}

interface StoryAdaptationSubmitRequest {
  projectId: string;
  text: string;
  partIndex?: number;
  genreHint?: string;
  targetDuration?: string;
  customInstruction?: string;
  adaptationMode?: "animation" | "trailer";
  locationEntities?: Array<{ id: string; name: string; description: string }>;
  apiKey?: string;
  skipRag?: boolean;
  persistResult?: boolean;
  // #702: series this episode belongs to. Only used to look up the frozen
  // Series Video Guide; omitting it adapts exactly as before.
  seriesId?: string;
  // #759: picks sourceSegmentId's format on the backend (web-novel vs webtoon).
  projectType?: string;
  // #861: per-job override of the deploy-wide STORY_ADAPTATION_LLM_PROVIDER default.
  llmProvider?: "gemini" | "openai" | "anthropic";
  // "Generate all parts": parts the worker adapts one after another after this one.
  chainParts?: Array<{ partIndex: number; text: string }>;
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: StoryAdaptationSubmitRequest = await request.json();

    const endpoint = `${ORCHESTRATOR_URL}/api/v1/story-adaptation-jobs/submit`;
    const payload = {
      project_id: body.projectId,
      text: body.text,
      part_index: body.partIndex,
      genre_hint: body.genreHint || "",
      target_duration: normalizeTargetDuration(body.targetDuration),
      custom_instruction: body.customInstruction || "",
      adaptation_mode: body.adaptationMode || "animation",
      location_entities: body.locationEntities || [],
      api_key: body.apiKey,
      skip_rag: body.skipRag ?? false,
      persist_result: body.persistResult ?? true,
      series_id: body.seriesId,
      project_type: body.projectType,
      llm_provider: body.llmProvider,
      chain_parts: (body.chainParts || []).map((part) => ({
        part_index: part.partIndex,
        text: part.text,
      })),
    };

    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify(payload),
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
        { error: data.detail || "Failed to submit story adaptation job" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to story adaptation orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
