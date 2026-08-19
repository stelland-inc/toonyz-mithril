import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { randomUUID } from "crypto";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

interface RestyleJobRequest {
  sceneIndex: number;
  clipIndex: number;
  referenceVideoUrl: string;
  referenceAudioUrl?: string;
  prompt: string;
  duration: number;
  aspectRatio: "16:9" | "9:16";
  audioMode: "original" | "seedance";
}

interface BatchSubmitRequest {
  projectId: string;
  jobs: RestyleJobRequest[];
  apiKey?: string;
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: BatchSubmitRequest = await request.json();

    // The backend expects a bare JSON array of full job requests — each item
    // carries its own project_id and api_key (there is no batch envelope).
    const transformedJobs = body.jobs.map((job) => ({
      project_id: body.projectId,
      shot_index: job.sceneIndex,
      segment_index: job.clipIndex,
      reference_video_url: job.referenceVideoUrl,
      reference_audio_url: job.referenceAudioUrl ?? null,
      style_prompt: job.prompt,
      // Backend expects an integer number of seconds; shot durations are
      // fractional (from splitting the source clip), so round to the nearest
      // whole second (min 1) to satisfy the int contract.
      duration: Math.max(1, Math.round(job.duration)),
      aspect_ratio: job.aspectRatio,
      audio_mode: job.audioMode,
      api_key: body.apiKey ?? null,
    }));

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/video-restyle-jobs/submit-batch`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
          ...correlationHeaders(),
        },
        body: JSON.stringify(transformedJobs),
      }
    );

    const data = await response.json();

    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || "Failed to submit restyle batch" },
        { status: response.status }
      );
    }

    // The backend returns a bare array of JobSubmitResponse; synthesize the
    // batch envelope the frontend hook expects.
    const jobs = (data as Array<{ job_id: string; status: string; created_at: string }>).map(
      (job) => ({
        jobId: job.job_id,
        status: job.status,
        createdAt: job.created_at,
      })
    );

    return NextResponse.json({
      batchId: randomUUID(),
      jobs,
      totalCount: jobs.length,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting video restyle batch:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
