import { NextRequest } from "next/server";
import { forwardApproval } from "../../forward";

export const maxDuration = 30;

/** Stage 4A: where the direction and the scene blocking place people and doors differently (`{projectId, runId, directionId}`). Reads only. */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "direction/position-review",
    (b) => ({ project_id: b.projectId, run_id: b.runId, direction_id: b.directionId }),
    (data) => data
  );
}
