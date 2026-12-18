import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

import type { AdaptedClip } from '@/components/Mithril/services/firestore/types';

import * as Sentry from "@sentry/nextjs";
interface AdaptedScene {
  sceneTitle: string;
  narrativeBeat: string;
  hookType: string;
  clips: AdaptedClip[];
  charactersFeatured: string[];
}

interface StoryboardSubmitRequest {
  projectId: string;
  sourceText: string;
  partIndex?: number;
  // Conditions
  storyCondition?: string;
  imageCondition?: string;
  videoCondition?: string;
  soundCondition?: string;
  // Guides
  imageGuide?: string;
  // New configuration
  targetTime?: string;
  clipCount?: number;
  customInstruction?: string;
  backgroundInstruction?: string;
  negativeInstruction?: string;
  videoInstruction?: string;
  imageInstruction?: string;
  // API key
  apiKey?: string;
  // Trailer-specific params
  imagePromptQA?: string;
  selectedTrailerScript?: string;
  isTrailerMode?: boolean;
  // ID Converter location data
  detectedLocations?: Array<{ id: string; name: string; description: string }>;
  // Whether detectedLocations came from a populated glossary, an empty one, or
  // a failed read (#768 / B3-c)
  locationsSource?: 'glossary' | 'empty' | 'unavailable';
  // Story adaptation data (Stage 4a output)
  adaptedScenes?: AdaptedScene[];
  // Genre (from Stage 4a adaptation) — drives production-template selection on the backend
  genre?: string;
  // #703: series this episode belongs to. Only used to look up the frozen Series
  // Video Guide; omitting it generates the storyboard exactly as before.
  seriesId?: string;
  // Background registry from previous part for cross-part continuity
  prevPartContext?: Record<string, unknown> | null;
  // Correlation ID for end-to-end tracing (optional)
  correlationId?: string;
  skipRag?: boolean;
  // Adaptation version — 'v2' when clip-level specs are present (Story Adaptation V2)
  adaptationVersion?: 'v2';
  characterAppearances?: Record<string, string>;
  // #861: per-job override of the deploy-wide STORYBOARD_LLM_PROVIDER default.
  llmProvider?: "gemini" | "openai" | "anthropic";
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

    const body: StoryboardSubmitRequest = await request.json();

    console.log("[storyboard/orchestrator/submit] prevPartContext", {
      partIndex: body.partIndex ?? 0,
      hasPrevPartContext: !!body.prevPartContext,
      prevPartContextKeys: body.prevPartContext ? Object.keys(body.prevPartContext) : [],
      backgroundRegistrySize:
        body.prevPartContext &&
        typeof body.prevPartContext.background_registry === "object" &&
        body.prevPartContext.background_registry
          ? Object.keys(body.prevPartContext.background_registry as Record<string, unknown>).length
          : 0,
    });

    if (!body.sourceText) {
      return NextResponse.json(
        { error: "sourceText is required" },
        { status: 400 }
      );
    }

    // const endpoint = `${ORCHESTRATOR_URL}/api/v1/storyboard-jobs/submit-reference`;
    const endpoint = `${ORCHESTRATOR_URL}/api/v1/storyboard-jobs/submit`;
    const correlationId = body.correlationId ?? "";
    const payload = {
      project_id: body.projectId,
      source_text: body.sourceText,
      part_index: body.partIndex || 0,
      // Conditions
      story_condition: body.storyCondition || "",
      image_condition: body.imageCondition || "",
      video_condition: body.videoCondition || "",
      sound_condition: body.soundCondition || "",
      // Guides
      image_guide: body.imageGuide || "",
      // New configuration
      target_time: body.targetTime || "03:00",
      clip_count: body.clipCount ?? null,
      custom_instruction: body.customInstruction || "",
      background_instruction: body.backgroundInstruction || "",
      negative_instruction: body.negativeInstruction || "",
      video_instruction: body.videoInstruction || "",
      image_instruction: body.imageInstruction || "",
      // API key
      api_key: body.apiKey,
      // Trailer-specific params
      image_prompt_qa: body.imagePromptQA || "",
      selected_trailer_script: body.selectedTrailerScript || "",
      is_trailer_mode: body.isTrailerMode ?? false,
      detected_locations: body.detectedLocations ?? null,
      locations_source: body.locationsSource ?? null,
      adapted_scenes: body.adaptedScenes ?? null,
      prev_part_context: body.prevPartContext ?? null,
      genre_hint: body.genre ?? null,
      series_id: body.seriesId,
      // Correlation ID forwarded for end-to-end tracing
      correlation_id: correlationId,
      skip_rag: body.skipRag ?? false,
      // Adaptation version — forwarded so the backend handler can activate clip-level processing
      adaptation_version: body.adaptationVersion ?? null,
      character_appearances: body.characterAppearances ?? null,
      llm_provider: body.llmProvider,
    };

    if (process.env.NODE_ENV === 'development') {
      console.log(JSON.stringify({
        type: 'proxy_submission',
        route: 'storyboard/orchestrator/submit',
        correlationId,
        projectId: body.projectId,
      }));
    }

    // Backend contract: mithril-backend preserves X-Correlation-ID in worker logs and job metadata

    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-Correlation-ID": correlationId,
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
        { error: data.detail || "Failed to submit storyboard job" },
        { status: response.status }
      );
    }

    // Transform response to camelCase
    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to storyboard orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
