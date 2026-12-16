import { NextRequest } from "next/server";
import { forwardApproval } from "../../forward";

export const maxDuration = 30;

/** #1120: what keeps each frame from the video plan, as the server reads it
 * (`{projectId, runId, directionId, storyboardId}`). Writes nothing. */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "frames/reasons",
    (b) => ({
      project_id: b.projectId,
      run_id: b.runId,
      direction_id: b.directionId,
      storyboard_id: b.storyboardId,
    }),
    (data) => data
  );
}
