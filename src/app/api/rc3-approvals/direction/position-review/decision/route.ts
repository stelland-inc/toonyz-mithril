import { NextRequest } from "next/server";
import { forwardApproval } from "../../../forward";

export const maxDuration = 30;

/**
 * Stage 4A: the answer to one position question, as the page showed it (`basis`). It is kept and corrects nothing; no model
 * is called. The server checks who may decide and that the question is still the same, and answers with the whole review.
 */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "direction/position-review/decision",
    (b) => ({
      project_id: b.projectId,
      run_id: b.runId,
      direction_id: b.directionId,
      direction_digest: b.directionDigest,
      question_id: b.questionId,
      basis: b.basis,
      choice: b.choice,
      value: b.value ?? null,
      words: b.words ?? "",
      target: b.target ?? null,
      supersedes: b.supersedes ?? null,
    }),
    (data) => data
  );
}
