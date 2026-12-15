import { NextRequest } from "next/server";
import { forwardApproval } from "../forward";

export const maxDuration = 30;

/**
 * CC-13 (owner 2026-12-16): mark the voice of a clip that needs a listen as checked, through the server
 * (`{projectId, runId, directionId, storyboardId, planId, shotId, videoKey, approverName}`). The project's owner or an
 * admin only; who and when come from the session and the server.
 */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "clip-voice-check",
    (b) => ({
      project_id: b.projectId,
      run_id: b.runId,
      direction_id: b.directionId,
      storyboard_id: b.storyboardId,
      plan_id: b.planId,
      shot_id: b.shotId,
      video_key: b.videoKey,
      approver_name: b.approverName ?? "",
    }),
    (data) => ({ voiceChecked: data.voiceChecked })
  );
}
