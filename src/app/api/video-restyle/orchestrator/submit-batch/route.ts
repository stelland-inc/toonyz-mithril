import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";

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

    const transformedJobs = body.jobs.map((job) => ({
      scene_index: job.sceneIndex,
      clip_index: job.clipIndex,
      reference_video_url: job.referenceVideoUrl,
      reference_audio_url: job.referenceAudioUrl ?? null,
      prompt: job.prompt,
      duration: job.duration,
      aspect_ratio: job.aspectRatio,
      audio_mode: job.audioMode,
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
        },
        body: JSON.stringify({
          project_id: body.projectId,
          jobs: transformedJobs,
          api_key: body.apiKey ?? null,
        }),
      }
    );

    const data = await response.json();

    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || "Failed to submit restyle batch" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      batchId: data.batch_id,
      jobs: data.jobs.map((job: { job_id: string; status: string; created_at: string }) => ({
        jobId: job.job_id,
        status: job.status,
        createdAt: job.created_at,
      })),
      totalCount: data.total_count,
    });
  } catch (error) {
    console.error("Error submitting video restyle batch:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
