import { NextRequest } from "next/server";
import { forwardApproval } from "../../../forward";

export const maxDuration = 60;

/** Stage 4B: approve a scene that was staged again, put it away, or undo an approved one. No model is called. */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "direction/scene-restaging/decision",
    (b) => ({ project_id: b.projectId, run_id: b.runId, direction_id: b.directionId, restaging_id: b.restagingId, action: b.action }),
    (data) => data
  );
}
