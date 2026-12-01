"use client";

import { useCallback, useEffect, useState } from "react";
import { subscribeToRc3SemanticReviews } from "../../services/firestore/rc3Runs";
import type { Rc3SemanticReview } from "../../services/firestore/types";
import { submitFailureText } from "@/lib/credits/refusal";

export interface SemanticReviewStartError {
  code: string | null;
  message: string;
}

/**
 * #1059: a run's meaning reviews, and starting one by hand. The result arrives through Firestore, so a review started
 * automatically or from another tab shows the same way and survives a reload.
 */
export function useRc3SemanticReview({
  projectId,
  runId,
  enabled,
}: {
  projectId: string | null;
  runId: string;
  enabled: boolean;
}) {
  // null until the first snapshot.
  const [reviews, setReviews] = useState<Rc3SemanticReview[] | null>(null);
  const [readFailed, setReadFailed] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<SemanticReviewStartError | null>(null);

  useEffect(() => {
    setReviews(null);
    setReadFailed(false);
    setStartError(null);
    if (!enabled || !projectId) return;
    return subscribeToRc3SemanticReviews(projectId, runId, setReviews, (error) => {
      console.error("Failed to read RC3 meaning reviews:", error);
      setReadFailed(true);
    });
  }, [projectId, runId, enabled]);

  const start = useCallback(
    async (scriptDigest: string) => {
      setStarting(true);
      setStartError(null);
      try {
        const response = await fetch("/api/rc3-semantic-review/orchestrator/submit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId, runId, scriptDigest }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          setStartError({ code: typeof data.code === "string" ? data.code : null, message: submitFailureText(data, "") });
        }
      } catch (error) {
        setStartError({ code: null, message: error instanceof Error ? error.message : "" });
      } finally {
        setStarting(false);
      }
    },
    [projectId, runId]
  );

  return { reviews, readFailed, start, starting, startError };
}
