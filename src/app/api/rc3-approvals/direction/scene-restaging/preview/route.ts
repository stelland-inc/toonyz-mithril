import { NextRequest } from "next/server";
import { forwardApproval } from "../../../forward";

export const maxDuration = 60;

/** Stage 4B, and 4C for `part` "direction": what staging one scene again with the decisions made for it would change and cost at most. Free; writes nothing. */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "direction/scene-restaging/preview",
    (b) => ({ project_id: b.projectId, run_id: b.runId, direction_id: b.directionId, scene_id: b.sceneId, part: b.part }),
    (data) => data
  );
}
