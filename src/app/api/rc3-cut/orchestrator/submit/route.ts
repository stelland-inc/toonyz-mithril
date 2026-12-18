import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3CutClipRequest {
  shotId: string;
  // The draw's S3 key, never a URL; the backend checks it against the clip doc.
  videoKey: string;
  trimIn?: number;
  trimOut?: number;
  playbackRate?: number;
  volume?: number;
  fadeIn?: number;
  fadeOut?: number;
  caption?: string;
  captionCues?: { startSec: number; endSec: number; text: string }[];
}

interface Rc3CutSubmitRequest {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  planId: string;
  // Timeline order.
  clips: Rc3CutClipRequest[];
  captionsEnabled?: boolean;
  exportOptions?: { format?: string; aspect?: string; resolution?: number };
  // #1044: the picked track's id (never a URL) and the shots whose clip has the bed muted.
  music?: { trackId: string; mutedShotIds?: string[] };
}

interface ValidationItem {
  loc?: (string | number)[];
  msg?: string;
}

/**
 * The backend's reason as one line. A 422 detail is a list of validation errors
 * ("clips: List should have at most 60 items…"); the page shows it in the failure toast.
 */
function detailMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;
  const lines = (detail as ValidationItem[])
    .map((item) => {
      const where = (item.loc ?? []).filter((part) => part !== "body").join(".");
      return item.msg ? (where ? `${where}: ${item.msg}` : item.msg) : null;
    })
    .filter((line): line is string => Boolean(line));
  return lines.length ? lines.join("; ") : null;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3CutSubmitRequest = await request.json();
    if (!Array.isArray(body.clips)) {
      return NextResponse.json({ error: "clips is required" }, { status: 400 });
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-cut-jobs/submit`, {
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
        run_id: body.runId,
        direction_id: body.directionId,
        storyboard_id: body.storyboardId,
        plan_id: body.planId,
        clips: body.clips.map((clip) => ({
          shot_id: clip.shotId,
          video_key: clip.videoKey,
          trim_in: clip.trimIn,
          trim_out: clip.trimOut,
          playback_rate: clip.playbackRate,
          volume: clip.volume,
          fade_in: clip.fadeIn,
          fade_out: clip.fadeOut,
          caption: clip.caption,
          caption_cues: (clip.captionCues ?? []).map((cue) => ({
            start_sec: cue.startSec,
            end_sec: cue.endSec,
            text: cue.text,
          })),
        })),
        captions_enabled: body.captionsEnabled !== false,
        export_options: body.exportOptions,
        music: body.music
          ? { track_id: body.music.trackId, muted_shot_ids: body.music.mutedShotIds ?? [] }
          : undefined,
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
      // A 422 is a list of validation errors (one line for the toast); any other refusal goes through submitError.
      const body = Array.isArray(data.detail)
        ? { error: detailMessage(data.detail) || "Failed to submit RC3 cut job" }
        : submitError(data.detail, "Failed to submit RC3 cut job");
      return NextResponse.json(body, { status: response.status });
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to RC3 cut orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
