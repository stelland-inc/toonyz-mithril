import { NextRequest } from "next/server";
import { forwardApproval } from "../../forward";

export const maxDuration = 30;

/**
 * RC4 E4a (OD-2): the project's owner answers one review item of a v4 direction
 * (`{projectId, runId, directionId, directionDigest, sceneId, itemId, answer, reason, supersedes?}`).
 * The server checks the owner, the digest and the item, writes the answer and re-evaluates the chain;
 * its whole response comes back (`answer`, `item`, `sceneStatus`, `checkErrors`,
 * `stateValidationSummary`, `changedScenes`, `newItems`, `staleAnswers`).
 */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "direction/state-review",
    (b) => ({
      project_id: b.projectId,
      run_id: b.runId,
      direction_id: b.directionId,
      direction_digest: b.directionDigest,
      scene_id: b.sceneId,
      item_id: b.itemId,
      answer: b.answer,
      reason: b.reason ?? "",
      supersedes: b.supersedes ?? null,
    }),
    (data) => data
  );
}
