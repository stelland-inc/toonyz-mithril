import { NextRequest } from "next/server";
import { forwardApproval } from "../forward";

export const maxDuration = 30;

type AskedFrame = { shotId: string; imageKey: string; seen: string[] };

/**
 * #1120: approve frames with the reasons the director saw
 * (`{projectId, runId, directionId, storyboardId, approverName, frames: [{shotId, imageKey, seen}]}`).
 */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "frames",
    (b) => ({
      project_id: b.projectId,
      run_id: b.runId,
      direction_id: b.directionId,
      storyboard_id: b.storyboardId,
      approver_name: b.approverName ?? "",
      frames: ((b.frames as AskedFrame[] | undefined) ?? []).map((f) => ({
        shot_id: f.shotId,
        image_key: f.imageKey,
        seen: f.seen,
      })),
    }),
    (data) => data
  );
}
