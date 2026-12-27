import { NextRequest } from "next/server";
import { forwardApproval } from "../../../forward";

export const maxDuration = 60;

/**
 * Stage 4B, and 4C for `part` "direction": stage one scene again. PAID, one model call at most (`paidActions` asks first). `basis` and `maxUsd` go back as the
 * preview gave them: the server refuses when either is not what it is now.
 */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "direction/scene-restaging/start",
    (b) => ({ project_id: b.projectId, run_id: b.runId, direction_id: b.directionId, scene_id: b.sceneId, part: b.part, basis: b.basis, max_usd: b.maxUsd }),
    (data) => data
  );
}
